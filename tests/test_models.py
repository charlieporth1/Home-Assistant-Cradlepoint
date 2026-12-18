"""Unit tests for the HA-free parsers and the demo API simulator.

Run:  python -m pytest tests/  (no Home Assistant install needed)
"""

import asyncio
import importlib.util
import sys
import types
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "custom_components" / "cradlepoint"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"cp.{name}", PKG / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"cp.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


sys.modules.setdefault("cp", types.ModuleType("cp")).__path__ = [str(PKG)]
models = _load("models")
api = _load("api")


async def _apoll(demo, paths):
    out = {}
    for p in paths:
        try:
            out[p] = await demo.get(p)
        except api.CradlepointApiError:
            out[p] = None
    return out


def _poll(demo, paths):
    return asyncio.run(_apoll(demo, paths))


PATHS = [
    "status/product_info", "status/fw_info", "status/system/cpu", "status/system/memory",
    "status/system/uptime", "status/system/temperature", "status/mount", "status/power_usage",
    "status/ethernet", "status/wan/devices", "status/wan/stats", "status/wan/connection_state",
    "status/wan/primary_device", "status/lan/stats", "status/wlan", "status/dhcpd/leases",
    "status/firewall/state_timeouts", "config/ethernet", "config/vlan", "config/wan/rules2",
    "config/lan", "config/wlan/radio", "config/firewall/wan_ping", "config/firewall/anti_spoof",
    "config/firewall/drop_invalid_ipv4", "config/firewall/remote_admin", "config/firewall/ssh_admin",
    "config/security/zfw", "config/system/reboot_schedule", "config/system/system_id",
]


def test_schedule_roundtrip():
    assert models.mask_to_hours(130816) == list(range(8, 17))
    day = models.encode_schedule(["monday", "fri"], 8, 17)
    assert day["dow_2"] == 130816 and day["dow_6"] == 130816 and day["dow_1"] == 0
    wrap = models.encode_schedule(["sunday"], 22, 2)
    assert models.mask_to_hours(wrap["dow_1"]) == [0, 1, 22, 23]
    assert models.decode_schedule(day)["monday"] == list(range(8, 17))


def test_parse_demo_router():
    demo = api.DemoCradlepointApi("10.0.0.1", "E400-C4D", "Lab")
    prev = {}
    d = models.parse_router(_poll(demo, PATHS), prev, 0.0)
    assert d.model == "E400-C4D" and d.name == "Lab"
    assert d.firmware == "7.26.41"
    assert len(d.ports) == 6 and d.ports[0].is_wan
    assert d.cpu_percent is not None and 0 <= d.memory_percent <= 100
    assert d.disk_percent and d.power_total == 8.2
    assert set(d.wans) == {"ethernet-wan", "mdm-demo1234"}
    assert d.wans["mdm-demo1234"].signal["rsrp"] == -88
    assert len(d.ssids) == 4 and d.wifi_clients == 14
    assert d.vlans["iot"].enabled is False and d.vlans["guest"].enabled
    assert d.firewall_toggles == {"wan_ping": False, "anti_spoof": True, "drop_invalid_ipv4": True,
                                  "remote_admin": False, "ssh_remote": False}
    assert d.forwardings["f-3"].name == "Guest LAN Zone → Primary LAN Zone"
    assert d.lans["lan-1"].schedule_enabled and d.lans["lan-1"].schedule["monday"] == list(range(8, 17))
    # second poll yields rates
    d2 = models.parse_router(_poll(demo, PATHS), prev, 5.0)
    assert d2.ports[1].rx_bps is not None and d2.ports[1].rx_bps > 0


def test_demo_writes():
    demo = api.DemoCradlepointApi("10.0.0.1", "E320-5GB", "Home")

    async def run():
        await demo.put("config/ethernet/2/enabled", False)
        await demo.put("config/wlan/radio/0/bss/1/ssid", "NewName")
        await demo.put("config/vlan/3/mode", "lan")
        await demo.post("config/vlan", {"uid": "cams", "vid": 40, "mode": "lan", "ports": []})
        await demo.put("config/wan/rules2/1/disabled", True)
        return await _apoll(demo, PATHS)

    raw = asyncio.run(run())
    d = models.parse_router(raw, {}, 0.0)
    assert d.ports[2].enabled is False
    assert d.ssids["0_1"].ssid == "NewName"
    assert d.vlans["iot"].enabled and d.vlans["cams"].vid == 40
    assert d.wans["mdm-demo1234"].enabled is False and not d.wans["mdm-demo1234"].connected


def test_missing_endpoints_tolerated():
    d = models.parse_router({"status/product_info": {"product_name": "IBR200"}}, {}, 0.0)
    assert d.model == "IBR200" and d.ports == {} and d.cpu_percent is None
