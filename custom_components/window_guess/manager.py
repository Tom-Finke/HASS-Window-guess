"""Core logic: sample sensors, compute rates, decide whether a window is open."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import functools
import logging
import math
from typing import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .analysis import LABEL_CORRECT, LABEL_FALSE, Suggestion, WindowEvent, suggest
from .const import (
    CONF_CLOSE_FACTOR,
    CONF_HALF_FACTOR,
    CONF_HUMIDITY_SENSORS,
    CONF_HUMIDITY_THRESHOLD,
    CONF_TEMP_THRESHOLD,
    CONF_TEMPERATURE_SENSORS,
    CONF_WINDOW_MINUTES,
    DEFAULT_CLOSE_FACTOR,
    DEFAULT_HALF_FACTOR,
    DEFAULT_HUMIDITY_THRESHOLD,
    DEFAULT_TEMP_THRESHOLD,
    DEFAULT_WINDOW_MINUTES,
    DOMAIN,
    MAX_EVENTS,
    MIN_SPAN_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


def absolute_humidity(temp_c: float, rh: float) -> float:
    """Absolute humidity in g/m³ from temperature (°C) and relative humidity (%)."""
    return (
        6.112
        * math.exp(17.67 * temp_c / (temp_c + 243.5))
        * rh
        * 2.1674
        / (273.15 + temp_c)
    )


class WindowGuessManager:
    """One instance per config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        self.temp_entities: list[str] = cfg[CONF_TEMPERATURE_SENSORS]
        self.hum_entities: list[str] = cfg.get(CONF_HUMIDITY_SENSORS, [])
        self.window = timedelta(
            minutes=cfg.get(CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES)
        )
        self.temp_threshold: float = cfg.get(CONF_TEMP_THRESHOLD, DEFAULT_TEMP_THRESHOLD)
        self.hum_threshold: float = cfg.get(
            CONF_HUMIDITY_THRESHOLD, DEFAULT_HUMIDITY_THRESHOLD
        )
        self.half_factor: float = cfg.get(CONF_HALF_FACTOR, DEFAULT_HALF_FACTOR)
        self.close_factor: float = cfg.get(CONF_CLOSE_FACTOR, DEFAULT_CLOSE_FACTOR)

        # (timestamp, temp °C, absolute humidity g/m³ | None)
        self._samples: deque[tuple] = deque()
        self.temp_rate: float | None = None  # °C/h
        self.hum_rate: float | None = None  # g/m³/h
        self.is_open: bool = False

        # recorded open->close cycles and the threshold suggestion derived from them
        self.events: list[WindowEvent] = []
        self.suggestion: Suggestion = suggest(
            [], self._current_thresholds()
        )
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.events")
        self._current: WindowEvent | None = None
        self._current_start: datetime | None = None
        self._current_start_temp: float | None = None

        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []

    # --- event log & suggestions ----------------------------------------
    def _current_thresholds(self) -> dict[str, float]:
        return {
            CONF_TEMP_THRESHOLD: self.temp_threshold,
            CONF_HUMIDITY_THRESHOLD: self.hum_threshold,
        }

    async def async_load_events(self) -> None:
        data = await self._store.async_load()
        for item in (data or {}).get("events", []):
            try:
                self.events.append(WindowEvent.from_dict(item))
            except (TypeError, ValueError):
                _LOGGER.debug("Skipping unreadable stored event: %s", item)
        self._reanalyze()

    def _serialize(self) -> dict:
        return {"events": [e.to_dict() for e in self.events]}

    def _reanalyze(self) -> None:
        self.suggestion = suggest(self.events, self._current_thresholds())

    async def async_flush(self) -> None:
        await self._store.async_save(self._serialize())

    @callback
    def _events_changed(self) -> None:
        self._reanalyze()
        self._store.async_delay_save(self._serialize, 5)
        for cb in list(self._listeners):
            cb()

    @callback
    def async_label_event(self, label: str | None, start: str | None = None) -> bool:
        """Label the event starting at `start` (default: the latest one)."""
        if label not in (None, LABEL_CORRECT, LABEL_FALSE):
            raise ValueError(f"Unknown label {label!r}")
        if not self.events:
            return False
        event = self.events[-1]
        if start is not None:
            event = next((e for e in self.events if e.start == start), None)
            if event is None:
                return False
        event.label = label
        self._events_changed()
        return True

    @callback
    def async_reset_events(self) -> None:
        self.events.clear()
        self._events_changed()

    async def async_apply_suggestion(self) -> bool:
        """Write the suggested values to the entry options (reloads the entry)."""
        if not self.suggestion.values:
            return False
        await self.async_flush()  # the reload creates a new manager that reads the store
        self.hass.config_entries.async_update_entry(
            self.entry,
            options={**self.entry.data, **self.entry.options, **self.suggestion.values},
        )
        return True

    def _track_event(
        self, now: datetime, temp: float | None, was_open: bool
    ) -> None:
        if self.is_open and not was_open:
            trigger = "temp" if self.temp_rate <= -self.temp_threshold else "temp+hum"
            self._current = WindowEvent(
                start=now.isoformat(),
                end=None,
                peak_temp_rate=self.temp_rate,
                peak_hum_rate=self.hum_rate,
                temp_drop=0.0,
                duration_s=0.0,
                trigger=trigger,
            )
            self._current_start = now
            self._current_start_temp = temp
        elif self._current is None:
            return
        elif self.is_open:
            ev = self._current
            if self.temp_rate is not None and self.temp_rate < ev.peak_temp_rate:
                ev.peak_temp_rate = self.temp_rate
            if self.hum_rate is not None and (
                ev.peak_hum_rate is None or self.hum_rate < ev.peak_hum_rate
            ):
                ev.peak_hum_rate = self.hum_rate
            if temp is not None and self._current_start_temp is not None:
                ev.temp_drop = max(ev.temp_drop, self._current_start_temp - temp)
        elif was_open:
            ev = self._current
            ev.end = now.isoformat()
            ev.duration_s = (now - self._current_start).total_seconds()
            self.events.append(ev)
            del self.events[:-MAX_EVENTS]
            self._current = None
            self._events_changed()

    # --- lifecycle -------------------------------------------------------
    @callback
    def async_start(self) -> None:
        entities = [*self.temp_entities, *self.hum_entities]
        self._unsubs.append(
            async_track_state_change_event(self.hass, entities, self._state_changed)
        )
        # Re-evaluate periodically so stale sensors still let the state settle.
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._tick, timedelta(minutes=1)
            )
        )
        self._update()

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    # --- event handlers --------------------------------------------------
    @callback
    def _state_changed(self, event: Event) -> None:
        self._update()

    @callback
    def _tick(self, now) -> None:
        self._update()

    # --- computation -----------------------------------------------------
    @staticmethod
    def _mean(values) -> float | None:
        values = [v for v in values if v is not None]
        return sum(values) / len(values) if values else None

    def _read_live(self, entity_ids: list[str]) -> float | None:
        values = []
        for eid in entity_ids:
            state = self.hass.states.get(eid)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            try:
                values.append(float(state.state))
            except ValueError:
                continue
        return self._mean(values)

    @callback
    def _update(self) -> None:
        temp = self._read_live(self.temp_entities)
        hum = self._read_live(self.hum_entities) if self.hum_entities else None
        self._step(dt_util.utcnow(), temp, hum, record=True)
        for cb in list(self._listeners):
            cb()

    def _step(
        self,
        now: datetime,
        temp: float | None,
        hum: float | None,
        record: bool = False,
    ) -> None:
        """Add one sample taken at `now`, recompute rates and the open/closed state."""
        if temp is not None:
            ah = absolute_humidity(temp, hum) if hum is not None else None
            self._samples.append((now, temp, ah))

        cutoff = now - self.window
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        self.temp_rate = self.hum_rate = None
        if len(self._samples) >= 2:
            first, last = self._samples[0], self._samples[-1]
            span = (last[0] - first[0]).total_seconds()
            if span >= MIN_SPAN_SECONDS:
                hours = span / 3600
                self.temp_rate = (last[1] - first[1]) / hours
                if first[2] is not None and last[2] is not None:
                    self.hum_rate = (last[2] - first[2]) / hours

        was_open = self.is_open
        self._decide()
        if record:
            self._track_event(now, temp, was_open)

    # --- history backfill ------------------------------------------------
    async def async_load_history(self) -> None:
        """Replay recorder history so rates/state are available immediately."""
        try:
            from homeassistant.components.recorder import get_instance, history
        except ImportError:
            return
        entities = [*self.temp_entities, *self.hum_entities]
        end = dt_util.utcnow()
        start = end - max(self.window * 3, timedelta(hours=1))
        try:
            states = await get_instance(self.hass).async_add_executor_job(
                functools.partial(
                    history.get_significant_states,
                    self.hass,
                    start,
                    end,
                    entities,
                    include_start_time_state=True,
                    significant_changes_only=False,
                    no_attributes=True,
                )
            )
        except Exception:  # noqa: BLE001 - recorder not available etc.
            _LOGGER.debug("Could not load history for %s", self.entry.title, exc_info=True)
            return

        # per-entity timeline: sorted list of (timestamp, float | None)
        timelines: dict[str, list] = {}
        for eid in entities:
            tl = []
            for st in states.get(eid, []):
                try:
                    val = float(st.state)
                except (ValueError, TypeError):
                    val = None
                tl.append((st.last_updated, val))
            timelines[eid] = tl

        idx = {eid: 0 for eid in entities}
        current: dict[str, float | None] = {eid: None for eid in entities}
        t = start
        self._samples.clear()
        while t <= end:
            for eid, tl in timelines.items():
                while idx[eid] < len(tl) and tl[idx[eid]][0] <= t:
                    current[eid] = tl[idx[eid]][1]
                    idx[eid] += 1
            temp = self._mean(current[e] for e in self.temp_entities)
            hum = (
                self._mean(current[e] for e in self.hum_entities)
                if self.hum_entities
                else None
            )
            self._step(t, temp, hum)
            t += timedelta(minutes=1)

    def _decide(self) -> None:
        if self.temp_rate is None:
            return  # not enough data: keep previous state

        t_thr = self.temp_threshold
        h_thr = self.hum_threshold
        hum_drop = self.hum_rate is not None and self.hum_rate <= -h_thr

        if not self.is_open:
            # Strong temperature drop, or a moderate one confirmed by humidity drop.
            if self.temp_rate <= -t_thr or (self.temp_rate <= -t_thr * self.half_factor and hum_drop):
                self.is_open = True
        else:
            # Hysteresis: close once the temperature has stopped falling noticeably.
            if self.temp_rate > -t_thr * self.close_factor and not hum_drop:
                self.is_open = False
