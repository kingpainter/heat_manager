"""Heat Manager — button platform: a House Voice test briefing.

Pressing the button sends one dry-run briefing to House Voice. Nothing is
spoken, but House Voice answers as it would for a real briefing, so the answer
shows whether the link works. The answer is shown as a persistent notification.
"""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import HeatManagerCoordinator

PARALLEL_UPDATES = 1
NOTIFICATION_ID = "heat_manager_house_voice_test"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: HeatManagerCoordinator = entry.runtime_data
    async_add_entities([HouseVoiceTestButton(coordinator, entry)])


class HouseVoiceTestButton(ButtonEntity):
    """Sends a dry-run House Voice briefing and shows the answer."""

    _attr_has_entity_name = True
    _attr_translation_key = "house_voice_test"
    _attr_icon = "mdi:bullhorn-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HeatManagerCoordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_house_voice_test"
        self._attr_device_info = coordinator.global_device_info()

    async def async_press(self) -> None:
        result = await self._coordinator.house_voice.async_send_test_briefing()
        name = str(result.get("result") or "no_answer")
        if result.get("error"):
            name = f"{name} ({result['error']})"
        persistent_notification.async_create(
            self._coordinator.hass,
            self._coordinator.text("notify.hv_test_result", result=name),
            title=self._coordinator.text("notify.hv_test_title"),
            notification_id=NOTIFICATION_ID,
        )
