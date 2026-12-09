"""Absolute humidity, rate-of-change and threshold suggestion sensors."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.helpers import config_validation as cv, entity_platform

from .analysis import LABEL_CORRECT, LABEL_FALSE
from .const import (
    CONF_HUMIDITY_THRESHOLD,
    CONF_TEMP_THRESHOLD,
    DOMAIN,
    MIN_EVENTS,
)
from .entity import WindowGuessEntity


async def async_setup_entry(hass, entry, async_add_entities):
    manager = hass.data[DOMAIN][entry.entry_id]
    entities = [
        ValueSensor(
            manager, entry, "temperature_rate", "Temperature rate", "°C/h", 2,
            lambda m: m.temp_rate,
        )
    ]
    if manager.hum_entities:
        entities += [
            ValueSensor(
                manager, entry, "absolute_humidity", "Absolute humidity", "g/m³", 2,
                lambda m: m.abs_humidity,
                device_class=getattr(SensorDeviceClass, "ABSOLUTE_HUMIDITY", None),
                icon="mdi:water",
            ),
            ValueSensor(
                manager, entry, "humidity_rate", "Absolute humidity rate", "g/m³/h", 2,
                lambda m: m.hum_rate,
            ),
        ]
    entities.append(SuggestionSensor(manager, entry))
    async_add_entities(entities)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        "label_event",
        {
            vol.Required("label"): vol.In([LABEL_CORRECT, LABEL_FALSE]),
            vol.Optional("event_start"): cv.string,
        },
        "async_label_event",
    )
    platform.async_register_entity_service("reset_events", {}, "async_reset_events")


class ValueSensor(WindowGuessEntity, SensorEntity):
    """A number computed by the manager (absolute humidity or a rate)."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, manager, entry, key, name, unit, precision, getter,
        device_class=None, icon=None,
    ):
        super().__init__(manager, entry, key)
        self._getter = getter
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_display_precision = precision
        self._attr_device_class = device_class
        if icon and device_class is None:
            self._attr_icon = icon

    @property
    def native_value(self):
        return self._getter(self._manager)


class SuggestionSensor(WindowGuessEntity, SensorEntity):
    """Threshold suggestion derived from the recorded open/close events."""

    _attr_name = "Threshold suggestion"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:tune"

    def __init__(self, manager, entry):
        super().__init__(manager, entry, "threshold_suggestion")

    @property
    def native_value(self):
        return self._manager.suggestion.status

    @property
    def extra_state_attributes(self):
        m = self._manager
        sug = m.suggestion
        attrs = {
            "events": sug.events,
            "events_needed": MIN_EVENTS,
            "confidence": sug.confidence,
            "reasons": sug.reasons,
            "current_temp_threshold": m.temp_threshold,
            "current_humidity_threshold": m.hum_threshold,
            "suggested_temp_threshold": sug.values.get(CONF_TEMP_THRESHOLD),
            "suggested_humidity_threshold": sug.values.get(CONF_HUMIDITY_THRESHOLD),
        }
        if m.events:
            last = m.events[-1]
            attrs["last_event"] = {
                "start": last.start,
                "duration_min": round(last.duration_s / 60, 1),
                "trigger": last.trigger,
                "peak_temp_rate": round(last.peak_temp_rate, 2),
                "peak_hum_rate": (
                    round(last.peak_hum_rate, 2) if last.peak_hum_rate is not None else None
                ),
                "label": last.label,
            }
        return attrs

    async def async_label_event(self, label, event_start=None):
        if not self._manager.async_label_event(label, event_start):
            raise ValueError("No matching event to label")

    async def async_reset_events(self):
        self._manager.async_reset_events()
