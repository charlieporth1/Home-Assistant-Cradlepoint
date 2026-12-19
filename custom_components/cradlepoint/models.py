"""Pure-python parsers that turn raw NCOS API trees into typed data.

No Home Assistant imports here so the logic can be unit-tested standalone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]

# Simple boolean firewall / admin feature toggles: key -> (path, name, icon)
FIREWALL_TOGGLES: dict[str, tuple[str, str, str]] = {
    "wan_ping": ("config/firewall/wan_ping", "Firewall: Allow WAN Ping", "mdi:access-point-network"),
    "anti_spoof": ("config/firewall/anti_spoof", "Firewall: Anti-Spoof", "mdi:shield-check"),
    "drop_invalid_ipv4": ("config/firewall/drop_invalid_ipv4", "Firewall: Drop Invalid IPv4", "mdi:shield-remove"),
    "remote_admin": ("config/firewall/remote_admin/enabled", "Firewall: Remote Web Admin", "mdi:web"),
    "ssh_remote": ("config/firewall/ssh_admin/remote_access", "Firewall: Remote SSH Admin", "mdi:console-network"),
}



@dataclass
class PortData:
    port: int
    label: str
    enabled: bool
    link_up: bool
    speed: str | None
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_bps: float | None = None
    tx_bps: float | None = None
    errors: int = 0
    vlans_tagged: list[int] = field(default_factory=list)
    vlans_untagged: list[int] = field(default_factory=list)
    is_wan: bool = False


@dataclass
class WanData:
    uid: str
    type: str
    name: str
    state: str
    connected: bool
    primary: bool
    rule_id: str | None
    rule_name: str | None
    enabled: bool
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_bps: float | None = None
    tx_bps: float | None = None
    uptime: float | None = None
    ip_address: str | None = None
    signal: dict[str, Any] = field(default_factory=dict)


@dataclass
class RadioData:
    index: int
    band: str
    enabled: bool
    channel: int | None
    clients: int


@dataclass
class SsidData:
    radio: int
    bss: int
    band: str
    ssid: str
    enabled: bool
    hidden: bool
    authmode: str
    uid: str
    clients: int

    @property
    def key(self) -> str:
        return f"{self.radio}_{self.bss}"

    @property
    def has_psk(self) -> bool:
        return "psk" in (self.authmode or "")


@dataclass
class VlanData:
    uid: str
    vid: int
    mode: str
    ports: list[dict[str, Any]]
    # Counters of the VLAN's router interface; None when NCOS reports none
    # (disabled VLANs, the WAN VLAN). rx = received by the router.
    interface: str | None = None
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    rx_packets: int | None = None
    tx_packets: int | None = None
    rx_bps: float | None = None
    tx_bps: float | None = None
    errors: int | None = None
    drops: int | None = None
    wired_clients: int | None = None

    @property
    def enabled(self) -> bool:
        return self.mode != "disabled"

    @property
    def has_stats(self) -> bool:
        return self.rx_bytes is not None


@dataclass
class LanData:
    id: str
    name: str
    enabled: bool
    ip_address: str | None
    netmask: str | None
    schedule_enabled: bool
    schedule: dict[str, list[int]]


@dataclass
class ForwardingData:
    id: str
    src: str
    dst: str
    policy: str
    action: str
    enabled: bool

    @property
    def name(self) -> str:
        return f"{self.src} → {self.dst}"


@dataclass
class RouterData:
    model: str = "Cradlepoint"
    mac: str | None = None
    name: str | None = None
    firmware: str | None = None
    fw_update_available: bool | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    memory_total: int | None = None
    memory_available: int | None = None
    disk_percent: float | None = None
    disk_total: int | None = None
    disk_free: int | None = None
    temperature: float | None = None
    modem_temperature: float | None = None
    uptime: float | None = None
    load_avg: dict[str, float] = field(default_factory=dict)
    power_total: float | None = None
    power_breakdown: dict[str, float] = field(default_factory=dict)
    wan_state: str | None = None
    primary_wan: str | None = None
    wan_rx_bps: float | None = None
    wan_tx_bps: float | None = None
    wan_rx_bytes: int | None = None
    wan_tx_bytes: int | None = None
    lan_bps: float | None = None
    lan_rx_bps: float | None = None
    lan_tx_bps: float | None = None
    ports_rx_bps: float | None = None
    ports_tx_bps: float | None = None
    wifi_state: str | None = None
    wifi_clients: int | None = None
    dhcp_leases: int | None = None
    fw_connections: int | None = None
    fw_connection_limit: int | None = None
    reboot_schedule: dict[str, Any] = field(default_factory=dict)
    firewall_toggles: dict[str, bool] = field(default_factory=dict)
    ports: dict[int, PortData] = field(default_factory=dict)
    wans: dict[str, WanData] = field(default_factory=dict)
    radios: dict[int, RadioData] = field(default_factory=dict)
    ssids: dict[str, SsidData] = field(default_factory=dict)
    vlans: dict[str, VlanData] = field(default_factory=dict)
    lans: dict[str, LanData] = field(default_factory=dict)
    forwardings: dict[str, ForwardingData] = field(default_factory=dict)


# ---------------------------------------------------------------- helpers
def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rate(key: str, value: int | None, now: float, prev: dict[str, tuple[float, int]]) -> float | None:
    """Return bits/s from a byte counter; updates ``prev`` in place."""
    if value is None:
        return None
    old = prev.get(key)
    prev[key] = (now, value)
    if not old:
        return None
    dt = now - old[0]
    if dt <= 0 or value < old[1]:  # counter reset / reboot
        return None
    return (value - old[1]) * 8 / dt


def mask_to_hours(mask: int) -> list[int]:
    return [h for h in range(24) if mask >> h & 1]


def hours_to_mask(hours: list[int]) -> int:
    m = 0
    for h in hours:
        if 0 <= int(h) < 24:
            m |= 1 << int(h)
    return m


def decode_schedule(day: dict[str, Any]) -> dict[str, list[int]]:
    return {DAYS[i]: mask_to_hours(int(day.get(f"dow_{i + 1}", 0) or 0)) for i in range(7)}


def encode_schedule(days: list[str], start_hour: int, end_hour: int) -> dict[str, int]:
    """Build an NCOS ``day`` dict: hours [start, end) active on the given days.

    end_hour may be <= start_hour to wrap midnight (e.g. 22 -> 6).
    """
    if end_hour > start_hour:
        hours = list(range(start_hour, end_hour))
    else:
        hours = list(range(start_hour, 24)) + list(range(0, end_hour))
    mask = hours_to_mask(hours)
    wanted = {d.lower()[:3] for d in days}
    return {f"dow_{i + 1}": (mask if DAYS[i][:3] in wanted else 0) for i in range(7)}


def format_firmware(fw: dict[str, Any] | None) -> str | None:
    if not isinstance(fw, dict) or "major_version" not in fw:
        return None
    return f"{fw.get('major_version')}.{fw.get('minor_version')}.{fw.get('patch_version')}"


# ------------------------------------------------------------------ parse
def parse_router(raw: dict[str, Any], prev: dict[str, tuple[float, int]], now: float) -> RouterData:
    """Build RouterData from a dict of ``path -> data``."""
    d = RouterData()
    g = raw.get

    pi = g("status/product_info") or {}
    d.model = pi.get("product_name") or "Cradlepoint"
    d.mac = pi.get("mac0")
    d.name = g("config/system/system_id") or d.model

    fw = g("status/fw_info")
    d.firmware = format_firmware(fw)
    if isinstance(fw, dict):
        d.fw_update_available = fw.get("fw_update_available")

    cpu = g("status/system/cpu")
    if isinstance(cpu, dict):
        d.cpu_percent = round(sum(_num(cpu.get(k)) or 0 for k in ("user", "nice", "system")) * 100, 1)

    mem = g("status/system/memory")
    if isinstance(mem, dict) and mem.get("memtotal"):
        total = int(mem["memtotal"])
        avail = int(mem.get("memavailable", mem.get("memfree", 0)) or 0)
        d.memory_total, d.memory_available = total, avail
        d.memory_percent = round((total - avail) / total * 100, 1)

    mount = g("status/mount")
    du = mount.get("disk_usage") if isinstance(mount, dict) else None
    if isinstance(du, dict) and du.get("total_bytes"):
        d.disk_total, d.disk_free = int(du["total_bytes"]), int(du.get("free_bytes", 0))
        d.disk_percent = round((d.disk_total - d.disk_free) / d.disk_total * 100, 1)

    d.temperature = _num(g("status/system/temperature"))
    d.modem_temperature = _num(g("status/system/modem_temperature"))
    d.uptime = _num(g("status/system/uptime"))
    la = g("status/system/load_avg")
    if isinstance(la, dict):
        d.load_avg = {k: v for k, v in la.items() if _num(v) is not None}

    pw = g("status/power_usage")
    if isinstance(pw, dict):
        d.power_total = _num(pw.get("total"))
        d.power_breakdown = {k: v for k, v in pw.items() if k != "total" and _num(v) is not None}

    d.wan_state = g("status/wan/connection_state")
    d.primary_wan = g("status/wan/primary_device")
    ws = g("status/wan/stats")
    if isinstance(ws, dict):
        d.wan_rx_bytes, d.wan_tx_bytes = ws.get("in"), ws.get("out")
        d.wan_rx_bps = _num(ws.get("ibps"))
        d.wan_tx_bps = _num(ws.get("obps"))
    ls = g("status/lan/stats")
    if isinstance(ls, dict):
        d.lan_bps = _num(ls.get("bps"))
        d.lan_rx_bps = _num(ls.get("ibps"))
        d.lan_tx_bps = _num(ls.get("obps"))

    # ---------------------------------------------------------- ports
    for p in g("status/ethernet") or []:
        if not isinstance(p, dict) or "port" not in p:
            continue
        n = int(p["port"])
        inc, out = p.get("incoming") or {}, p.get("outgoing") or {}
        vlan = p.get("vlan") or {}
        rx, tx = inc.get("bytes"), out.get("bytes")
        port = PortData(
            port=n,
            label=(p.get("port_name") or f"Ethernet {n}").strip(),
            enabled=bool(p.get("enabled", True)),
            link_up=p.get("link") == "up",
            speed=None if p.get("link_speed") in (None, "Unknown") else p.get("link_speed"),
            rx_bytes=rx or 0,
            tx_bytes=tx or 0,
            rx_bps=_rate(f"port{n}_rx", rx, now, prev),
            tx_bps=_rate(f"port{n}_tx", tx, now, prev),
            errors=int(inc.get("errors", 0) or 0) + int(out.get("errors", 0) or 0),
            vlans_tagged=list(vlan.get("tagged") or []),
            vlans_untagged=list(vlan.get("untagged") or []),
        )
        d.ports[n] = port
    for c in g("config/ethernet") or []:
        if isinstance(c, dict) and c.get("port") in d.ports:
            d.ports[c["port"]].enabled = bool(c.get("enabled", True))
    rates = [p for p in d.ports.values() if p.rx_bps is not None]
    if rates:
        d.ports_rx_bps = sum(p.rx_bps or 0 for p in rates)
        d.ports_tx_bps = sum(p.tx_bps or 0 for p in rates)

    # ----------------------------------------------------------- WANs
    rules = {r.get("_id_"): r for r in (g("config/wan/rules2") or []) if isinstance(r, dict)}
    for uid, dev in (g("status/wan/devices") or {}).items():
        if not isinstance(dev, dict):
            continue
        info, status, stats = dev.get("info") or {}, dev.get("status") or {}, dev.get("stats") or {}
        cfg = dev.get("config") if isinstance(dev.get("config"), dict) else {}
        rid = cfg.get("_id_")
        rule = rules.get(rid, {})
        diag = dev.get("diagnostics") or {}
        if info.get("type") == "ethernet" and str(info.get("port", "")).isdigit():
            pn = int(info["port"])
            if pn in d.ports:
                d.ports[pn].is_wan = True
        signal: dict[str, Any] = {}
        if diag:
            signal = {
                "signal_percent": _num(status.get("signal_strength") or diag.get("SS")),
                "rsrp": _num(diag.get("RSRP")),
                "rsrq": _num(diag.get("RSRQ")),
                "sinr": _num(diag.get("SINR")),
                "dbm": _num(diag.get("DBM")),
                "rsrp_5g": _num(diag.get("RSRP_5G")),
                "sinr_5g": _num(diag.get("SINR_5G")),
                "carrier": diag.get("CARRID") or diag.get("HOMECARRID"),
                "service": diag.get("SERDIS"),
                "band": diag.get("RFBAND_5G") or diag.get("RFBAND"),
                "health_score": _num(status.get("cellular_health_score")),
                "health": status.get("cellular_health_category"),
            }
        rx, tx = stats.get("in"), stats.get("out")
        state = status.get("connection_state") or status.get("summary") or "unknown"
        d.wans[uid] = WanData(
            uid=uid,
            type=info.get("type", "unknown"),
            name=diag.get("PRD") or info.get("product") or uid,
            state=state,
            connected=state == "connected",
            primary=uid == d.primary_wan,
            rule_id=rid,
            rule_name=rule.get("trigger_name"),
            enabled=not rule.get("disabled", False),
            rx_bytes=rx or 0,
            tx_bytes=tx or 0,
            rx_bps=_rate(f"wan_{uid}_rx", rx, now, prev),
            tx_bps=_rate(f"wan_{uid}_tx", tx, now, prev),
            uptime=_num(status.get("uptime")),
            ip_address=(status.get("ipinfo") or {}).get("ip_address"),
            signal=signal,
        )

    # ----------------------------------------------------------- WiFi
    st_wlan = g("status/wlan") or {}
    d.wifi_state = st_wlan.get("state") if isinstance(st_wlan, dict) else None
    st_radios = st_wlan.get("radio") or [] if isinstance(st_wlan, dict) else []
    total_clients = 0
    for ri, radio in enumerate(g("config/wlan/radio") or []):
        if not isinstance(radio, dict):
            continue
        srad = st_radios[ri] if ri < len(st_radios) and isinstance(st_radios[ri], dict) else {}
        clients = srad.get("clients") or []
        total_clients += len(clients)
        band = srad.get("band") or (f"{radio.get('wifi_band')} GHz" if radio.get("wifi_band") else f"Radio {ri}")
        d.radios[ri] = RadioData(ri, band, bool(radio.get("enabled", True)), srad.get("channel"), len(clients))
        for bi, bss in enumerate(radio.get("bss") or []):
            if not isinstance(bss, dict):
                continue
            s = SsidData(
                radio=ri, bss=bi, band=band, ssid=bss.get("ssid", ""),
                enabled=bool(bss.get("enabled", False)), hidden=bool(bss.get("hidden", False)),
                authmode=bss.get("authmode", ""), uid=bss.get("uid", f"wireless{ri}_{bi}"),
                clients=sum(1 for c in clients if c.get("bss") == bi),
            )
            d.ssids[s.key] = s
    if d.radios:
        d.wifi_clients = total_clients

    leases = g("status/dhcpd/leases")
    if isinstance(leases, list):
        d.dhcp_leases = len(leases)
    fst = g("status/firewall/state_timeouts")
    if isinstance(fst, dict):
        d.fw_connections = fst.get("state_entry_count")
        d.fw_connection_limit = fst.get("state_entry_limit")

    # ---------------------------------------------------------- VLANs
    # status/lan/devices has one "ethernet" device per active VLAN, with the
    # VLAN's uid as the device uid.
    lan_devices = g("status/lan/devices")
    vlan_devices = {}
    for dev in (lan_devices.values() if isinstance(lan_devices, dict) else []):
        info = (dev.get("info") or {}) if isinstance(dev, dict) else {}
        if info.get("type") == "ethernet":
            vlan_devices[info.get("uid")] = dev
    clients = g("status/lan/clients")
    for v in g("config/vlan") or []:
        if not isinstance(v, dict) or "uid" not in v:
            continue
        uid = v["uid"]
        vlan = VlanData(uid, int(v.get("vid", 0)), v.get("mode", "lan"), list(v.get("ports") or []))
        d.vlans[uid] = vlan
        dev = vlan_devices.get(uid)
        if not dev or not vlan.enabled:
            continue
        stats = dev.get("stats") or {}
        vlan.interface = dev["info"].get("iface")
        vlan.rx_bytes, vlan.tx_bytes = stats.get("in"), stats.get("out")
        vlan.rx_packets, vlan.tx_packets = stats.get("ipackets"), stats.get("opackets")
        vlan.rx_bps = _rate(f"vlan_{uid}_rx", vlan.rx_bytes, now, prev)
        vlan.tx_bps = _rate(f"vlan_{uid}_tx", vlan.tx_bytes, now, prev)
        vlan.errors = int(stats.get("ierrors") or 0) + int(stats.get("oerrors") or 0)
        vlan.drops = int(stats.get("idrops") or 0) + int(stats.get("odrops") or 0)
        if isinstance(clients, list):
            # Only wired clients carry a VLAN id.
            vlan.wired_clients = sum(1 for c in clients if isinstance(c, dict) and c.get("vlan") == vlan.vid)

    # ----------------------------------------------------------- LANs
    for i, lan in enumerate(g("config/lan") or []):
        if not isinstance(lan, dict):
            continue
        sched = lan.get("schedule") or {}
        lid = lan.get("_id_") or str(i)
        d.lans[lid] = LanData(
            id=lid, name=lan.get("name") or f"LAN {i}", enabled=bool(lan.get("enabled", True)),
            ip_address=lan.get("ip_address"), netmask=lan.get("netmask"),
            schedule_enabled=bool(sched.get("enabled", False)),
            schedule=decode_schedule(sched.get("day") or {}),
        )

    # ------------------------------------------------------- Firewall
    for key, (path, _n, _i) in FIREWALL_TOGGLES.items():
        if path in raw and isinstance(raw[path], bool):
            d.firewall_toggles[key] = raw[path]
        else:
            parent, _, leaf = path.rpartition("/")
            val = raw.get(parent)
            if isinstance(val, dict) and isinstance(val.get(leaf), bool):
                d.firewall_toggles[key] = val[leaf]

    zfw = g("config/security/zfw") or {}
    if isinstance(zfw, dict):
        zones = {z.get("_id_"): z.get("name", "?") for z in zfw.get("zones") or []}
        pols = {p.get("_id_"): p for p in zfw.get("filter_policies") or []}
        for f in zfw.get("forwardings") or []:
            if not isinstance(f, dict) or not f.get("_id_"):
                continue
            pol = pols.get(f.get("filter_policy_id"), {})
            d.forwardings[f["_id_"]] = ForwardingData(
                id=f["_id_"], src=zones.get(f.get("src_zone_id"), "?"),
                dst=zones.get(f.get("dst_zone_id"), "?"), policy=pol.get("name", "?"),
                action=pol.get("default_action", "?"), enabled=bool(f.get("enabled", True)),
            )

    rs = g("config/system/reboot_schedule")
    if isinstance(rs, dict):
        d.reboot_schedule = rs
    return d
