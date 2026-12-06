"""Constants for Window Guess."""

DOMAIN = "window_guess"

CONF_TEMPERATURE_SENSORS = "temperature_sensors"
CONF_HUMIDITY_SENSORS = "humidity_sensors"
CONF_WINDOW_MINUTES = "window_minutes"
CONF_TEMP_THRESHOLD = "temp_threshold"
CONF_HUMIDITY_THRESHOLD = "humidity_threshold"

DEFAULT_WINDOW_MINUTES = 10
DEFAULT_TEMP_THRESHOLD = 3.0  # °C/h drop that indicates an open window
DEFAULT_HUMIDITY_THRESHOLD = 2.0  # g/m³/h absolute-humidity drop (supporting signal)

MIN_SPAN_SECONDS = 120  # need at least this much history before computing a rate
