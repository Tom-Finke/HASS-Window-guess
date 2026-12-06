"""Config and options flow."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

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
)


def _sensor_selector(device_class: str) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(
            domain="sensor", device_class=device_class, multiple=True
        )
    )


def _tuning_schema(defaults: dict) -> dict:
    def num(lo, hi, step, unit=None):
        cfg = {"min": lo, "max": hi, "step": step, "mode": selector.NumberSelectorMode.BOX}
        if unit:  # the selector rejects unit_of_measurement=None
            cfg["unit_of_measurement"] = unit
        return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))
    return {
        vol.Required(
            CONF_WINDOW_MINUTES,
            default=defaults.get(CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES),
        ): num(3, 60, 1, "min"),
        vol.Required(
            CONF_TEMP_THRESHOLD,
            default=defaults.get(CONF_TEMP_THRESHOLD, DEFAULT_TEMP_THRESHOLD),
        ): num(0.1, 30, 0.1, "°C/h"),
        vol.Required(
            CONF_HUMIDITY_THRESHOLD,
            default=defaults.get(CONF_HUMIDITY_THRESHOLD, DEFAULT_HUMIDITY_THRESHOLD),
        ): num(0.1, 30, 0.1, "g/m³/h"),
        vol.Required(
            CONF_HALF_FACTOR,
            default=defaults.get(CONF_HALF_FACTOR, DEFAULT_HALF_FACTOR),
        ): num(0.1, 1, 0.01),
        vol.Required(
            CONF_CLOSE_FACTOR,
            default=defaults.get(CONF_CLOSE_FACTOR, DEFAULT_CLOSE_FACTOR),
        ): num(0.05, 1, 0.01),
    }


class WindowGuessConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if not user_input.get(CONF_TEMPERATURE_SENSORS):
                errors[CONF_TEMPERATURE_SENSORS] = "no_temperature_sensor"
            else:
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data=user_input
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): str,
                vol.Required(CONF_TEMPERATURE_SENSORS): _sensor_selector("temperature"),
                vol.Optional(CONF_HUMIDITY_SENSORS, default=[]): _sensor_selector(
                    "humidity"
                ),
                **_tuning_schema({}),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return WindowGuessOptionsFlow()


class WindowGuessOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            if not user_input.get(CONF_TEMPERATURE_SENSORS):
                return self._form(user_input, {CONF_TEMPERATURE_SENSORS: "no_temperature_sensor"})
            return self.async_create_entry(data=user_input)
        return self._form({**self.config_entry.data, **self.config_entry.options}, {})

    def _form(self, cur: dict, errors: dict):
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_TEMPERATURE_SENSORS,
                    default=cur.get(CONF_TEMPERATURE_SENSORS, []),
                ): _sensor_selector("temperature"),
                vol.Optional(
                    CONF_HUMIDITY_SENSORS, default=cur.get(CONF_HUMIDITY_SENSORS, [])
                ): _sensor_selector("humidity"),
                **_tuning_schema(cur),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
