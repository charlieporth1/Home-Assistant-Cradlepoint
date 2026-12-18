"""Switches: ports, WiFi, SSIDs, WAN, VLANs, LAN networks, schedules, firewall."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import FIREWALL_TOGGLES
from .coordinator import CradlepointCoordinator
from .entity import CradlepointEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord: CradlepointCoordinator = entry.runtime_data
    d = coord.data
    ents: list[SwitchEntity] = [PortSwitch(coord, n) for n in d.ports]
    if d.radios:
        ents.append(WifiSwitch(coord))
        ents += [RadioSwitch(coord, ri) for ri in d.radios]
        ents += [SsidSwitch(coord, key) for key in d.ssids]
    ents += [WanSwitch(coord, uid) for uid, w in d.wans.items() if w.rule_id]
    ents += [VlanSwitch(coord, uid) for uid, v in d.vlans.items() if v.mode != "wan"]
    for lid in d.lans:
        ents += [LanSwitch(coord, lid), LanScheduleSwitch(coord, lid)]
    ents += [FirewallToggle(coord, key) for key in FIREWALL_TOGGLES if key in d.firewall_toggles]
    ents += [ForwardingSwitch(coord, fid) for fid in d.forwardings]
    async_add_entities(ents)


class _Base(CradlepointEntity, SwitchEntity):
    _attr_device_class = SwitchDeviceClass.SWITCH

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, on: bool) -> None:  # pragma: no cover
        raise NotImplementedError


class PortSwitch(_Base):
    _attr_icon = "mdi:ethernet"
    cp_role = "port"

    def __init__(self, coord: CradlepointCoordinator, port: int) -> None:
        super().__init__(coord, f"port{port}_enabled", f"Port {port}")
        self._port = port
        self.cp_key = port

    @property
    def _p(self):
        return self.coordinator.data.ports.get(self._port)

    @property
    def available(self) -> bool:
        return super().available and self._p is not None

    @property
    def is_on(self) -> bool | None:
        return self._p.enabled if self._p else None

    def cp_attrs(self) -> dict[str, Any]:
        p = self._p
        if not p:
            return {}
        return {"label": p.label, "link": "up" if p.link_up else "down", "speed": p.speed,
                "is_wan": p.is_wan, "errors": p.errors, "vlans_tagged": p.vlans_tagged,
                "vlans_untagged": p.vlans_untagged}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_port(self._port, on)


class WifiSwitch(_Base):
    _attr_icon = "mdi:wifi"
    cp_role = "wifi"

    def __init__(self, coord: CradlepointCoordinator) -> None:
        super().__init__(coord, "wifi", "WiFi")

    @property
    def is_on(self) -> bool:
        return any(r.enabled for r in self.coordinator.data.radios.values())

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_wifi(on)


class RadioSwitch(_Base):
    _attr_icon = "mdi:access-point"
    cp_role = "radio"

    def __init__(self, coord: CradlepointCoordinator, radio: int) -> None:
        band = coord.data.radios[radio].band
        super().__init__(coord, f"radio{radio}", f"WiFi {band}")
        self._radio = radio
        self.cp_key = radio

    @property
    def is_on(self) -> bool | None:
        r = self.coordinator.data.radios.get(self._radio)
        return r.enabled if r else None

    def cp_attrs(self) -> dict[str, Any]:
        r = self.coordinator.data.radios.get(self._radio)
        return {"band": r.band, "channel": r.channel, "clients": r.clients} if r else {}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_radio(self._radio, on)


class SsidSwitch(_Base):
    _attr_icon = "mdi:wifi-settings"
    cp_role = "ssid"

    def __init__(self, coord: CradlepointCoordinator, key: str) -> None:
        s = coord.data.ssids[key]
        super().__init__(coord, f"ssid{key}", f"SSID {s.band} #{s.bss + 1}")
        self._key = key
        self.cp_key = key

    @property
    def _s(self):
        return self.coordinator.data.ssids.get(self._key)

    @property
    def is_on(self) -> bool | None:
        return self._s.enabled if self._s else None

    def cp_attrs(self) -> dict[str, Any]:
        s = self._s
        if not s:
            return {}
        r = self.coordinator.data.radios.get(s.radio)
        return {"ssid": s.ssid, "band": s.band, "radio": s.radio, "bss": s.bss, "hidden": s.hidden,
                "security": s.authmode, "clients": s.clients, "radio_enabled": r.enabled if r else None}

    async def _set(self, on: bool) -> None:
        s = self._s
        await self.coordinator.async_set_ssid(s.radio, s.bss, enabled=on)


class WanSwitch(_Base):
    _attr_icon = "mdi:wan"
    cp_role = "wan"

    def __init__(self, coord: CradlepointCoordinator, uid: str) -> None:
        w = coord.data.wans[uid]
        super().__init__(coord, f"wan_{uid}", f"WAN {w.name}")
        self._uid = uid
        self.cp_key = uid

    @property
    def is_on(self) -> bool | None:
        w = self.coordinator.data.wans.get(self._uid)
        return w.enabled if w else None

    def cp_attrs(self) -> dict[str, Any]:
        w = self.coordinator.data.wans.get(self._uid)
        if not w:
            return {}
        return {"name": w.name, "type": w.type, "state": w.state, "primary": w.primary,
                "profile": w.rule_name, "ip_address": w.ip_address, "uptime": w.uptime,
                **{f"signal_{k}": v for k, v in w.signal.items() if v is not None}}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_wan(self._uid, on)


class VlanSwitch(_Base):
    _attr_icon = "mdi:lan"
    cp_role = "vlan"

    def __init__(self, coord: CradlepointCoordinator, uid: str) -> None:
        v = coord.data.vlans[uid]
        super().__init__(coord, f"vlan_{v.vid}", f"VLAN {v.vid} ({uid})")
        self._uid = uid
        self.cp_key = v.vid

    @property
    def available(self) -> bool:
        return super().available and self._uid in self.coordinator.data.vlans

    @property
    def is_on(self) -> bool | None:
        v = self.coordinator.data.vlans.get(self._uid)
        return v.enabled if v else None

    def cp_attrs(self) -> dict[str, Any]:
        v = self.coordinator.data.vlans.get(self._uid)
        return {"name": v.uid, "vid": v.vid, "mode": v.mode, "ports": v.ports} if v else {}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_vlan_enabled(self._uid, on)


class LanSwitch(_Base):
    _attr_icon = "mdi:server-network"
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "lan"

    def __init__(self, coord: CradlepointCoordinator, lid: str) -> None:
        super().__init__(coord, f"lan_{lid}", f"Network {coord.data.lans[lid].name}")
        self._lid = lid
        self.cp_key = lid

    @property
    def is_on(self) -> bool | None:
        lan = self.coordinator.data.lans.get(self._lid)
        return lan.enabled if lan else None

    def cp_attrs(self) -> dict[str, Any]:
        lan = self.coordinator.data.lans.get(self._lid)
        return {"name": lan.name, "ip_address": lan.ip_address, "netmask": lan.netmask} if lan else {}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_lan_enabled(self._lid, on)


class LanScheduleSwitch(_Base):
    _attr_icon = "mdi:calendar-clock"
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "lan_schedule"

    def __init__(self, coord: CradlepointCoordinator, lid: str) -> None:
        super().__init__(coord, f"lan_{lid}_schedule", f"Network {coord.data.lans[lid].name} Schedule")
        self._lid = lid
        self.cp_key = lid

    @property
    def is_on(self) -> bool | None:
        lan = self.coordinator.data.lans.get(self._lid)
        return lan.schedule_enabled if lan else None

    def cp_attrs(self) -> dict[str, Any]:
        lan = self.coordinator.data.lans.get(self._lid)
        if not lan:
            return {}
        return {"name": lan.name, "schedule": {
            day: _hours_str(h) for day, h in lan.schedule.items()}}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_network_schedule(self._lid, on)


def _hours_str(hours: list[int]) -> str:
    """[8,9,10,13] -> '08:00-11:00, 13:00-14:00'."""
    if not hours:
        return "off"
    out, start, prev = [], hours[0], hours[0]
    for h in hours[1:] + [None]:
        if h is not None and h == prev + 1:
            prev = h
            continue
        out.append(f"{start:02d}:00-{(prev + 1) % 24:02d}:00")
        if h is not None:
            start = prev = h
    return ", ".join(out)


class FirewallToggle(_Base):
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "firewall"

    def __init__(self, coord: CradlepointCoordinator, key: str) -> None:
        _path, name, icon = FIREWALL_TOGGLES[key]
        super().__init__(coord, f"fw_{key}", name)
        self._key = key
        self._attr_icon = icon
        self.cp_key = key

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.firewall_toggles.get(self._key)

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_firewall_toggle(self._key, on)


class ForwardingSwitch(_Base):
    _attr_icon = "mdi:wall-fire"
    _attr_entity_category = EntityCategory.CONFIG
    cp_role = "forwarding"

    def __init__(self, coord: CradlepointCoordinator, fid: str) -> None:
        f = coord.data.forwardings[fid]
        super().__init__(coord, f"fwd_{fid}", f"Firewall: {f.name}")
        self._fid = fid
        self.cp_key = fid

    @property
    def available(self) -> bool:
        return super().available and self._fid in self.coordinator.data.forwardings

    @property
    def is_on(self) -> bool | None:
        f = self.coordinator.data.forwardings.get(self._fid)
        return f.enabled if f else None

    def cp_attrs(self) -> dict[str, Any]:
        f = self.coordinator.data.forwardings.get(self._fid)
        return {"src_zone": f.src, "dst_zone": f.dst, "policy": f.policy, "action": f.action} if f else {}

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_forwarding(self._fid, on)
