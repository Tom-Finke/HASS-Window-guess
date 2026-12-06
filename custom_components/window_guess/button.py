"""Buttons: apply the suggestion and label the latest detected event."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .analysis import LABEL_CORRECT, LABEL_FALSE
from .const import DOMAIN
from .entity import WindowGuessEntity


async def async_setup_entry(hass, entry, async_add_entities):
    manager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            ApplySuggestionButton(manager, entry),
            LabelButton(manager, entry, LABEL_CORRECT, "Last event was correct", "mdi:check"),
            LabelButton(manager, entry, LABEL_FALSE, "Last event was false", "mdi:close"),
        ]
    )


class ApplySuggestionButton(WindowGuessEntity, ButtonEntity):
    _attr_name = "Apply suggested thresholds"
    _attr_icon = "mdi:auto-fix"

    def __init__(self, manager, entry):
        super().__init__(manager, entry, "apply_suggestion")

    async def async_press(self) -> None:
        if not await self._manager.async_apply_suggestion():
            raise HomeAssistantError("There is no suggestion to apply yet")


class LabelButton(WindowGuessEntity, ButtonEntity):
    def __init__(self, manager, entry, label, name, icon):
        super().__init__(manager, entry, f"label_{label}")
        self._label = label
        self._attr_name = name
        self._attr_icon = icon

    async def async_press(self) -> None:
        if not self._manager.async_label_event(self._label):
            raise HomeAssistantError("No detected event to label yet")
