"""Constants for Window Guess."""

DOMAIN = "window_guess"

CONF_TEMPERATURE_SENSORS = "temperature_sensors"
CONF_HUMIDITY_SENSORS = "humidity_sensors"
CONF_WINDOW_MINUTES = "window_minutes"
CONF_TEMP_THRESHOLD = "temp_threshold"
CONF_HUMIDITY_THRESHOLD = "humidity_threshold"
CONF_HALF_FACTOR = "half_factor"
CONF_CLOSE_FACTOR = "close_factor"

DEFAULT_WINDOW_MINUTES = 10
DEFAULT_TEMP_THRESHOLD = 3.0  # °C/h drop that indicates an open window
DEFAULT_HUMIDITY_THRESHOLD = 2.0  # g/m³/h absolute-humidity drop that indicates an open window
DEFAULT_HALF_FACTOR = 0.5  # share of both thresholds that is enough when both signals drop
DEFAULT_CLOSE_FACTOR = 0.33  # window closes once the drop is slower than this share

MIN_SPAN_SECONDS = 120  # need at least this much history before computing a rate
HUM_BASELINE_MINUTES = 60  # a humidity drop must go below the minimum of this period before it
HUM_BASELINE_MARGIN = 0.1  # g/m³ the absolute humidity must be below that baseline

MIN_EVENTS = 8  # events needed before thresholds are suggested
MAX_EVENTS = 200  # stored events per entry
SUGGEST_MIN_CHANGE = 0.15  # ignore suggestions closer than 15 % to the current value
