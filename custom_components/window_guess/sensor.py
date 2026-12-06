"""Rate-of-change sensors (the 'derivative' sensors)."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass

from .const import DOMAIN
from .entity import WindowGuessEntity


async def async_setup_entry(hass, entry, async_add_entities):
    manager = hass.data[DOMAIN][entry.entry_id]
    entities = [RateSensor(manager, entry, "temperature_rate", "Temperature rate", "°C/h", 2)]
    if manager.hum_entities:
        entities.append(
            RateSensor(
                manager, entry, "humidity_rate", "Absolute humidity rate", "g/m³/h", 2
            )
        )
    async_add_entities(entities)


class RateSensor(WindowGuessEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, manager, entry, key, name, unit, precision):
        super().__init__(manager, entry, key)
        self._key = key
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_display_precision = precision

    @property
    def native_value(self):
        m = self._manager
        return m.temp_rate if self._key == "temperature_rate" else m.hum_rate
