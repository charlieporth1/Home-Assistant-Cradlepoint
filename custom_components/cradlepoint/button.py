"""Buttons: reboot and refresh."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CradlepointCoordinator
from .entity import CradlepointEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord: CradlepointCoordinator = entry.runtime_data
    async_add_entities([RebootButton(coord), RefreshButton(coord)])


class RebootButton(CradlepointEntity, ButtonEntity):
    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "reboot"

    def __init__(self, coord: CradlepointCoordinator) -> None:
        super().__init__(coord, "reboot", "Reboot")

    async def async_press(self) -> None:
        await self.coordinator.async_reboot()


class RefreshButton(CradlepointEntity, ButtonEntity):
    _attr_icon = "mdi:refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    cp_role = "refresh"

    def __init__(self, coord: CradlepointCoordinator) -> None:
        super().__init__(coord, "refresh", "Refresh")

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()
