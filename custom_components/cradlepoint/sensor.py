"""Sensors for Cradlepoint routers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import CradlepointCoordinator
from .entity import CradlepointEntity
from .models import RouterData, VlanData


def _mbps(v: float | None) -> float | None:
    return None if v is None else round(v / 1_000_000, 3)


@dataclass(frozen=True, kw_only=True)
class CPSensorDescription(SensorEntityDescription):
    value_fn: Callable[[RouterData], Any]
    attrs_fn: Callable[[RouterData], dict[str, Any]] | None = None
    role: str = ""
    optional: bool = False  # skip creating when the model doesn't report it


MBPS = dict(
    native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
    device_class=SensorDeviceClass.DATA_RATE,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=2,
)

ROUTER_SENSORS: tuple[CPSensorDescription, ...] = (
    CPSensorDescription(key="cpu", name="CPU Usage", icon="mdi:cpu-64-bit", role="cpu",
                        native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.cpu_percent,
                        attrs_fn=lambda d: {"load_avg": d.load_avg}),
    CPSensorDescription(key="memory", name="Memory Usage", icon="mdi:memory", role="memory",
                        native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.memory_percent,
                        attrs_fn=lambda d: {"total_bytes": d.memory_total, "available_bytes": d.memory_available}),
    CPSensorDescription(key="disk", optional=True, name="Disk Usage", icon="mdi:harddisk", role="disk",
                        native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.disk_percent,
                        attrs_fn=lambda d: {"total_bytes": d.disk_total, "free_bytes": d.disk_free}),
    CPSensorDescription(key="temperature", optional=True, name="Temperature", role="temperature",
                        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                        device_class=SensorDeviceClass.TEMPERATURE, state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.temperature),
    CPSensorDescription(key="modem_temperature", optional=True, name="Modem Temperature", role="modem_temperature",
                        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                        device_class=SensorDeviceClass.TEMPERATURE, state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.modem_temperature),
    CPSensorDescription(key="power", optional=True, name="Power Usage", role="power",
                        native_unit_of_measurement=UnitOfPower.WATT, device_class=SensorDeviceClass.POWER,
                        state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.power_total,
                        attrs_fn=lambda d: {"breakdown_w": d.power_breakdown}),
    CPSensorDescription(key="load_1m", name="Load Average (1m)", icon="mdi:gauge", role="load",
                        state_class=SensorStateClass.MEASUREMENT, entity_registry_enabled_default=False,
                        value_fn=lambda d: d.load_avg.get("1min")),
    CPSensorDescription(key="total_bandwidth", name="Total LAN Bandwidth", icon="mdi:swap-vertical",
                        role="lan_bw", value_fn=lambda d: _mbps(d.lan_bps),
                        attrs_fn=lambda d: {"rx_mbps": _mbps(d.lan_rx_bps), "tx_mbps": _mbps(d.lan_tx_bps),
                                            "ports_rx_mbps": _mbps(d.ports_rx_bps),
                                            "ports_tx_mbps": _mbps(d.ports_tx_bps)}, **MBPS),
    CPSensorDescription(key="ports_bandwidth", name="Total Port Bandwidth", icon="mdi:ethernet",
                        role="ports_bw",
                        value_fn=lambda d: None if d.ports_rx_bps is None
                        else _mbps((d.ports_rx_bps or 0) + (d.ports_tx_bps or 0)), **MBPS),
    CPSensorDescription(key="wan_download", name="WAN Download", icon="mdi:download", role="wan_rx",
                        value_fn=lambda d: _mbps(d.wan_rx_bps), **MBPS),
    CPSensorDescription(key="wan_upload", name="WAN Upload", icon="mdi:upload", role="wan_tx",
                        value_fn=lambda d: _mbps(d.wan_tx_bps), **MBPS),
    CPSensorDescription(key="wan_data_received", name="WAN Data Received", icon="mdi:download-network",
                        role="wan_rx_total", native_unit_of_measurement=UnitOfInformation.BYTES,
                        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
                        device_class=SensorDeviceClass.DATA_SIZE, state_class=SensorStateClass.TOTAL_INCREASING,
                        value_fn=lambda d: d.wan_rx_bytes),
    CPSensorDescription(key="wan_data_sent", name="WAN Data Sent", icon="mdi:upload-network",
                        role="wan_tx_total", native_unit_of_measurement=UnitOfInformation.BYTES,
                        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
                        device_class=SensorDeviceClass.DATA_SIZE, state_class=SensorStateClass.TOTAL_INCREASING,
                        value_fn=lambda d: d.wan_tx_bytes),
    CPSensorDescription(key="wan_state", name="WAN Status", icon="mdi:wan", role="wan_state",
                        value_fn=lambda d: d.wan_state,
                        attrs_fn=lambda d: {"primary_device": d.primary_wan}),
    CPSensorDescription(key="wifi_clients", optional=True, name="WiFi Clients", icon="mdi:wifi", role="wifi_clients",
                        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda d: d.wifi_clients,
                        attrs_fn=lambda d: {r.band: r.clients for r in d.radios.values()}),
    CPSensorDescription(key="dhcp_leases", optional=True, name="DHCP Leases", icon="mdi:lan-connect", role="dhcp",
                        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda d: d.dhcp_leases),
    CPSensorDescription(key="fw_connections", optional=True, name="Firewall Connections", icon="mdi:connection",
                        role="fw_conn", state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda d: d.fw_connections,
                        attrs_fn=lambda d: {"limit": d.fw_connection_limit}),
    CPSensorDescription(key="firmware", name="Firmware", icon="mdi:chip", role="firmware",
                        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda d: d.firmware,
                        attrs_fn=lambda d: {"update_available": d.fw_update_available, "model": d.model}),
    CPSensorDescription(key="reboot_schedule", name="Reboot Schedule", icon="mdi:calendar-sync",
                        role="reboot_schedule", entity_category=EntityCategory.DIAGNOSTIC,
                        value_fn=lambda d: d.reboot_schedule.get("frequency"),
                        attrs_fn=lambda d: dict(d.reboot_schedule)),
    CPSensorDescription(key="settings", name="Router Settings", icon="mdi:router-network",
                        role="settings", entity_category=EntityCategory.DIAGNOSTIC,
                        value_fn=lambda d: d.model,
                        attrs_fn=lambda d: {
                            "system_id": d.name, "model": d.model, "mac": d.mac, "firmware": d.firmware,
                            "wifi_state": d.wifi_state,
                            "networks": [{"name": l.name, "ip": l.ip_address, "netmask": l.netmask,
                                          "enabled": l.enabled, "schedule_enabled": l.schedule_enabled,
                                          "schedule": l.schedule} for l in d.lans.values()],
                            "vlans": [{"name": v.uid, "vid": v.vid, "mode": v.mode, "ports": v.ports}
                                      for v in d.vlans.values()],
                            "ssids": [{"ssid": s.ssid, "band": s.band, "enabled": s.enabled,
                                       "hidden": s.hidden, "security": s.authmode} for s in d.ssids.values()],
                            "wans": [{"device": w.uid, "name": w.name, "profile": w.rule_name,
                                      "enabled": w.enabled, "state": w.state} for w in d.wans.values()],
                            "firewall": d.firewall_toggles,
                            "zone_forwardings": [{"name": f.name, "policy": f.policy, "enabled": f.enabled}
                                                 for f in d.forwardings.values()],
                            "reboot_schedule": d.reboot_schedule,
                        }),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord: CradlepointCoordinator = entry.runtime_data
    d = coord.data
    ents: list[SensorEntity] = [
        RouterSensor(coord, desc) for desc in ROUTER_SENSORS
        if not (desc.optional and desc.value_fn(d) is None)
    ]
    ents.append(UptimeSensor(coord))
    for n in d.ports:
        ents += [PortRateSensor(coord, n, "rx"), PortRateSensor(coord, n, "tx")]
    for uid, wan in d.wans.items():
        ents += [WanRateSensor(coord, uid, "rx"), WanRateSensor(coord, uid, "tx")]
        if wan.signal:
            for key, name, unit, dc in (
                ("signal_percent", "Signal", PERCENTAGE, None),
                ("rsrp", "RSRP", SIGNAL_STRENGTH_DECIBELS_MILLIWATT, SensorDeviceClass.SIGNAL_STRENGTH),
                ("rsrq", "RSRQ", "dB", None),
                ("sinr", "SINR", "dB", None),
                ("health_score", "Cellular Health", None, None),
                ("carrier", "Carrier", None, None),
                ("service", "Service Type", None, None),
                ("band", "Band", None, None),
            ):
                ents.append(WanSignalSensor(coord, uid, key, name, unit, dc))
    async_add_entities(ents)

    # A VLAN only has counters while it is active, so add its sensors when it
    # first reports some (VLAN created or enabled after setup).
    known: set[int] = set()

    @callback
    def _add_vlan_sensors() -> None:
        new: list[SensorEntity] = []
        for uid, vlan in coord.data.vlans.items():
            if vlan.has_stats and vlan.vid not in known:
                known.add(vlan.vid)
                new += [cls(coord, uid, direction) for cls in (VlanRateSensor, VlanDataSensor)
                        for direction in ("rx", "tx")]
                if vlan.wired_clients is not None:
                    new.append(VlanClientsSensor(coord, uid))
        if new:
            async_add_entities(new)

    _add_vlan_sensors()
    entry.async_on_unload(coord.async_add_listener(_add_vlan_sensors))


class RouterSensor(CradlepointEntity, SensorEntity):
    entity_description: CPSensorDescription

    def __init__(self, coord: CradlepointCoordinator, desc: CPSensorDescription) -> None:
        super().__init__(coord, desc.key, desc.name)
        self.entity_description = desc
        self.cp_role = desc.role

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    def cp_attrs(self) -> dict[str, Any]:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator.data) if fn else {}


class UptimeSensor(CradlepointEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:timer-outline"
    cp_role = "uptime"

    def __init__(self, coord: CradlepointCoordinator) -> None:
        super().__init__(coord, "boot_time", "Last Boot")
        self._boot: datetime | None = None

    @property
    def native_value(self) -> datetime | None:
        up = self.coordinator.data.uptime
        if up is None:
            return None
        boot = (dt_util.utcnow() - timedelta(seconds=up)).replace(microsecond=0)
        # Avoid jitter: only move the timestamp if it drifted > 60 s (reboot).
        if self._boot is None or abs((boot - self._boot).total_seconds()) > 60:
            self._boot = boot
        return self._boot

    def cp_attrs(self) -> dict[str, Any]:
        return {"uptime_seconds": self.coordinator.data.uptime}


class PortRateSensor(CradlepointEntity, SensorEntity):
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, coord: CradlepointCoordinator, port: int, direction: str) -> None:
        label = "RX" if direction == "rx" else "TX"
        super().__init__(coord, f"port{port}_{direction}", f"Port {port} {label}")
        self._port, self._dir = port, direction
        self.cp_role = f"port_{direction}"
        self.cp_key = port
        self._attr_icon = "mdi:download" if direction == "rx" else "mdi:upload"

    @property
    def native_value(self) -> float | None:
        p = self.coordinator.data.ports.get(self._port)
        return _mbps(getattr(p, f"{self._dir}_bps")) if p else None

    def cp_attrs(self) -> dict[str, Any]:
        p = self.coordinator.data.ports.get(self._port)
        if not p:
            return {}
        return {"label": p.label, "total_bytes": getattr(p, f"{self._dir}_bytes")}


class _VlanSensor(CradlepointEntity, SensorEntity):
    """Keyed by VLAN ID, so renaming a VLAN on the router keeps its history."""

    def __init__(self, coord: CradlepointCoordinator, uid: str, key: str, label: str) -> None:
        vid = coord.data.vlans[uid].vid
        super().__init__(coord, f"vlan_{vid}_{key}", f"VLAN {vid} ({uid}) {label}")
        self.cp_role = f"vlan_{key}"
        self.cp_key = vid

    @property
    def _vlan(self) -> VlanData | None:
        return next((v for v in self.coordinator.data.vlans.values()
                     if v.vid == self.cp_key and v.has_stats), None)

    @property
    def available(self) -> bool:
        return super().available and self._vlan is not None


class VlanRateSensor(_VlanSensor):
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, coord: CradlepointCoordinator, uid: str, direction: str) -> None:
        super().__init__(coord, uid, direction, direction.upper())
        self._dir = direction
        self._attr_icon = "mdi:download" if direction == "rx" else "mdi:upload"

    @property
    def native_value(self) -> float | None:
        v = self._vlan
        return _mbps(getattr(v, f"{self._dir}_bps")) if v else None

    def cp_attrs(self) -> dict[str, Any]:
        v = self._vlan
        if not v:
            return {}
        return {"name": v.uid, "vid": v.vid, "interface": v.interface,
                "packets": getattr(v, f"{self._dir}_packets"), "errors": v.errors, "drops": v.drops}


class VlanDataSensor(_VlanSensor):
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.GIGABYTES
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 2

    def __init__(self, coord: CradlepointCoordinator, uid: str, direction: str) -> None:
        super().__init__(coord, uid, f"{direction}_data", f"{direction.upper()} Data")
        self._dir = direction

    @property
    def native_value(self) -> int | None:
        v = self._vlan
        return getattr(v, f"{self._dir}_bytes") if v else None


class VlanClientsSensor(_VlanSensor):
    _attr_icon = "mdi:lan-connect"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coord: CradlepointCoordinator, uid: str) -> None:
        super().__init__(coord, uid, "clients", "Wired Clients")

    @property
    def native_value(self) -> int | None:
        v = self._vlan
        return v.wired_clients if v else None


class WanRateSensor(CradlepointEntity, SensorEntity):
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, coord: CradlepointCoordinator, uid: str, direction: str) -> None:
        wan = coord.data.wans[uid]
        label = "Download" if direction == "rx" else "Upload"
        super().__init__(coord, f"wan_{uid}_{direction}", f"WAN {wan.name} {label}")
        self._uid, self._dir = uid, direction
        self.cp_role = f"wandev_{direction}"
        self.cp_key = uid

    @property
    def native_value(self) -> float | None:
        w = self.coordinator.data.wans.get(self._uid)
        return _mbps(getattr(w, f"{self._dir}_bps")) if w else None


class WanSignalSensor(CradlepointEntity, SensorEntity):
    def __init__(self, coord, uid, key, name, unit, device_class) -> None:
        wan = coord.data.wans[uid]
        super().__init__(coord, f"wan_{uid}_{key}", f"{wan.name} {name}")
        self._uid, self._key = uid, key
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_icon = "mdi:signal-cellular-3"
        if unit is not None or key == "health_score":
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self.cp_role = f"signal_{key}"
        self.cp_key = uid

    @property
    def native_value(self) -> Any:
        w = self.coordinator.data.wans.get(self._uid)
        return w.signal.get(self._key) if w else None

    def cp_attrs(self) -> dict[str, Any]:
        w = self.coordinator.data.wans.get(self._uid)
        return {"health": w.signal.get("health")} if w and self._key == "health_score" else {}
