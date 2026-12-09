"""Open-window detection from temperature and absolute humidity (pure logic, no HA imports)."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import math

from .const import HUM_BASELINE_MARGIN, HUM_BASELINE_MINUTES, MIN_SPAN_SECONDS


def absolute_humidity(temp_c: float, rh: float) -> float:
    """Absolute humidity in g/m³ from temperature (°C) and relative humidity (%)."""
    return (
        6.112
        * math.exp(17.67 * temp_c / (temp_c + 243.5))
        * rh
        * 2.1674
        / (273.15 + temp_c)
    )


class Detector:
    """Rates of change over a look-back window and the resulting open/closed state.

    The window opens when either signal drops faster than its threshold, or both drop
    at `half_factor` of their thresholds. A humidity drop only counts while absolute
    humidity is below its level before the look-back window (the minimum over the
    preceding `HUM_BASELINE_MINUTES`): this ignores the decay after a moisture spike
    from cooking or showering, which never falls below where it started.
    The window closes once neither signal is falling faster than `close_factor` of
    its threshold.
    """

    def __init__(
        self,
        window: timedelta,
        temp_threshold: float,
        hum_threshold: float,
        half_factor: float,
        close_factor: float,
    ) -> None:
        self.window = window
        self.baseline_span = timedelta(minutes=HUM_BASELINE_MINUTES)
        self.temp_threshold = temp_threshold
        self.hum_threshold = hum_threshold
        self.half_factor = half_factor
        self.close_factor = close_factor

        # (timestamp, temp °C, absolute humidity g/m³ | None)
        self._samples: deque[tuple[datetime, float, float | None]] = deque()
        self.temperature: float | None = None  # °C
        self.abs_humidity: float | None = None  # g/m³
        self.hum_baseline: float | None = None  # g/m³
        self.temp_rate: float | None = None  # °C/h
        self.hum_rate: float | None = None  # g/m³/h
        self.is_open: bool = False
        self.trigger: str | None = None  # what opened the window: temp | hum | temp+hum

    @property
    def history_needed(self) -> timedelta:
        return self.window + self.baseline_span

    def reset(self) -> None:
        self._samples.clear()

    def step(self, now: datetime, temp: float | None, hum: float | None) -> None:
        """Add one sample taken at `now`, recompute rates and the open/closed state."""
        if temp is not None:
            ah = absolute_humidity(temp, hum) if hum is not None else None
            self._samples.append((now, temp, ah))
            self.temperature = temp
            self.abs_humidity = ah

        oldest = now - self.history_needed
        while self._samples and self._samples[0][0] < oldest:
            self._samples.popleft()

        cutoff = now - self.window
        recent = [s for s in self._samples if s[0] >= cutoff]
        older = [s[2] for s in self._samples if s[0] < cutoff and s[2] is not None]
        self.hum_baseline = min(older) if older else None

        self.temp_rate = self.hum_rate = None
        if len(recent) >= 2:
            first, last = recent[0], recent[-1]
            span = (last[0] - first[0]).total_seconds()
            if span >= MIN_SPAN_SECONDS:
                hours = span / 3600
                self.temp_rate = (last[1] - first[1]) / hours
                if first[2] is not None and last[2] is not None:
                    self.hum_rate = (last[2] - first[2]) / hours

        self._decide()

    def _below_baseline(self) -> bool:
        if self.hum_baseline is None or self.abs_humidity is None:
            return True  # no history to compare against
        return self.abs_humidity < self.hum_baseline - HUM_BASELINE_MARGIN

    def _decide(self) -> None:
        if self.temp_rate is None:
            return  # not enough data: keep previous state

        t_thr = self.temp_threshold
        h_thr = self.hum_threshold
        t = self.temp_rate
        h = self.hum_rate

        if not self.is_open:
            hum_ok = h is not None and self._below_baseline()
            temp_full = t <= -t_thr
            hum_full = hum_ok and h <= -h_thr
            both_half = (
                hum_ok and t <= -t_thr * self.half_factor and h <= -h_thr * self.half_factor
            )
            if temp_full and hum_full or both_half:
                self.trigger = "temp+hum"
            elif temp_full:
                self.trigger = "temp"
            elif hum_full:
                self.trigger = "hum"
            else:
                return
            self.is_open = True
        else:
            temp_falling = t <= -t_thr * self.close_factor
            hum_falling = h is not None and h <= -h_thr * self.close_factor
            if not temp_falling and not hum_falling:
                self.is_open = False
