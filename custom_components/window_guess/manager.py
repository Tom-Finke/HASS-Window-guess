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
from homeassistant.util import dt as dt_util

from .const import (
    CONF_HUMIDITY_SENSORS,
    CONF_HUMIDITY_THRESHOLD,
    CONF_TEMP_THRESHOLD,
    CONF_TEMPERATURE_SENSORS,
    CONF_WINDOW_MINUTES,
    DEFAULT_HUMIDITY_THRESHOLD,
    DEFAULT_TEMP_THRESHOLD,
    DEFAULT_WINDOW_MINUTES,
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

        # (timestamp, temp °C, absolute humidity g/m³ | None)
        self._samples: deque[tuple] = deque()
        self.temp_rate: float | None = None  # °C/h
        self.hum_rate: float | None = None  # g/m³/h
        self.is_open: bool = False

        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []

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
        self._step(dt_util.utcnow(), temp, hum)
        for cb in list(self._listeners):
            cb()

    def _step(self, now: datetime, temp: float | None, hum: float | None) -> None:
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

        self._decide()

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
            if self.temp_rate <= -t_thr or (self.temp_rate <= -t_thr / 2 and hum_drop):
                self.is_open = True
        else:
            # Hysteresis: close once the temperature has stopped falling noticeably.
            if self.temp_rate > -t_thr / 3 and not hum_drop:
                self.is_open = False
