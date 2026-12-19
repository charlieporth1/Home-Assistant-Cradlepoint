"""Constants for the Cradlepoint (NetCloud OS) integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "cradlepoint"
MANUFACTURER = "Cradlepoint (Ericsson)"

CONF_USE_HTTPS = "use_https"
CONF_VERIFY_SSL = "verify_ssl"
CONF_DEMO_MODE = "demo_mode"
CONF_DEMO_MODEL = "demo_model"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_TIMEOUT = "timeout"

DEFAULT_USERNAME = "admin"
DEFAULT_SCAN_INTERVAL = 30
DEFAULT_TIMEOUT = 15
DEFAULT_DEMO_MODEL = "E320-5GB"
DEMO_MODELS = ["E320-5GB", "E400-C4D", "E300-C18B", "IBR900-600M", "R1900-5GB"]

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

CARD_VERSION = "1.1.0"
FRONTEND_URL = "/cradlepoint/cradlepoint-card.js"

# Endpoints polled every refresh. Values: (path, required)
POLL_PATHS: list[tuple[str, bool]] = [
    ("status/product_info", True),
    ("status/fw_info", False),
    ("status/system/cpu", False),
    ("status/system/memory", False),
    ("status/system/uptime", False),
    ("status/system/temperature", False),
    ("status/system/modem_temperature", False),
    ("status/system/load_avg", False),
    ("status/mount", False),
    ("status/power_usage", False),
    ("status/ethernet", False),
    ("status/wan/devices", False),
    ("status/wan/stats", False),
    ("status/wan/connection_state", False),
    ("status/wan/primary_device", False),
    ("status/lan/stats", False),
    ("status/lan/devices", False),
    ("status/lan/clients", False),
    ("status/wlan", False),
    ("status/dhcpd/leases", False),
    ("status/firewall/state_timeouts", False),
    ("config/ethernet", False),
    ("config/vlan", False),
    ("config/wan/rules2", False),
    ("config/lan", False),
    ("config/wlan/radio", False),
    ("config/firewall/wan_ping", False),
    ("config/firewall/anti_spoof", False),
    ("config/firewall/drop_invalid_ipv4", False),
    ("config/firewall/remote_admin", False),
    ("config/firewall/ssh_admin", False),
    ("config/security/zfw", False),
    ("config/system/reboot_schedule", False),
    ("config/system/system_id", False),
]

from .models import FIREWALL_TOGGLES  # noqa: F401  (re-export)

from .models import DAYS  # noqa: F401

SERVICE_REBOOT = "reboot"
SERVICE_SET_PORT = "set_port"
SERVICE_SET_WIFI = "set_wifi"
SERVICE_SET_WAN = "set_wan"
SERVICE_SET_VLAN = "set_vlan"
SERVICE_DELETE_VLAN = "delete_vlan"
SERVICE_SET_NETWORK_SCHEDULE = "set_network_schedule"
SERVICE_SET_REBOOT_SCHEDULE = "set_reboot_schedule"
SERVICE_SET_FIREWALL_FORWARDING = "set_firewall_forwarding"
SERVICE_API_GET = "api_get"
SERVICE_API_SET = "api_set"
