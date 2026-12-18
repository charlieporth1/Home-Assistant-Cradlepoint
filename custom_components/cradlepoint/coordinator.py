"""DataUpdateCoordinator + write actions for one Cradlepoint router."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    CradlepointApi,
    CradlepointApiError,
    CradlepointAuthError,
    CradlepointConnectionError,
    CradlepointError,
    DemoCradlepointApi,
)
from .const import DOMAIN, FIREWALL_TOGGLES, MANUFACTURER, POLL_PATHS
from .models import RouterData, encode_schedule, parse_router

_LOGGER = logging.getLogger(__name__)


class CradlepointCoordinator(DataUpdateCoordinator[RouterData]):
    """Polls one router and exposes write helpers."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: CradlepointApi | DemoCradlepointApi,
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.api = api
        self._prev: dict[str, tuple[float, int]] = {}
        self._unsupported: set[str] = set()
        self._vlan_prev_mode: dict[str, str] = {}
        self.raw: dict[str, Any] = {}

    # --------------------------------------------------------------- polling
    async def _fetch(self, path: str, required: bool) -> tuple[str, Any]:
        if path in self._unsupported:
            return path, None
        try:
            return path, await self.api.get(path)
        except CradlepointApiError as err:
            if required:
                raise
            # Not every model/firmware has every endpoint (e.g. no WiFi on
            # some IBRs, no power_usage on older firmware). Stop asking.
            if "not found" in str(err):
                self._unsupported.add(path)
            _LOGGER.debug("Optional endpoint %s failed: %s", path, err)
            return path, None

    async def _async_update_data(self) -> RouterData:
        try:
            results = await asyncio.gather(*(self._fetch(p, req) for p, req in POLL_PATHS))
        except CradlepointAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CradlepointConnectionError as err:
            raise UpdateFailed(str(err)) from err
        except CradlepointError as err:
            raise UpdateFailed(f"API error: {err}") from err
        self.raw = dict(results)
        return parse_router(self.raw, self._prev, time.monotonic())

    # ----------------------------------------------------------- device info
    @property
    def device_info(self) -> DeviceInfo:
        d = self.data
        return DeviceInfo(
            identifiers={(DOMAIN, self.config_entry.unique_id or self.config_entry.entry_id)},
            manufacturer=MANUFACTURER,
            model=d.model if d else None,
            name=self.config_entry.title,
            sw_version=d.firmware if d else None,
            configuration_url=getattr(self.api, "base_url", None),
            connections={("mac", d.mac)} if d and d.mac else set(),
        )

    # --------------------------------------------------------------- writes
    async def _write(self, method: str, path: str, value: Any = None, refresh: bool = True) -> Any:
        try:
            if method == "put":
                result = await self.api.put(path, value)
            elif method == "post":
                result = await self.api.post(path, value)
            else:
                result = await self.api.delete(path)
        except CradlepointError as err:
            raise HomeAssistantError(f"Cradlepoint {method.upper()} {path} failed: {err}") from err
        if refresh:
            await self.async_refresh()
        return result

    async def _index_of(self, list_path: str, match) -> int:
        try:
            items = await self.api.get(list_path)
        except CradlepointError as err:
            raise HomeAssistantError(f"Cannot read {list_path}: {err}") from err
        for i, item in enumerate(items or []):
            if isinstance(item, dict) and match(item):
                return i
        raise HomeAssistantError(f"Item not found in {list_path}")

    # ports
    async def async_set_port(self, port: int, enabled: bool) -> None:
        idx = await self._index_of("config/ethernet", lambda i: i.get("port") == port)
        await self._write("put", f"config/ethernet/{idx}/enabled", bool(enabled))

    # wifi
    async def async_set_wifi(self, enabled: bool) -> None:
        for ri in (self.data.radios if self.data else {}):
            await self._write("put", f"config/wlan/radio/{ri}/enabled", bool(enabled), refresh=False)
        await self.async_refresh()

    async def async_set_radio(self, radio: int, enabled: bool) -> None:
        await self._write("put", f"config/wlan/radio/{radio}/enabled", bool(enabled))

    async def async_set_ssid(
        self, radio: int, bss: int, *, enabled: bool | None = None, ssid: str | None = None,
        password: str | None = None, hidden: bool | None = None,
    ) -> None:
        base = f"config/wlan/radio/{radio}/bss/{bss}"
        if ssid is not None:
            if not 1 <= len(ssid) <= 32:
                raise ServiceValidationError("SSID must be 1-32 characters")
            await self._write("put", f"{base}/ssid", ssid, refresh=False)
        if password is not None:
            if not 8 <= len(password) <= 63:
                raise ServiceValidationError("WiFi password must be 8-63 characters")
            await self._write("put", f"{base}/wpapsk", password, refresh=False)
        if hidden is not None:
            await self._write("put", f"{base}/hidden", bool(hidden), refresh=False)
        if enabled is not None:
            await self._write("put", f"{base}/enabled", bool(enabled), refresh=False)
        await self.async_refresh()

    # wan
    async def async_set_wan(self, uid: str, enabled: bool) -> None:
        wan = self.data.wans.get(uid) if self.data else None
        if not wan or not wan.rule_id:
            raise HomeAssistantError(f"WAN device {uid} has no WAN profile to toggle")
        idx = await self._index_of("config/wan/rules2", lambda i: i.get("_id_") == wan.rule_id)
        await self._write("put", f"config/wan/rules2/{idx}/disabled", not enabled)

    # vlans
    async def async_set_vlan_enabled(self, uid: str, enabled: bool) -> None:
        vlan = self.data.vlans.get(uid) if self.data else None
        idx = await self._index_of("config/vlan", lambda i: i.get("uid") == uid)
        if enabled:
            mode = self._vlan_prev_mode.get(uid, "lan")
        else:
            if vlan and vlan.mode != "disabled":
                self._vlan_prev_mode[uid] = vlan.mode
            mode = "disabled"
        await self._write("put", f"config/vlan/{idx}/mode", mode)

    async def async_upsert_vlan(
        self, vid: int, uid: str | None, mode: str | None,
        tagged: list[int] | None, untagged: list[int] | None,
    ) -> None:
        vlans = await self.api.get("config/vlan") or []
        idx = next((i for i, v in enumerate(vlans) if v.get("vid") == vid
                    or (uid and v.get("uid") == uid)), None)
        ports = None
        if tagged is not None or untagged is not None:
            ports = [{"port": int(p), "mode": "tagged"} for p in tagged or []]
            ports += [{"port": int(p), "mode": "untagged"} for p in untagged or []]
        if idx is None:
            item = {"vid": vid, "uid": uid or f"VLAN {vid}", "mode": mode or "lan", "ports": ports or []}
            await self._write("post", "config/vlan", item)
            return
        if uid:
            await self._write("put", f"config/vlan/{idx}/uid", uid, refresh=False)
        await self._write("put", f"config/vlan/{idx}/vid", vid, refresh=False)
        if mode:
            await self._write("put", f"config/vlan/{idx}/mode", mode, refresh=False)
        if ports is not None:
            await self._write("put", f"config/vlan/{idx}/ports", ports, refresh=False)
        await self.async_refresh()

    async def async_delete_vlan(self, vid: int) -> None:
        idx = await self._index_of("config/vlan", lambda i: i.get("vid") == vid)
        if (await self.api.get(f"config/vlan/{idx}/mode")) == "wan":
            raise HomeAssistantError("Refusing to delete the WAN VLAN")
        await self._write("delete", f"config/vlan/{idx}")

    # lan networks / schedules
    async def _lan_index(self, network: str) -> int:
        def m(i: dict) -> bool:
            return network in (i.get("_id_"), i.get("name"))
        return await self._index_of("config/lan", m)

    async def async_set_lan_enabled(self, network: str, enabled: bool) -> None:
        idx = await self._lan_index(network)
        await self._write("put", f"config/lan/{idx}/enabled", bool(enabled))

    async def async_set_network_schedule(
        self, network: str, enabled: bool | None, days: list[str] | None = None,
        start_hour: int | None = None, end_hour: int | None = None,
    ) -> None:
        idx = await self._lan_index(network)
        if days is not None and start_hour is not None and end_hour is not None:
            await self._write("put", f"config/lan/{idx}/schedule/day",
                              encode_schedule(days, start_hour, end_hour), refresh=False)
        if enabled is not None:
            await self._write("put", f"config/lan/{idx}/schedule/enabled", bool(enabled), refresh=False)
        await self.async_refresh()

    async def async_set_reboot_schedule(self, value: dict[str, Any]) -> None:
        current = await self.api.get("config/system/reboot_schedule") or {}
        current.update({k: v for k, v in value.items() if v is not None})
        await self._write("put", "config/system/reboot_schedule", current)

    # firewall
    async def async_set_firewall_toggle(self, key: str, enabled: bool) -> None:
        path = FIREWALL_TOGGLES[key][0]
        await self._write("put", path, bool(enabled))

    async def async_set_forwarding(self, fid: str, enabled: bool) -> None:
        idx = await self._index_of("config/security/zfw/forwardings", lambda i: i.get("_id_") == fid)
        await self._write("put", f"config/security/zfw/forwardings/{idx}/enabled", bool(enabled))

    # system
    async def async_reboot(self) -> None:
        await self._write("put", "control/system/reboot", True, refresh=False)

    # raw
    async def async_api_get(self, path: str) -> Any:
        try:
            return await self.api.get(path)
        except CradlepointError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_api_set(self, path: str, value: Any, method: str = "put") -> Any:
        return await self._write(method, path, value)
