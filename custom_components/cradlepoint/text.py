"""Text entities: edit WiFi SSID names and passwords."""

from __future__ import annotations

from typing import Any

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CradlepointCoordinator
from .entity import CradlepointEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord: CradlepointCoordinator = entry.runtime_data
    ents: list[TextEntity] = []
    for key, s in coord.data.ssids.items():
        ents.append(SsidName(coord, key))
        if s.has_psk:
            ents.append(SsidPassword(coord, key))
    async_add_entities(ents)


class SsidName(CradlepointEntity, TextEntity):
    _attr_icon = "mdi:form-textbox"
    _attr_native_min = 1
    _attr_native_max = 32
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "ssid_name"

    def __init__(self, coord: CradlepointCoordinator, key: str) -> None:
        s = coord.data.ssids[key]
        super().__init__(coord, f"ssid{key}_name", f"SSID {s.band} #{s.bss + 1} Name")
        self._key = key
        self.cp_key = key

    @property
    def native_value(self) -> str | None:
        s = self.coordinator.data.ssids.get(self._key)
        return s.ssid if s and s.ssid else None

    async def async_set_value(self, value: str) -> None:
        s = self.coordinator.data.ssids[self._key]
        await self.coordinator.async_set_ssid(s.radio, s.bss, ssid=value)


class SsidPassword(CradlepointEntity, TextEntity):
    """Write-only: the router only returns the PSK encrypted, so the state is masked."""

    _attr_icon = "mdi:form-textbox-password"
    _attr_mode = TextMode.PASSWORD
    _attr_native_min = 0
    _attr_native_max = 63
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "ssid_password"

    def __init__(self, coord: CradlepointCoordinator, key: str) -> None:
        s = coord.data.ssids[key]
        super().__init__(coord, f"ssid{key}_password", f"SSID {s.band} #{s.bss + 1} Password")
        self._key = key
        self.cp_key = key

    @property
    def native_value(self) -> str:
        return "********"

    def cp_attrs(self) -> dict[str, Any]:
        s = self.coordinator.data.ssids.get(self._key)
        return {"ssid": s.ssid, "write_only": True} if s else {}

    async def async_set_value(self, value: str) -> None:
        if value == "********":
            return
        if not 8 <= len(value) <= 63:
            raise ServiceValidationError("WiFi password must be 8-63 characters")
        s = self.coordinator.data.ssids[self._key]
        await self.coordinator.async_set_ssid(s.radio, s.bss, password=value)
