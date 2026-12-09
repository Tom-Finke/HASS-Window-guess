"""Binary sensor: is the window (probably) open?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)

from .const import DOMAIN
from .entity import WindowGuessEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([WindowOpenBinarySensor(hass.data[DOMAIN][entry.entry_id], entry)])


class WindowOpenBinarySensor(WindowGuessEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.WINDOW
    _attr_name = "Window open (guess)"

    def __init__(self, manager, entry):
        super().__init__(manager, entry, "window_open")

    @property
    def is_on(self) -> bool:
        return self._manager.is_open

    @property
    def extra_state_attributes(self):
        m = self._manager
        return {
            "temperature_rate": m.temp_rate,
            "humidity_rate": m.hum_rate,
            "absolute_humidity": m.abs_humidity,
            "humidity_baseline": m.hum_baseline,
            "trigger": m.detector.trigger if m.is_open else None,
        }
