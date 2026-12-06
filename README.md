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
- `sensor` **Absolute humidity rate** (g/m³/h), only if humidity sensors are selected

## How it works
Over a rolling look-back window (default 10 min) the rate of change of temperature and
absolute humidity is computed. The window is "open" when the temperature drops faster than the
threshold (default 3 °C/h), or at half that rate while absolute humidity also drops
(default 2 g/m³/h). It closes with hysteresis once the temperature stops falling.

## Notes
- Assumes temperatures in °C.
- Defaults are guesses; tune them using the rate sensors' history.
- Slow or coarse sensors need a longer look-back window.
