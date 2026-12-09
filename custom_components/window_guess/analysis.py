"""Recorded window events and threshold suggestions (pure logic, no HA imports)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Callable

from .const import (
    CONF_HUMIDITY_THRESHOLD,
    CONF_TEMP_THRESHOLD,
    MIN_EVENTS,
    SUGGEST_MIN_CHANGE,
)

LABEL_CORRECT = "correct"
LABEL_FALSE = "false"


@dataclass
class WindowEvent:
    """One detected open -> close cycle."""

    start: str  # ISO timestamp, also used as the event id
    end: str | None
    peak_temp_rate: float  # most negative temperature rate seen, °C/h
    peak_hum_rate: float | None  # most negative abs. humidity rate seen, g/m³/h
    temp_drop: float  # °C between temperature at open and the lowest since
    duration_s: float
    trigger: str  # "temp", "hum" or "temp+hum"
    label: str | None = None  # None | "correct" | "false"
    hum_drop: float | None = None  # g/m³ between abs. humidity at open and the lowest since

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "WindowEvent":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def triggered_by(self, signal: str) -> bool:
        return signal in self.trigger.split("+")


@dataclass
class Suggestion:
    status: str  # "collecting" | "ready" | "up_to_date"
    events: int
    confidence: float  # 0..1
    values: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def _quantile(values: list[float], q: float) -> float:
    vals = sorted(values)
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _differs(new: float, old: float) -> bool:
    return old == 0 or abs(new - old) / old >= SUGGEST_MIN_CHANGE


def _suggest_signal(
    events: list[WindowEvent],
    signal: str,
    peak: Callable[[WindowEvent], float | None],
    current: float,
    unit: str,
    min_events: int,
    reasons: list[str],
) -> float | None:
    """Suggest the threshold of one signal ("temp" or "hum").

    Either signal alone opens the window, so a false event must stay below both
    thresholds: every false event counts. Correct and unlabeled events only count
    for the signal that actually triggered them; a humidity-only event says nothing
    about how far temperature has to drop.
    """

    def peaks(cond) -> list[float]:
        return [
            abs(p) for e in events if cond(e) and (p := peak(e)) is not None and p < 0
        ]

    false_peaks = peaks(lambda e: e.label == LABEL_FALSE)
    good_peaks = peaks(lambda e: e.label == LABEL_CORRECT and e.triggered_by(signal))
    real = peaks(lambda e: e.label != LABEL_FALSE and e.triggered_by(signal))
    name = "temperature" if signal == "temp" else "humidity"

    new: float | None = None
    if false_peaks:
        floor = max(false_peaks) * 1.05
        if good_peaks:
            ceil = min(good_peaks) * 0.95
            new = (floor + ceil) / 2
            if floor > ceil:
                reasons.append(
                    f"False and correct events overlap in {name} rate; "
                    "the threshold is a compromise."
                )
        else:
            new = floor
        reasons.append(
            f"{len(false_peaks)} event(s) marked false dropped {name} at up to "
            f"{max(false_peaks):.1f} {unit}."
        )
    elif len(real) >= min_events:
        q1 = _quantile(real, 0.25)
        new = _clamp(0.6 * q1, current / 2, current * 2)
        reasons.append(
            f"Weaker quartile of {len(real)} {name}-triggered events peaks at "
            f"{q1:.1f} {unit}."
        )
    if new is None:
        return None
    new = round(_clamp(new, 0.1, 30), 1)
    return new if _differs(new, current) else None


def suggest(
    events: list[WindowEvent], current: dict[str, float], min_events: int = MIN_EVENTS
) -> Suggestion:
    """Suggest thresholds from recorded events and optional user labels.

    - Events marked "false" must stay below the threshold; events marked "correct"
      should stay above it. With labels, the threshold is placed between them.
    - Without labels, the threshold is set to 60 % of the weaker quartile of
      the observed peak rates (never more than a factor 2 away from the current value).
    """
    n = len(events)
    if n < min_events:
        return Suggestion(
            "collecting", n, 0.0, reasons=[f"Collecting data ({n}/{min_events} events)"]
        )

    values: dict[str, float] = {}
    reasons: list[str] = []
    for key, signal, peak, unit in (
        (CONF_TEMP_THRESHOLD, "temp", lambda e: e.peak_temp_rate, "°C/h"),
        (CONF_HUMIDITY_THRESHOLD, "hum", lambda e: e.peak_hum_rate, "g/m³/h"),
    ):
        new = _suggest_signal(events, signal, peak, current[key], unit, min_events, reasons)
        if new is not None:
            values[key] = new

    labeled = sum(1 for e in events if e.label in (LABEL_CORRECT, LABEL_FALSE))
    confidence = round(min(1.0, n / (2 * min_events) + (0.2 if labeled else 0.0)), 2)
    status = "ready" if values else "up_to_date"
    if not values:
        reasons.append("Current thresholds already fit the recorded events.")
    return Suggestion(status, n, confidence, values, reasons)
