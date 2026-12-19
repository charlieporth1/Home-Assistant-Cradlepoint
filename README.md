<img src="custom_components/cradlepoint/brand/icon.png" width="96" alt="Cradlepoint integration icon">

# Cradlepoint Router (NetCloud OS): Home Assistant Custom Integration

Local control and monitoring of Cradlepoint / Ericsson routers (E320, E400, E300, IBR, R-series, AER and other NCOS devices) from Home Assistant. It needs no cloud account and no NetCloud Manager API keys. It talks to the router's own local REST API.

## Features

| Area | What you get |
|---|---|
| **Ports** | Enable/disable each Ethernet port, link state, link speed, per-port RX/TX Mbps, total port bandwidth |
| **Bandwidth** | Total LAN bandwidth, WAN download/upload (Mbps), WAN data received/sent (energy-style totals), per-WAN-device rates |
| **System** | CPU, RAM, disk (flash), temperature, modem temperature, power usage (W, with per-component breakdown), load average, uptime / last boot, firmware with update flag, a "Router Settings" summary sensor |
| **Reboot** | Reboot button and `cradlepoint.reboot` action; automatic reboot schedule (`set_reboot_schedule`) |
| **WAN** | "Internet" connectivity sensor, per-WAN connected sensors, enable/disable each WAN profile (Ethernet WAN, each modem/SIM), cellular signal %, RSRP, RSRQ, SINR, health score, carrier, service type, band |
| **WiFi** | Master WiFi switch, per-radio switches, per-SSID enable switches, **edit SSID names and passwords** (text entities), hide SSIDs, client counts |
| **VLANs** | Per-VLAN RX/TX Mbps, total RX/TX data and wired client count; enable/disable each VLAN, create/update VLANs (VID, name, tagged/untagged ports), delete VLANs |
| **Network schedules** | Enable/disable each LAN network and its schedule; set the days and hours a network (e.g. Guest LAN) is available |
| **Firewall** | WAN ping, anti-spoof, drop invalid IPv4, remote web admin, remote SSH admin toggles, plus one switch per zone-firewall forwarding (e.g. `Guest LAN Zone → Primary LAN Zone`) |
| **Other** | DHCP lease count, firewall connection count, raw `api_get` / `api_set` actions for anything else in the NCOS tree |
| **UI** | Auto-discovering `custom:cradlepoint-card` and a 5-view dashboard |
| **Multiple routers** | Add as many routers as you like. Each one is its own device, and the card shows a tab per router. |

Entities are only created for features the router actually reports. For example, a router without a modem gets no signal sensors.

## How it talks to the router

I evaluated several ways to reach the router:

- **Local NCOS REST API (used).** It is fast, structured JSON and covers both read and write. It is the same API the router's web UI uses: `GET/PUT/POST/DELETE https://<router>/api/{status|config|control}/…`.
- **SSH.** The NCOS CLI is a thin shell over the same tree, so it offers nothing more and is slower to parse.
- **SNMP.** It is read-only for most of what's needed, is disabled by default, and has no WiFi/VLAN/schedule control.
- **NetCloud Manager cloud API.** It needs a subscription and API keys, and it does not work offline.

Notes:

- Firmware 7.x requires **HTTP Basic auth over HTTPS** with a self-signed certificate. Digest auth is used automatically if older firmware asks for it.
- The integration tries HTTPS first and falls back to HTTP automatically.
- Writes use the NCOS form body `data=<json>`.

## Installation

### HACS (custom repository)

1. Open HACS, then ⋮ → **Custom repositories**.
2. Add this repository's URL with the category **Integration**.
3. Install **Cradlepoint Router (NetCloud OS)**, then restart Home Assistant.

### Manual / Docker

Copy `custom_components/cradlepoint` into your HA config's `custom_components/` folder, then restart Home Assistant.

## Configuration

Go to **Settings → Devices & Services → Add Integration → Cradlepoint**.

| Field | Notes |
|---|---|
| Host | The router's LAN IP, e.g. `192.168.0.1` |
| Username / Password | The router admin login. The factory password is printed on the router label. |
| Name | Optional. It defaults to the router's System ID. |
| Port | `0` = default (443 / 80) |
| Use HTTPS / Verify SSL | HTTPS on, verify off (the router uses a self-signed certificate) |
| Demo mode | Simulated router (E320/E400/E300/IBR900/R1900) for trying the integration without hardware |

- **Change settings later:** use the router entry's ⋮ → **Reconfigure**. You can edit the name, host, username, password, port, HTTPS/SSL, polling interval and timeout.
  - The new settings are tested first and only saved if they work.
  - Leave the password blank to keep the current one.
  - Pointing an entry at a different router is refused. Add that one as a new router instead.
  - Entity IDs and history are kept, even if you change the name.
  - Failed logins trigger a re-authentication prompt.
- **Options:** polling interval (default 30 s) and request timeout.
- **Several routers:** repeat *Add Integration*. Each router is identified by its MAC address, so the same router can't be added twice.

> Use an admin account. Read-only users can see stats but every toggle will fail.

## Lovelace card

Once a router is added, the card is loaded automatically. You don't need to add a resource.

```yaml
type: custom:cradlepoint-card
# all optional:
device_id: 0123abcd...        # pin to one router (otherwise tabs for all routers)
title: Home Router
sections: [stats, ports, wan, wifi, vlans, networks, firewall]
```

What the card shows:

- **Header:** model, firmware, uptime, online status, and a reboot button (with a confirmation).
- **Stats:** CPU/RAM/disk bars and tiles for temperature, power, LAN/WAN Mbps, WiFi clients, DHCP leases and connections.
- **Ports:** a port grid with link LEDs, labels, speeds and per-port rates. Click a port to toggle it; it asks first, with an extra warning for the WAN port.
- **WAN:** each WAN with its signal and a toggle.
- **WiFi:** radios and SSIDs with toggles, plus a ✏️ button to edit an SSID name and password inline.
- **VLANs:** RX/TX rate, total data and wired clients per VLAN, plus a toggle.
- **Networks and schedules, firewall:** toggles. Risky toggles (WAN, firewall, LAN) ask for confirmation.

## Dashboard

`dashboards/cradlepoint_dashboard.yaml` has 5 views: Overview, WiFi, Networks, Firewall and Everything. To use it, copy it to `<config>/dashboards/` and add:

```yaml
lovelace:
  dashboards:
    cradlepoint-dashboard:
      mode: yaml
      title: Cradlepoint
      icon: mdi:router-network
      show_in_sidebar: true
      filename: dashboards/cradlepoint_dashboard.yaml
```

You can also paste any of its views into a UI dashboard with the raw configuration editor.

## Actions (services)

`device_id` is optional when only one router is configured.

| Action | Fields |
|---|---|
| `cradlepoint.reboot` | `device_id` |
| `cradlepoint.set_port` | `port`, `enabled` |
| `cradlepoint.set_wifi` | `enabled` to toggle all WiFi; `radio` (+ `enabled`) for one radio; `radio` + `bss` + any of `enabled`, `ssid`, `password`, `hidden` to edit one SSID |
| `cradlepoint.set_wan` | `wan` (e.g. `ethernet-wan`, `mdm-xxxxxxxx`), `enabled` |
| `cradlepoint.set_vlan` | `vid`, `name`, `mode` (`lan`/`disabled`), `tagged_ports`, `untagged_ports`. Creates the VLAN or updates it. |
| `cradlepoint.delete_vlan` | `vid` (the WAN VLAN is protected) |
| `cradlepoint.set_network_schedule` | `network` (name or id), `enabled`, `days`, `start_hour`, `end_hour` (wraps past midnight, e.g. 22 → 6) |
| `cradlepoint.set_reboot_schedule` | `frequency` (`never`/`daily`/`weekly`/`monthly`), `time` (`03:00 AM`), `day_of_week`, `day_of_month` |
| `cradlepoint.set_firewall_forwarding` | `forwarding` (id or `Src Zone → Dst Zone`), `enabled` |
| `cradlepoint.api_get` | `path`. Returns the data as a response. |
| `cradlepoint.api_set` | `method` (`put`/`post`/`delete`), `path`, `value`. Advanced. |

Example: open the Guest WiFi network only on weekends, from 09:00 to 21:00.

```yaml
action: cradlepoint.set_network_schedule
data:
  network: Guest LAN
  enabled: true
  days: [saturday, sunday]
  start_hour: 9
  end_hour: 21
```

## Caveats

- **There is no single "firewall off" switch in NCOS.** NCOS uses a zone-based firewall. This integration exposes the individual protections and every zone forwarding as switches, rather than inventing a master switch that could lock you out.
- **WiFi passwords are write-only.** The router only returns them encrypted, so the password entity always shows `********`. Setting it changes the password.
- **Turning off the WAN profile or port you reach the internet through** will cut the connection, as you'd expect. Turning off the LAN port or VLAN that Home Assistant uses to reach the router will make the integration unavailable until you fix it at the router.
- **What per-VLAN stats count.** They come from the router's own interface for each VLAN (`status/lan/devices`).
  - RX is traffic the router receives from the VLAN, TX is traffic it sends to it.
  - WiFi traffic is not included, nor is traffic between two devices on the same VLAN that never reaches the router.
  - Disabled VLANs have no counters, so they have no sensors until you enable them. The WAN VLAN is covered by the WAN sensors.
  - The totals restart from zero when the router reboots. Home Assistant's long-term statistics handle that.
- **The icon** needs Home Assistant 2026.3 or later. Older versions show a placeholder; everything else works from 2025.8.
- **VLAN uids are the VLAN names on NCOS.** Renaming a VLAN in the router UI recreates its HA switch.

## Security

- Credentials are stored in Home Assistant's config entry storage, like every other integration.
- The integration never exposes the WAN-profile tree, which on NCOS contains the web-UI admin password in plaintext, in entity attributes or logs.
- Debug logs mask PSK writes.

## Tested on

- **Cradlepoint E320-5GB, NCOS 7.26.41:** read path verified end to end in Home Assistant 2026.12.0 (5 ports, Ethernet + 5G WAN, 2 radios / 8 SSIDs, 8 VLANs, 6 LANs, zone firewall).
- **Write paths** were verified against the demo router through HA actions. On real hardware, a port enable/disable round trip was tested (see `AI-Changelog.md`).
- **Other models (E400, E300, IBR, R1900, AER)** use the same API tree. Optional endpoints that a model lacks are skipped.

## Development

```bash
python -m pytest tests/          # parser + demo-API tests (no HA install needed)
node tests/test_card.mjs         # card render smoke test
node tests/test_card.mjs states.json   # ...against a dump of real HA states
```

## License

MIT. See [LICENSE](LICENSE).
