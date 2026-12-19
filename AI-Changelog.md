# AI Changelog: ha-cradlepoint

All notable changes and architectural decisions made by the AI assistant for the **Cradlepoint Router (`cradlepoint`)** Home Assistant custom integration.

---

## [1.1.0] (2026-12-19)

### Added
- **Icon:** original artwork (not Cradlepoint's logo) in `brand/icon.png` (256 px) and `brand/icon@2x.png` (512 px), served by HA's local brands support.
- **Per-VLAN stats:** for each active LAN VLAN, RX/TX rate, RX/TX total data and wired client count.
  - Source: `status/lan/devices` (the `ethernet` device whose `uid` is the VLAN's) and `status/lan/clients` (`vlan` field). `status/vlan` is empty on NCOS 7.26.41.
  - Rate sensors also carry packets, errors, drops and the interface name as attributes.
  - Sensors are added when a VLAN first reports counters, and become unavailable while it is disabled. They are keyed by VLAN ID.
  - The card's VLAN rows show the stats. The demo router simulates them.
- **Reconfigure:** now also edits the name, polling interval and timeout, and works for demo routers (name, model, polling).

### Fixed
- Reconfigure and reauth reloaded the entry twice, and HA 2026.12 reports the cause (an update listener combined with `async_update_reload_and_abort`) as misuse. The listener is gone; options now use `OptionsFlowWithReload`.
- The reconfigure form sent the stored password to the browser as a default. The field is now blank and masked, and blank means keep.
- Reconfigure and reauth could silently point an entry at a different router. The MAC is now checked (`wrong_router`).
- With "Verify SSL" on, a certificate failure fell back to plain HTTP. It now reports a connection error.

### Changed
- Minimum Home Assistant version is now 2025.8.0 (for `OptionsFlowWithReload`).

### Testing & Deployment
- `pytest` 6/6; card render test passes with synthetic states and 242 real entity states.
- Throwaway HA 2026.12.0 container with the real E320-5GB (read-only) and a demo router:
  - Reconfigure: rename with a blank password, wrong password, unreachable host, self-signed certificate with verify on, out-of-range interval, different router, demo router. Options flow.
  - VLAN sensors had live values for VLANs 3, 301 and 999. Enabling and disabling a VLAN was tested on the demo router only.
  - Icon URLs returned 200. No errors from this integration in the log.
- Production (`max-ubuntu-server`): 1.0.0 was backed up to `<config>/backups_cradlepoint/1.0.0`, then 1.1.0 was deployed and HA restarted. The existing `E320-634` entry loaded and gained 15 VLAN sensors with live values; no Cradlepoint messages in the log.
- Not verified: the icon, card and Reconfigure dialog in a signed-in browser.

---

## [1.0.0] (2026-12-18)

### Added
- **Integration (`custom_components/cradlepoint`)**
  - `api.py`: `CradlepointApi`, an async client for the local NCOS REST API.
    - Uses Basic auth, switching to Digest if the router asks for it.
    - Sends the `data=<json>` form body and limits itself to 4 concurrent requests.
    - Has typed errors: connection, auth, API, and not-found.
    - Parses JSON with `strict=False`, because NCOS config can contain control characters.
  - `api.py`: `DemoCradlepointApi`, an in-memory router simulator for E320-5GB, E400-C4D, E300-C18B, IBR900-600M and R1900-5GB. Its counters grow over time, and its writes, WAN disable and reboot behave like the real router's.
  - `models.py` (does not import HA):
    - Dataclasses for ports, WANs, radios, SSIDs, VLANs, LANs, zone forwardings and the router.
    - `parse_router()`, plus byte-counter → bit/s rate tracking.
    - 24-bit per-day schedule bitmask encode/decode, wrapping past midnight.
  - `coordinator.py`:
    - One `DataUpdateCoordinator` per router.
    - Optional endpoints that return "not found" are skipped.
    - An auth failure starts a reauth.
    - Write helpers look up list indexes from fresh GETs, so concurrent edits in the router UI can't hit the wrong item.
  - Platforms:
    - `sensor`: about 20 router sensors, plus per-port RX/TX, per-WAN rates and cellular signal.
    - `switch`: ports, WiFi, radios, SSIDs, WAN profiles, VLANs, LANs, LAN schedules, firewall protections and zone forwardings.
    - `binary_sensor`: port link, internet, per-WAN and firmware update.
    - `button`: reboot and refresh.
    - `text`: SSID name, and SSID password (write-only).
  - `config_flow.py`:
    - Supports multiple routers, using the MAC as the unique ID.
    - Falls back from HTTPS to HTTP automatically.
    - Has reconfigure (edit host and credentials), reauth, an options flow (scan interval and timeout) and demo mode.
  - `__init__.py`, `services.yaml` and translations: 11 actions.
    - `reboot`, `set_port`, `set_wifi`, `set_wan`, `set_vlan`, `delete_vlan`
    - `set_network_schedule`, `set_reboot_schedule`, `set_firewall_forwarding`
    - `api_get` (returns a response) and `api_set`
- **Lovelace card (`frontend/cradlepoint-card.js`)**
  - Finds entities through the `cp_role`/`cp_key` attributes and shows one tab per router.
  - Sections: stats bars and tiles, port grid, WAN with signal, WiFi with inline SSID/password editing, VLANs, networks and schedules, and firewall.
  - Asks for confirmation before risky toggles and before a reboot.
  - Is served by the integration and loaded automatically, with no Lovelace resource needed.
- **Dashboard (`dashboards/cradlepoint_dashboard.yaml`)**: 5 views (Overview, WiFi, Networks, Firewall, Everything).
- **Tests**:
  - `tests/test_models.py` (4 tests): schedule round trip, full demo parse, demo writes, and missing endpoints.
  - `tests/test_card.mjs`: card render smoke test, with synthetic states or a real HA state dump.
- **Packaging/docs**: `README.md`, `AI-Changelog.md`, `hacs.json`, `LICENSE` (MIT).

### Fixed during testing
- After a write, the next refresh was debounced (10 s cooldown), so a second change could take up to 10 s to show in HA. Writes now call `async_refresh()` straight away.
- An invalid SSID or password length returned HTTP 500. It now raises `ServiceValidationError`, which returns 400.

### Testing & Deployment
- **Local checks:**
  - `pytest`: 4/4 pass.
  - `node --check` and the card render test both pass, using synthetic states and 225 real entity states.
- **Read-only checks against the real E320-5GB (NCOS 7.26.41) at 192.168.8.1:**
  - Run inside the production HA container image (2026.12.0, Python 3.14), with every platform module imported.
  - All endpoints parsed: 5 ports (WAN port detected), Ethernet + 5G WAN (T-Mobile, RSRP −90 dBm, health 82), 2 radios / 8 SSIDs, 8 VLANs, 6 LANs, 5 firewall toggles, 20 zone forwardings, 138 DHCP leases, about 75 WiFi clients, 8.2 W power and 63 °C.
- **End-to-end test in a throwaway HA container** (same image as production, host port 18123, deleted afterwards):
  - Onboarding, then config flows for the real E320 and a demo E400. Both reached `loaded`, and adding the E320 a second time was rejected as `already_configured`.
  - 225 entities were created. After the second poll, none were `unknown` apart from the never-pressed buttons.
  - Demo write paths tested through HA actions: port off, SSID rename, short password (400) and valid password, `set_vlan`, `set_network_schedule`, `api_get`, `delete_vlan`, `reboot`.
  - `/cradlepoint/cradlepoint-card.js` was served with HTTP 200, and the logs had 0 tracebacks.
- **Production (`max-ubuntu-server`):**
  - Copied the integration to `/mnt/HDD/var/lib/docker/volumes/ha-config/_data/custom_components/cradlepoint` and the dashboard to `.../dashboards/cradlepoint_dashboard.yaml`.
  - `check_config` passed (one existing, unrelated deprecation warning).
  - Restarted the `home-assistant` container; the frontend returns 200 and the logs have no Cradlepoint errors.
  - **No config entry has been added in production yet.** The router has to be added in the UI, and the card URL starts serving once it is.
  - The dashboard is not registered in `configuration.yaml`, matching how the sibling dashboards were left.

### Not verified
- **Writes on the real router:** one real write was tested. Ethernet port 4 (unused, no cable) was turned on, read back as on, then turned off and read back as off, with the owner's approval. It used the same `PUT config/ethernet/<index>/enabled` form-body write the integration sends, but via curl rather than through HA. No reboot, WAN, firewall, VLAN or WiFi change was made on live hardware.
- **Models other than the E320-5GB:** tested only through the simulator.
- **The live card in a signed-in browser:** not viewed.

### Decisions
- **Local REST API over SSH/SNMP/NetCloud:** it has full read/write coverage, gives structured JSON and needs no cloud or subscription.
- **Firewall control:** implemented as individual protections plus per-zone-forwarding switches. NCOS has no master firewall switch, and inventing one risks lockout.
- **"Switch power usage":** mapped to `status/power_usage` (total plus breakdown).
- **"Network schedules":** mapped to per-LAN schedules plus the router reboot schedule.
- **Security:** `config/wan/rules2` contains the web-admin password in plaintext. Only `trigger_name` and `disabled` are read from it; it is never put in attributes or logs. PSK writes are masked in debug logs.
- **VLAN toggle:** off sets `mode: disabled`. On restores the previous mode (default `lan`). The WAN VLAN is excluded from toggles and deletion.
