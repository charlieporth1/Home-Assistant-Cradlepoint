"""Cradlepoint (NetCloud OS) routers for Home Assistant."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CradlepointApi, DemoCradlepointApi
from .const import (
    CARD_VERSION,
    CONF_DEMO_MODE,
    CONF_DEMO_MODEL,
    CONF_SCAN_INTERVAL,
    CONF_TIMEOUT,
    CONF_USE_HTTPS,
    CONF_VERIFY_SSL,
    DAYS,
    DEFAULT_DEMO_MODEL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DOMAIN,
    FRONTEND_URL,
    PLATFORMS,
    SERVICE_API_GET,
    SERVICE_API_SET,
    SERVICE_DELETE_VLAN,
    SERVICE_REBOOT,
    SERVICE_SET_FIREWALL_FORWARDING,
    SERVICE_SET_NETWORK_SCHEDULE,
    SERVICE_SET_PORT,
    SERVICE_SET_REBOOT_SCHEDULE,
    SERVICE_SET_VLAN,
    SERVICE_SET_WAN,
    SERVICE_SET_WIFI,
)
from .coordinator import CradlepointCoordinator

_LOGGER = logging.getLogger(__name__)

type CradlepointConfigEntry = ConfigEntry[CradlepointCoordinator]

ATTR_DEVICE_ID = "device_id"


def build_api(hass: HomeAssistant, data: dict[str, Any], timeout: int = DEFAULT_TIMEOUT):
    if data.get(CONF_DEMO_MODE):
        return DemoCradlepointApi(data.get(CONF_HOST, "demo"), data.get(CONF_DEMO_MODEL, DEFAULT_DEMO_MODEL),
                                  data.get("name") or data.get(CONF_HOST, "Demo"))
    return CradlepointApi(
        async_get_clientsession(hass),
        host=data[CONF_HOST],
        username=data[CONF_USERNAME],
        password=data[CONF_PASSWORD],
        port=data.get(CONF_PORT) or None,
        use_https=data.get(CONF_USE_HTTPS, True),
        verify_ssl=data.get(CONF_VERIFY_SSL, False),
        timeout=timeout,
    )


async def async_setup_entry(hass: HomeAssistant, entry: CradlepointConfigEntry) -> bool:
    await _async_register_frontend(hass)
    _async_register_services(hass)
    api = build_api(hass, dict(entry.data), int(entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)))
    coord = CradlepointCoordinator(
        hass, entry, api, int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    )
    await coord.async_config_entry_first_refresh()
    entry.runtime_data = coord
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: CradlepointConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


# ------------------------------------------------------------------ frontend
async def _async_register_frontend(hass: HomeAssistant) -> None:
    key = f"{DOMAIN}_frontend"
    if hass.data.get(key):
        return
    hass.data[key] = True
    path = Path(__file__).parent / "frontend" / "cradlepoint-card.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FRONTEND_URL, str(path), cache_headers=False)]
    )
    add_extra_js_url(hass, f"{FRONTEND_URL}?v={CARD_VERSION}")


# ------------------------------------------------------------------ services
def _coordinator(hass: HomeAssistant, call: ServiceCall) -> CradlepointCoordinator:
    entries = [e for e in hass.config_entries.async_loaded_entries(DOMAIN)]
    if not entries:
        raise HomeAssistantError("No Cradlepoint routers are configured")
    device_id = call.data.get(ATTR_DEVICE_ID)
    if isinstance(device_id, list):
        device_id = device_id[0] if device_id else None
    if device_id:
        dev = dr.async_get(hass).async_get(device_id)
        if dev:
            for e in entries:
                if e.entry_id in dev.config_entries:
                    return e.runtime_data
        raise HomeAssistantError(f"Device {device_id} is not a Cradlepoint router")
    if len(entries) == 1:
        return entries[0].runtime_data
    raise HomeAssistantError("Several Cradlepoint routers are configured; pass device_id")


BASE = {vol.Optional(ATTR_DEVICE_ID): vol.Any(cv.string, [cv.string])}
HOUR = vol.All(vol.Coerce(int), vol.Range(min=0, max=24))


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_REBOOT):
        return

    async def reboot(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_reboot()

    async def set_port(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_set_port(call.data["port"], call.data["enabled"])

    async def set_wifi(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        radio, bss = call.data.get("radio"), call.data.get("bss")
        if radio is None:
            if "enabled" not in call.data:
                raise HomeAssistantError("Pass 'enabled' to toggle all WiFi, or radio/bss to edit an SSID")
            await c.async_set_wifi(call.data["enabled"])
            return
        if bss is None:
            if "enabled" in call.data:
                await c.async_set_radio(radio, call.data["enabled"])
            return
        await c.async_set_ssid(radio, bss, enabled=call.data.get("enabled"), ssid=call.data.get("ssid"),
                               password=call.data.get("password"), hidden=call.data.get("hidden"))

    async def set_wan(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_set_wan(call.data["wan"], call.data["enabled"])

    async def set_vlan(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_upsert_vlan(
            call.data["vid"], call.data.get("name"), call.data.get("mode"),
            call.data.get("tagged_ports"), call.data.get("untagged_ports"))

    async def delete_vlan(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_delete_vlan(call.data["vid"])

    async def set_network_schedule(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_set_network_schedule(
            call.data["network"], call.data.get("enabled"), call.data.get("days"),
            call.data.get("start_hour"), call.data.get("end_hour"))

    async def set_reboot_schedule(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_set_reboot_schedule(
            {k: call.data.get(k) for k in ("frequency", "time", "day_of_week", "day_of_month")})

    async def set_forwarding(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        target = call.data["forwarding"]
        for fid, f in c.data.forwardings.items():
            if target in (fid, f.name):
                await c.async_set_forwarding(fid, call.data["enabled"])
                return
        raise HomeAssistantError(f"Zone forwarding '{target}' not found")

    async def api_get(call: ServiceCall) -> ServiceResponse:
        return {"data": await _coordinator(hass, call).async_api_get(call.data["path"])}

    async def api_set(call: ServiceCall) -> ServiceResponse:
        res = await _coordinator(hass, call).async_api_set(
            call.data["path"], call.data.get("value"), call.data.get("method", "put"))
        return {"data": res}

    reg = hass.services.async_register
    reg(DOMAIN, SERVICE_REBOOT, reboot, vol.Schema(BASE))
    reg(DOMAIN, SERVICE_SET_PORT, set_port, vol.Schema(
        {**BASE, vol.Required("port"): vol.Coerce(int), vol.Required("enabled"): cv.boolean}))
    reg(DOMAIN, SERVICE_SET_WIFI, set_wifi, vol.Schema({
        **BASE, vol.Optional("radio"): vol.Coerce(int), vol.Optional("bss"): vol.Coerce(int),
        vol.Optional("enabled"): cv.boolean, vol.Optional("ssid"): vol.All(cv.string, vol.Length(1, 32)),
        vol.Optional("password"): vol.All(cv.string, vol.Length(8, 63)), vol.Optional("hidden"): cv.boolean}))
    reg(DOMAIN, SERVICE_SET_WAN, set_wan, vol.Schema(
        {**BASE, vol.Required("wan"): cv.string, vol.Required("enabled"): cv.boolean}))
    reg(DOMAIN, SERVICE_SET_VLAN, set_vlan, vol.Schema({
        **BASE, vol.Required("vid"): vol.All(vol.Coerce(int), vol.Range(1, 4094)),
        vol.Optional("name"): cv.string, vol.Optional("mode"): vol.In(["lan", "wan", "disabled"]),
        vol.Optional("tagged_ports"): [vol.Coerce(int)], vol.Optional("untagged_ports"): [vol.Coerce(int)]}))
    reg(DOMAIN, SERVICE_DELETE_VLAN, delete_vlan, vol.Schema(
        {**BASE, vol.Required("vid"): vol.Coerce(int)}))
    reg(DOMAIN, SERVICE_SET_NETWORK_SCHEDULE, set_network_schedule, vol.Schema({
        **BASE, vol.Required("network"): cv.string, vol.Optional("enabled"): cv.boolean,
        vol.Optional("days"): [vol.In(DAYS + [d[:3] for d in DAYS])],
        vol.Optional("start_hour"): HOUR, vol.Optional("end_hour"): HOUR}))
    reg(DOMAIN, SERVICE_SET_REBOOT_SCHEDULE, set_reboot_schedule, vol.Schema({
        **BASE, vol.Required("frequency"): vol.In(["never", "daily", "weekly", "monthly"]),
        vol.Optional("time"): cv.string,
        vol.Optional("day_of_week"): vol.All(vol.Coerce(int), vol.Range(0, 6)),
        vol.Optional("day_of_month"): vol.All(vol.Coerce(int), vol.Range(1, 31))}))
    reg(DOMAIN, SERVICE_SET_FIREWALL_FORWARDING, set_forwarding, vol.Schema(
        {**BASE, vol.Required("forwarding"): cv.string, vol.Required("enabled"): cv.boolean}))
    reg(DOMAIN, SERVICE_API_GET, api_get, vol.Schema({**BASE, vol.Required("path"): cv.string}),
        supports_response=SupportsResponse.ONLY)
    reg(DOMAIN, SERVICE_API_SET, api_set, vol.Schema({
        **BASE, vol.Required("path"): cv.string, vol.Optional("value"): object,
        vol.Optional("method", default="put"): vol.In(["put", "post", "delete"])}),
        supports_response=SupportsResponse.OPTIONAL)
