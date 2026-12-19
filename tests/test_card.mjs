// Render smoke test for cradlepoint-card.js with a minimal DOM stub.
// Usage: node tests/test_card.mjs [states.json]   (defaults to synthetic states)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const here = path.dirname(fileURLToPath(import.meta.url));
const defined = {};
class FakeEl {
  constructor() { this._html = ""; }
  attachShadow() { this.shadowRoot = { innerHTML: "", querySelectorAll: () => [], querySelector: () => null, getElementById: () => null }; return this.shadowRoot; }
  dispatchEvent() { return true; }
}
globalThis.HTMLElement = FakeEl;
globalThis.window = globalThis;
globalThis.customElements = { define: (n, c) => (defined[n] = c) };
globalThis.CustomEvent = class { constructor(t, o) { this.type = t; Object.assign(this, o); } };
const origInfo = console.info; console.info = () => {};
await import(path.join(here, "../custom_components/cradlepoint/frontend/cradlepoint-card.js"));
console.info = origInfo;

const Card = defined["cradlepoint-card"];
assert.ok(Card, "card registered");
assert.ok(window.customCards.some((c) => c.type === "cradlepoint-card"), "card picker entry");

let states = [];
if (process.argv[2]) states = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
else {
  const mk = (entity_id, state, attributes) => ({ entity_id, state, attributes });
  states = [
    mk("sensor.r1_cpu", "12", { cp_role: "cpu" }),
    mk("sensor.r1_settings", "ok", { cp_role: "settings", model: "E320-5GB", firmware: "7.26.41", system_id: "R1" }),
    mk("binary_sensor.r1_internet", "on", { cp_role: "internet" }),
    mk("switch.r1_port_1", "on", { cp_role: "port", cp_key: 1, label: "Ethernet 1", link: "up", speed: "1000FD" }),
    mk("switch.r1_ssid_0_0", "on", { cp_role: "ssid", cp_key: "0_0", ssid: "Home <&>", band: "2.4 GHz", security: "wpa2psk" }),
    mk("text.r1_ssid_0_0_name", "Home", { cp_role: "ssid_name", cp_key: "0_0" }),
    mk("switch.r1_vlan_3", "on", { cp_role: "vlan", cp_key: 3, name: "lan", vid: 3, mode: "lan", ports: [{ port: 1, mode: "tagged" }] }),
    mk("sensor.r1_vlan_3_rx", "12.5", { cp_role: "vlan_rx", cp_key: 3 }),
    mk("sensor.r1_vlan_3_rx_data", "24.45", { cp_role: "vlan_rx_data", cp_key: 3, unit_of_measurement: "GB" }),
    mk("sensor.r1_vlan_3_tx", "unavailable", { cp_role: "vlan_tx", cp_key: 3 }),
    mk("sensor.r1_vlan_3_clients", "26", { cp_role: "vlan_clients", cp_key: 3 }),
    mk("switch.r1_vlan_300", "off", { cp_role: "vlan", cp_key: 300, name: "bk-lan", vid: 300, mode: "disabled", ports: [] }),
    mk("switch.r2_port_1", "off", { cp_role: "port", cp_key: 1, label: "Ethernet 1", link: "down" }),
  ];
}
const st = {}, ents = {};
for (const s of states) {
  st[s.entity_id] = s;
  const obj = s.entity_id.split(".")[1];
  const dev = obj.startsWith("lab_e400") ? "dev_lab" : obj.startsWith("r2") ? "dev_r2" : "dev_main";
  ents[s.entity_id] = { platform: "cradlepoint", device_id: dev };
}
const hass = { states: st, entities: ents, devices: { dev_main: { name: "Main" }, dev_lab: { name: "Lab" }, dev_r2: { name: "R2" } }, callService: async () => {} };

const card = new Card();
card.setConfig({});
card.hass = hass;
const html = card.shadowRoot.innerHTML;
assert.ok(html.includes("<ha-card>"), "renders card");
assert.ok(html.includes('class="tabs"'), "router tabs for multiple routers");
assert.ok(html.includes("Ports") && html.includes('class="port'), "port grid");
assert.ok(!html.includes("<&>"), "ssid escaped");
for (const sec of ["WiFi", "VLANs"]) assert.ok(html.includes(sec), `section ${sec}`);
assert.ok(!/undefined|NaN/.test(html), "no undefined/NaN");
if (!process.argv[2]) {
  assert.ok(html.includes("RX 12.5 Mb/s") && /24\.[45] GB/.test(html) && html.includes("26 wired clients"), "vlan stats");
  assert.ok(!html.includes("TX —") && (html.match(/class="vl"/g) || []).length === 1, "no stats line without data");
}
if (process.argv[2]) for (const sec of ["WAN", "Firewall", "Networks", "CPU"]) assert.ok(html.includes(sec), `section ${sec}`);

const pinned = new Card();
pinned.setConfig({ device_id: "dev_main", sections: ["ports"] });
pinned.hass = hass;
const h2 = pinned.shadowRoot.innerHTML;
assert.ok(!h2.includes('class="tabs"') && !h2.includes(">VLANs<"), "pinned device + section filter");

const empty = new Card();
empty.setConfig({});
empty.hass = { states: {}, entities: {}, devices: {}, callService: async () => {} };
assert.ok(empty.shadowRoot.innerHTML.includes("No Cradlepoint routers"), "empty state");

fs.writeFileSync(path.join(process.env.TMPDIR || "/tmp", "cradlepoint-card-render.html"), `<meta charset=utf-8><style>body{font-family:sans-serif;--divider-color:#ddd;--secondary-background-color:#f3f3f3;--primary-color:#0067b8;--secondary-text-color:#666}</style>${html}`);
console.log(`ok - card rendered ${html.length} chars from ${states.length} entities`);
