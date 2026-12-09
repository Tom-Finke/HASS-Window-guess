# Window Guess

Home Assistant custom integration that guesses whether a window is open, using only
temperature (and optionally humidity) sensors. No contact sensor needed.

## Installation (HACS)
1. HACS → ⋮ → Custom repositories → add `https://github.com/Tom-Finke/HASS-Window-guess`, type **Integration**.
2. Download "Window Guess" and restart Home Assistant.
3. Settings → Devices & Services → Add Integration → **Window Guess**.

## Setup
One entry per room: pick one or more temperature sensors and optionally humidity sensors
(multiple sensors are averaged). Tuning values can be changed later via the entry's options.

## Entities (per room)
- `binary_sensor` **Window open (guess)**
- `sensor` **Temperature rate** (°C/h)
- `sensor` **Absolute humidity** (g/m³) and **Absolute humidity rate** (g/m³/h), only if humidity sensors are selected
- `sensor` **Threshold suggestion** (diagnostic): `collecting`, `ready` or `up_to_date`
- `button` **Apply suggested thresholds**, **Last event was correct**, **Last event was false**

## How it works
Over a rolling look-back window (default 10 min) the rate of change of temperature and
absolute humidity is computed. The window is "open" when either drops faster than its threshold
(default 3 °C/h and 2 g/m³/h), or both drop at half their thresholds. It closes with hysteresis
once neither is falling noticeably anymore.

Absolute humidity is the more sensitive signal in the heating season: after a short airing the
walls and radiators warm the fresh air back up within minutes, while the moisture that left
returns only slowly. A humidity drop only counts while absolute humidity is below its minimum of
the hour before, so the decay after a moisture spike (cooking, showering) is not taken for an
open window. Without humidity sensors, temperature alone is used.

## Learning thresholds
Every detected open → close cycle is stored (last 200) with its peak temperature and humidity rates
and which signal triggered it.
After 8 events the **Threshold suggestion** sensor proposes new thresholds (see its attributes for
the reasoning and confidence). Mark events with the *correct* / *false* buttons (or the
`window_guess.label_event` service): false events push the threshold above their peak, correct events
keep it below theirs. Since either signal opens the window on its own, false events raise both
thresholds, while correct and unlabeled events only count for the signal that triggered them. Nothing changes until you press **Apply suggested thresholds**, which writes the
values to the entry's options. Without labels the suggestion is set to 60 % of the weaker quartile of
the observed peaks, so labeling is what makes it reliable. `window_guess.reset_events` clears the log.
The two hysteresis factors (humidity-confirmed share and close share) are editable in the options.

## Notes
- Assumes temperatures in °C.
- Defaults are starting points; the integration suggests better values once it has seen enough events.
- Slow or coarse sensors need a longer look-back window.
