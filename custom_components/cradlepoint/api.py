"""Async client for the Cradlepoint NetCloud OS (NCOS) local REST API.

Every Cradlepoint router running NCOS (E100/E102/E300/E320/E400, IBR, AER, R,
CBA, L950, ...) exposes the same local configuration-store API used by its web UI:

    GET    /api/<tree>/<path>            -> {"success": true, "data": ...}
    PUT    /api/<tree>/<path>   data=<json>   (replace a value)
    POST   /api/<tree>/<path>   data=<json>   (append to a list)
    DELETE /api/<tree>/<path>

where <tree> is ``status`` (read-only telemetry), ``config`` (persistent
configuration) or ``control`` (actions such as reboot).

Newer firmware (7.2x+) requires HTTP Basic auth; older firmware uses Digest.
This client tries Basic first and transparently switches to Digest when the
router asks for it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)


class CradlepointError(Exception):
    """Base error."""


class CradlepointConnectionError(CradlepointError):
    """Router unreachable."""


class CradlepointAuthError(CradlepointError):
    """Bad credentials."""


class CradlepointApiError(CradlepointError):
    """Router replied with success=false."""


def _parse_digest_challenge(header: str) -> dict[str, str]:
    return {k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', header)}


class CradlepointApi:
    """Thin async wrapper around the NCOS REST API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        username: str,
        password: str,
        port: int | None = None,
        use_https: bool = True,
        verify_ssl: bool = False,
        timeout: int = 15,
    ) -> None:
        self._session = session
        self.host = host.strip().rstrip("/")
        for prefix in ("https://", "http://"):
            if self.host.startswith(prefix):
                use_https = prefix == "https://"
                self.host = self.host[len(prefix):]
        self.port = port
        self.use_https = use_https
        self._username = username
        self._password = password
        self._ssl: bool | None = None if verify_ssl else False
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._digest: dict[str, str] | None = None
        self._nc = 0
        self._lock = asyncio.Semaphore(4)

    # ------------------------------------------------------------------ urls
    @property
    def base_url(self) -> str:
        scheme = "https" if self.use_https else "http"
        port = f":{self.port}" if self.port else ""
        return f"{scheme}://{self.host}{port}"

    def _url(self, path: str) -> str:
        return f"{self.base_url}/api/{path.strip('/')}"

    # ------------------------------------------------------------------ auth
    def _digest_header(self, method: str, url: str) -> str:
        assert self._digest is not None
        ch = self._digest
        uri = "/" + url.split("/", 3)[3]
        realm, nonce = ch.get("realm", ""), ch.get("nonce", "")
        algo = ch.get("algorithm", "MD5").upper()
        h = hashlib.sha256 if algo.startswith("SHA-256") else hashlib.md5
        self._nc += 1
        nc = f"{self._nc:08x}"
        cnonce = os.urandom(8).hex()
        ha1 = h(f"{self._username}:{realm}:{self._password}".encode()).hexdigest()
        ha2 = h(f"{method}:{uri}".encode()).hexdigest()
        qop = "auth" if "auth" in ch.get("qop", "").split(",") else ""
        if qop:
            resp = h(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}".encode()).hexdigest()
        else:
            resp = h(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
        parts = [
            f'username="{self._username}"', f'realm="{realm}"', f'nonce="{nonce}"',
            f'uri="{uri}"', f'response="{resp}"', f"algorithm={ch.get('algorithm', 'MD5')}",
        ]
        if qop:
            parts += [f"qop={qop}", f"nc={nc}", f'cnonce="{cnonce}"']
        if "opaque" in ch:
            parts.append(f'opaque="{ch["opaque"]}"')
        return "Digest " + ", ".join(parts)

    # --------------------------------------------------------------- request
    async def _request(self, method: str, path: str, value: Any = None, _retry: bool = True) -> Any:
        url = self._url(path)
        headers = {"Accept": "application/json"}
        auth = None
        if self._digest is not None:
            headers["Authorization"] = self._digest_header(method, url)
        else:
            auth = aiohttp.BasicAuth(self._username, self._password)
        body = None
        if value is not None or method in ("PUT", "POST"):
            body = {"data": json.dumps(value)}
        try:
            async with self._lock, self._session.request(
                method, url, auth=auth, headers=headers, data=body,
                ssl=self._ssl, timeout=self._timeout,
            ) as resp:
                text = await resp.text()
                if resp.status == 401:
                    www = resp.headers.get("WWW-Authenticate", "")
                    if www.lower().startswith("digest") and _retry:
                        self._digest = _parse_digest_challenge(www)
                        return await self._request(method, path, value, _retry=False)
                    raise CradlepointAuthError("Invalid username or password")
                if resp.status == 403:
                    raise CradlepointAuthError("Access forbidden (user lacks admin rights?)")
                if resp.status == 404:
                    raise CradlepointApiError(f"{path}: not found")
                if resp.status >= 400:
                    raise CradlepointApiError(f"{path}: HTTP {resp.status}")
        except (aiohttp.ClientConnectorError, aiohttp.ServerDisconnectedError,
                aiohttp.ClientOSError, asyncio.TimeoutError) as err:
            raise CradlepointConnectionError(f"Cannot reach {self.base_url}: {err}") from err
        except aiohttp.ClientError as err:
            raise CradlepointConnectionError(str(err)) from err

        try:
            payload = json.loads(text, strict=False)
        except ValueError as err:
            raise CradlepointApiError(f"{path}: non-JSON reply (is this a Cradlepoint?)") from err
        if not isinstance(payload, dict) or "success" not in payload:
            raise CradlepointApiError(f"{path}: unexpected reply")
        if not payload["success"]:
            reason = payload.get("reason") or payload.get("data")
            if isinstance(reason, str) and "authentication" in reason.lower():
                if _retry and self._digest is not None:
                    # Router wants Basic instead of Digest.
                    self._digest = None
                    return await self._request(method, path, value, _retry=False)
                raise CradlepointAuthError(reason)
            raise CradlepointApiError(f"{path}: {reason}")
        return payload.get("data")

    async def get(self, path: str) -> Any:
        return await self._request("GET", path)

    async def put(self, path: str, value: Any) -> Any:
        _LOGGER.debug("PUT %s = %s", path, value if "psk" not in path else "***")
        return await self._request("PUT", path, value)

    async def post(self, path: str, value: Any) -> Any:
        return await self._request("POST", path, value)

    async def delete(self, path: str) -> Any:
        return await self._request("DELETE", path)

    async def async_close(self) -> None:
        """Nothing to close; the session is shared by Home Assistant."""


# ======================================================================
# Demo / simulator
# ======================================================================

def _demo_vlan_device(uid: str) -> dict[str, Any]:
    return {"info": {"uid": uid, "type": "ethernet", "iface": f"{uid}1"},
            "stats": {"in": 0, "out": 0, "ipackets": 0, "opackets": 0,
                      "ierrors": 0, "oerrors": 0, "idrops": 0, "odrops": 0},
            "status": {"link_state": "up"}}


def _demo_tree(model: str, name: str) -> dict[str, Any]:
    nports = {"E400": 6, "E300": 5, "IBR9": 4, "R190": 5}.get(model[:4], 5)
    eth_status = []
    eth_cfg = []
    for p in range(nports):
        label = "Ethernet WAN" if p == 0 else f"Ethernet {p}"
        up = p in (0, 1, 2)
        eth_status.append({
            "port": p, "port_name": label, "enabled": True, "config": "auto",
            "link": "up" if up else "down", "link_speed": "1000FD" if up else "Unknown",
            "vlan": {"tagged": [], "untagged": [2] if p == 0 else [1], "trunk": []},
            "incoming": {"bytes": 10_000_000 * (p + 1), "packets": 1000, "errors": 0},
            "outgoing": {"bytes": 20_000_000 * (p + 1), "packets": 2000, "errors": 0},
        })
        eth_cfg.append({"enabled": True, "port": p, "port_name": label, "link_speed": None})

    def bss(ssid: str, uid: str, enabled: bool = True) -> dict[str, Any]:
        return {"ssid": ssid, "uid": uid, "enabled": enabled, "hidden": False,
                "authmode": "wpa2psk", "wpapsk": "$0$demo$encrypted=="}

    return {
        "status": {
            "product_info": {"mac0": "00:30:44:de:" + hashlib.md5(name.encode()).hexdigest()[:2]
                             + ":" + hashlib.md5(name.encode()).hexdigest()[2:4],
                             "product_name": model, "company_name": "Cradlepoint, Inc."},
            "fw_info": {"major_version": 7, "minor_version": 26, "patch_version": 41,
                        "fw_update_available": False},
            "system": {"cpu": {"user": 0.12, "nice": 0.0, "system": 0.05},
                       "memory": {"memtotal": 960147456, "memavailable": 446717952},
                       "uptime": 3600.0, "temperature": 52, "modem_temperature": 41,
                       "load_avg": {"1min": 0.8, "5min": 0.7, "15min": 0.6}},
            "mount": {"filesystem": "done", "disk_usage": {"total_bytes": 7591673856,
                                                          "free_bytes": 6945107968}},
            "power_usage": {"system_power": 3.2, "cpu_power": 0.5, "modem_power": 0.6,
                            "wifi_power": 3.0, "ethernet_ports_power": 0.9, "total": 8.2},
            "ethernet": eth_status,
            "wan": {
                "devices": {
                    "ethernet-wan": {
                        "info": {"type": "ethernet", "port": "0", "product": "Ethernet"},
                        "config": {"_id_": "00000008-demo"},
                        "status": {"connection_state": "connected", "summary": "connected",
                                   "uptime": 3500.0},
                        "stats": {"in": 1_000_000_000, "out": 500_000_000},
                    },
                    "mdm-demo1234": {
                        "info": {"type": "mdm", "port": "int1", "product": "Internal 5G"},
                        "config": {"_id_": "00000006-demo"},
                        "status": {"connection_state": "connected", "summary": "connected",
                                   "uptime": 3400.0, "signal_strength": "88",
                                   "cellular_health_score": 82.0,
                                   "cellular_health_category": "excellent"},
                        "diagnostics": {"DBM": "-60", "SINR": "15.2", "RSRP": "-88", "RSRQ": "-9",
                                        "CARRID": "Demo Mobile", "SERDIS": "5G", "RFBAND": "Band 71",
                                        "PRD": "Internal 5G (SIM1)"},
                        "stats": {"in": 9_000_000_000, "out": 1_000_000_000},
                    },
                },
                "stats": {"bps": 2_000_000, "ibps": 1_500_000, "obps": 500_000,
                          "in": 10_000_000_000, "out": 1_500_000_000},
                "connection_state": "connected",
                "primary_device": "mdm-demo1234",
            },
            "lan": {"stats": {"bps": 8_000_000, "ibps": 4_000_000, "obps": 4_000_000,
                              "in": 50_000_000_000, "out": 90_000_000_000},
                    "devices": {"ethernet-lan": _demo_vlan_device("lan"),
                                "ethernet-guest": _demo_vlan_device("guest")},
                    "clients": [{"mac": f"aa:bb:cc:00:02:{i:02x}", "ip_address": f"192.168.0.{50 + i}",
                                 "port": 1, "vlan": 1 if i < 7 else 20} for i in range(10)]
                               + [{"mac": "aa:bb:cc:00:00:01", "ip_address": "192.168.0.90"}]},
            "wlan": {"state": "On", "radio": [
                {"band": "2.4 GHz", "channel": 6, "clients": [{"bss": 0, "mac": "aa:bb:cc:00:00:01"}] * 5},
                {"band": "5 GHz", "channel": 149, "clients": [{"bss": 0, "mac": "aa:bb:cc:00:00:02"}] * 9},
            ]},
            "dhcpd": {"leases": [{"mac": f"aa:bb:cc:00:01:{i:02x}"} for i in range(23)]},
            "firewall": {"state_timeouts": {"state_entry_count": 1234, "state_entry_limit": 131072}},
        },
        "config": {
            "ethernet": eth_cfg,
            "vlan": [
                {"uid": "wan", "vid": 2, "mode": "wan", "ports": [{"port": 0, "mode": "untagged"}]},
                {"uid": "lan", "vid": 1, "mode": "lan",
                 "ports": [{"port": p, "mode": "untagged"} for p in range(1, nports)]},
                {"uid": "guest", "vid": 20, "mode": "lan", "ports": [{"port": 1, "mode": "tagged"}]},
                {"uid": "iot", "vid": 30, "mode": "disabled", "ports": []},
            ],
            "wan": {"rules2": [
                {"_id_": "00000008-demo", "trigger_name": "Ethernet WAN", "priority": 1},
                {"_id_": "00000006-demo", "trigger_name": "Internal 5G Modem", "priority": 2},
            ]},
            "lan": [
                {"_id_": "lan-0", "name": "Primary LAN", "enabled": True, "ip_address": "192.168.0.1",
                 "netmask": "255.255.255.0",
                 "schedule": {"enabled": False, "day": {f"dow_{i}": 0 for i in range(1, 8)}}},
                {"_id_": "lan-1", "name": "Guest LAN", "enabled": True, "ip_address": "192.168.10.1",
                 "netmask": "255.255.255.0",
                 "schedule": {"enabled": True, "day": {"dow_1": 0, "dow_2": 130816, "dow_3": 130816,
                                                       "dow_4": 130816, "dow_5": 130816,
                                                       "dow_6": 130816, "dow_7": 0}}},
            ],
            "wlan": {"radio": [
                {"enabled": True, "wifi_band": "2.4", "bss": [bss(f"{name}", "wireless0"),
                                                               bss(f"{name}-Guest", "wireless1")]},
                {"enabled": True, "wifi_band": "5", "bss": [bss(f"{name}-5G", "wireless2"),
                                                             bss(f"{name}-IoT", "wireless3", False)]},
            ]},
            "firewall": {"wan_ping": False, "anti_spoof": True, "drop_invalid_ipv4": True,
                         "remote_admin": {"enabled": False, "port": 8080},
                         "ssh_admin": {"enabled": True, "remote_access": False}},
            "security": {"zfw": {
                "zones": [{"_id_": "z-wan", "name": "WAN Zone"},
                          {"_id_": "z-lan", "name": "Primary LAN Zone"},
                          {"_id_": "z-guest", "name": "Guest LAN Zone"}],
                "filter_policies": [{"_id_": "p-allow", "name": "Default Allow All", "default_action": "allow"},
                                    {"_id_": "p-deny", "name": "Default Deny All", "default_action": "deny"}],
                "forwardings": [
                    {"_id_": "f-1", "src_zone_id": "z-lan", "dst_zone_id": "z-wan",
                     "filter_policy_id": "p-allow", "enabled": True},
                    {"_id_": "f-2", "src_zone_id": "z-guest", "dst_zone_id": "z-wan",
                     "filter_policy_id": "p-allow", "enabled": True},
                    {"_id_": "f-3", "src_zone_id": "z-guest", "dst_zone_id": "z-lan",
                     "filter_policy_id": "p-deny", "enabled": True},
                ]}},
            "system": {"system_id": name,
                       "reboot_schedule": {"frequency": "never", "day_of_week": 0,
                                           "day_of_month": 1, "time": "12:00 AM"}},
        },
        "control": {"system": {"reboot": None}},
    }


class DemoCradlepointApi:
    """In-memory simulator with the same interface as CradlepointApi."""

    def __init__(self, host: str, model: str, name: str) -> None:
        self.host = host
        self.base_url = f"http://{host}"
        self.model = model
        self._tree = _demo_tree(model, name)
        self._t0 = time.monotonic()
        self._last = self._t0

    def _tick(self) -> None:
        now = time.monotonic()
        dt = now - self._last
        if dt <= 0:
            return
        self._last = now
        st = self._tree["status"]
        cfg_eth = {p["port"]: p["enabled"] for p in self._tree["config"]["ethernet"]}
        for p in st["ethernet"]:
            p["enabled"] = cfg_eth.get(p["port"], True)
            if p["enabled"] and p["link"] == "up":
                p["incoming"]["bytes"] += int(dt * (1_000_000 + 250_000 * p["port"]))
                p["outgoing"]["bytes"] += int(dt * (400_000 + 100_000 * p["port"]))
        # Like NCOS: only active LAN VLANs have an interface with counters
        devices = st["lan"]["devices"]
        for vlan in self._tree["config"]["vlan"]:
            key = f"ethernet-{vlan['uid']}"
            if vlan["mode"] != "lan":
                devices.pop(key, None)
                continue
            stats = devices.setdefault(key, _demo_vlan_device(vlan["uid"]))["stats"]
            scale = 1 + vlan["vid"] % 7
            stats["in"] += int(dt * 150_000 * scale)
            stats["out"] += int(dt * 600_000 * scale)
            stats["ipackets"] += int(dt * 200 * scale)
            stats["opackets"] += int(dt * 500 * scale)
        st["system"]["uptime"] = 3600.0 + (now - self._t0)
        st["system"]["cpu"]["user"] = 0.05 + (int(now) % 20) / 100
        for dev in st["wan"]["devices"].values():
            dev["stats"]["in"] += int(dt * 1_200_000)
            dev["stats"]["out"] += int(dt * 300_000)
        # WAN enabled/disabled -> connection state
        rules = {r["_id_"]: r for r in self._tree["config"]["wan"]["rules2"]}
        for dev in st["wan"]["devices"].values():
            rule = rules.get(dev["config"]["_id_"], {})
            state = "disconnected" if rule.get("disabled") else "connected"
            dev["status"]["connection_state"] = dev["status"]["summary"] = state

    def _walk(self, path: str, create: bool = False) -> tuple[Any, str | int]:
        parts = [p for p in path.strip("/").split("/") if p]
        node: Any = self._tree
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node.setdefault(part, {}) if create else node[part]
        last: str | int = parts[-1]
        if isinstance(node, list):
            last = int(last)
        return node, last

    async def get(self, path: str) -> Any:
        self._tick()
        try:
            node, last = self._walk(path)
            return json.loads(json.dumps(node[last]))
        except (KeyError, IndexError, ValueError, TypeError) as err:
            raise CradlepointApiError(f"{path}: not found") from err

    async def put(self, path: str, value: Any) -> Any:
        if path == "control/system/reboot":
            self._t0 = time.monotonic()
            return True
        node, last = self._walk(path, create=True)
        if isinstance(last, str) and last.startswith("wpapsk"):
            value = "$0$demo$encrypted=="
        node[last] = value
        return value

    async def post(self, path: str, value: Any) -> Any:
        node, last = self._walk(path)
        node[last].append(value)
        return len(node[last]) - 1

    async def delete(self, path: str) -> Any:
        node, last = self._walk(path)
        del node[last]
        return True

    async def async_close(self) -> None:
        """Nothing to close."""
