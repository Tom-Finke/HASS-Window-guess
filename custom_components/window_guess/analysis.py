"""Recorded window events and threshold suggestions (pure logic, no HA imports)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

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
    trigger: str  # "temp" or "temp+hum"
    label: str | None = None  # None | "correct" | "false"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "WindowEvent":
        return cls(**data)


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

    false_peaks = [abs(e.peak_temp_rate) for e in events if e.label == LABEL_FALSE]
    good_peaks = [abs(e.peak_temp_rate) for e in events if e.label == LABEL_CORRECT]
    real = [abs(e.peak_temp_rate) for e in events if e.label != LABEL_FALSE]
    values: dict[str, float] = {}
    reasons: list[str] = []

    # --- temperature threshold ---
    cur_t = current[CONF_TEMP_THRESHOLD]
    new_t: float | None = None
    if false_peaks:
        floor = max(false_peaks) * 1.05
        if good_peaks:
            ceil = min(good_peaks) * 0.95
            new_t = (floor + ceil) / 2
            if floor > ceil:
                reasons.append(
                    "False and correct events overlap in temperature rate; "
                    "the threshold is a compromise."
                )
        else:
            new_t = floor
        reasons.append(
            f"{len(false_peaks)} event(s) marked false peaked at up to "
            f"{max(false_peaks):.1f} °C/h."
        )
        new_t = _clamp(new_t, 0.1, 30)
    elif len(real) >= min_events:
        new_t = _clamp(0.6 * _quantile(real, 0.25), cur_t / 2, cur_t * 2)
        reasons.append(
            f"Weaker quartile of {len(real)} events peaks at "
            f"{_quantile(real, 0.25):.1f} °C/h."
        )
    if new_t is not None:
        new_t = round(_clamp(new_t, 0.1, 30), 1)
        if _differs(new_t, cur_t):
            values[CONF_TEMP_THRESHOLD] = new_t

    # --- humidity threshold ---
    cur_h = current[CONF_HUMIDITY_THRESHOLD]
    hums = [
        abs(e.peak_hum_rate)
        for e in events
        if e.label != LABEL_FALSE and e.peak_hum_rate is not None and e.peak_hum_rate < 0
    ]
    if len(hums) >= min_events:
        q1 = _quantile(hums, 0.25)
        new_h = round(_clamp(_clamp(0.6 * q1, cur_h / 2, cur_h * 2), 0.1, 30), 1)
        reasons.append(f"Weaker quartile of {len(hums)} humidity drops is {q1:.1f} g/m³/h.")
        if _differs(new_h, cur_h):
            values[CONF_HUMIDITY_THRESHOLD] = new_h

    labeled = len(false_peaks) + len(good_peaks)
    confidence = round(min(1.0, n / (2 * min_events) + (0.2 if labeled else 0.0)), 2)
    status = "ready" if values else "up_to_date"
    if not values:
        reasons.append("Current thresholds already fit the recorded events.")
    return Suggestion(status, n, confidence, values, reasons)
