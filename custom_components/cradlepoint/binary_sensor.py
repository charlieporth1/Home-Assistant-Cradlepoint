"""Binary sensors: port link, WAN connectivity, firmware update."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CradlepointCoordinator
from .entity import CradlepointEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord: CradlepointCoordinator = entry.runtime_data
    ents: list[BinarySensorEntity] = [PortLink(coord, n) for n in coord.data.ports]
    ents.append(WanConnected(coord, None))
    ents += [WanConnected(coord, uid) for uid in coord.data.wans]
    if coord.data.fw_update_available is not None:
        ents.append(FwUpdate(coord))
    async_add_entities(ents)


class PortLink(CradlepointEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    cp_role = "port_link"

    def __init__(self, coord: CradlepointCoordinator, port: int) -> None:
        super().__init__(coord, f"port{port}_link", f"Port {port} Link")
        self._port = port
        self.cp_key = port

    @property
    def is_on(self) -> bool | None:
        p = self.coordinator.data.ports.get(self._port)
        return p.link_up if p else None

    def cp_attrs(self) -> dict[str, Any]:
        p = self.coordinator.data.ports.get(self._port)
        return {"label": p.label, "speed": p.speed} if p else {}


class WanConnected(CradlepointEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coord: CradlepointCoordinator, uid: str | None) -> None:
        if uid is None:
            super().__init__(coord, "wan_connected", "Internet")
            self.cp_role = "internet"
        else:
            super().__init__(coord, f"wan_{uid}_connected", f"WAN {coord.data.wans[uid].name} Connected")
            self.cp_role = "wan_link"
            self.cp_key = uid
        self._uid = uid

    @property
    def is_on(self) -> bool | None:
        d = self.coordinator.data
        if self._uid is None:
            return d.wan_state == "connected" if d.wan_state else None
        w = d.wans.get(self._uid)
        return w.connected if w else None

    def cp_attrs(self) -> dict[str, Any]:
        d = self.coordinator.data
        if self._uid is None:
            return {"primary_device": d.primary_wan}
        w = d.wans.get(self._uid)
        return {"state": w.state, "primary": w.primary} if w else {}


class FwUpdate(CradlepointEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.UPDATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    cp_role = "fw_update"

    def __init__(self, coord: CradlepointCoordinator) -> None:
        super().__init__(coord, "fw_update", "Firmware Update Available")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.fw_update_available
