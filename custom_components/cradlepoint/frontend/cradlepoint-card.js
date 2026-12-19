/*
 * Cradlepoint Router Card for Home Assistant
 * Auto-discovers entities from the `cradlepoint` integration via their
 * cp_role / cp_key attributes. Supports any number of routers.
 *
 *   type: custom:cradlepoint-card
 *   device_id: <optional, pins one router; otherwise tabs for all>
 *   title: <optional>
 *   sections: [stats, ports, wan, wifi, vlans, networks, firewall]   # optional
 */
const CP_VERSION = "1.1.0";
const ALL_SECTIONS = ["stats", "ports", "wan", "wifi", "vlans", "networks", "firewall"];

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtNum(v, digits = 1) {
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(digits) : "—";
}
function fmtRate(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n >= 1000) return (n / 1000).toFixed(2) + " Gb/s";
  if (n >= 1) return n.toFixed(1) + " Mb/s";
  return (n * 1000).toFixed(0) + " kb/s";
}
function fmtUptime(sec) {
  const s = Number(sec);
  if (!Number.isFinite(s)) return "—";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

class CradlepointCard extends HTMLElement {
  setConfig(config) {
    this._config = { sections: ALL_SECTIONS, ...config };
    this._selected = config.device_id || null;
    this._editing = null; // ssid key being edited
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    this._hass = hass;
    if (this._editing) return; // don't clobber inline inputs
    this._render();
  }

  getCardSize() {
    return 12;
  }

  static getStubConfig() {
    return {};
  }

  // ------------------------------------------------------------ discovery
  _routers() {
    const hass = this._hass;
    const byDev = {};
    for (const [eid, st] of Object.entries(hass.states)) {
      const role = st.attributes && st.attributes.cp_role;
      if (!role) continue;
      const ent = hass.entities && hass.entities[eid];
      if (ent && ent.platform && ent.platform !== "cradlepoint") continue;
      const dev = (ent && ent.device_id) || "unknown";
      (byDev[dev] = byDev[dev] || []).push({ eid, st, role, key: st.attributes.cp_key });
    }
    return byDev;
  }

  _index(list) {
    const idx = { one: {}, many: {} };
    for (const e of list) {
      if (e.key === undefined || e.key === null) idx.one[e.role] = e;
      else {
        (idx.many[e.role] = idx.many[e.role] || {})[e.key] = e;
      }
    }
    return idx;
  }

  // -------------------------------------------------------------- actions
  _call(domain, service, data) {
    return this._hass.callService(domain, service, data).catch((err) => {
      // eslint-disable-next-line no-console
      console.error("cradlepoint-card", err);
      this._toast(err.message || String(err));
    });
  }
  _toast(msg) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message: msg }, bubbles: true, composed: true }));
  }
  _toggle(e, confirmMsg) {
    if (!e) return;
    if (confirmMsg && !window.confirm(confirmMsg)) return;
    const on = e.st.state === "on";
    this._call("switch", on ? "turn_off" : "turn_on", { entity_id: e.eid });
  }
  _moreInfo(eid) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: eid }, bubbles: true, composed: true }));
  }

  // --------------------------------------------------------------- render
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const routers = this._routers();
    const ids = Object.keys(routers);
    if (!ids.length) {
      this.shadowRoot.innerHTML = `<ha-card><div class="empty">No Cradlepoint routers found. Add one under Settings → Devices &amp; Services.</div></ha-card>`;
      return;
    }
    if (!this._selected || !routers[this._selected]) this._selected = ids[0];
    const ix = this._index(routers[this._selected]);
    const dev = (this._hass.devices && this._hass.devices[this._selected]) || {};
    const sec = new Set(this._config.sections);
    const one = (r) => ix.one[r];
    const many = (r) => Object.values(ix.many[r] || {});
    const val = (r) => (one(r) ? one(r).st.state : undefined);
    const settings = one("settings") ? one("settings").st.attributes : {};
    const internet = one("internet");
    const online = internet && internet.st.state === "on";

    const tabs =
      !this._config.device_id && ids.length > 1
        ? `<div class="tabs">${ids
            .map((id) => {
              const d = (this._hass.devices && this._hass.devices[id]) || {};
              return `<button class="tab ${id === this._selected ? "sel" : ""}" data-dev="${esc(id)}">${esc(d.name_by_user || d.name || id)}</button>`;
            })
            .join("")}</div>`
        : "";

    const uptimeE = one("uptime");
    const header = `
      <div class="hdr">
        <ha-icon icon="mdi:router-network" class="logo"></ha-icon>
        <div class="hdr-txt">
          <div class="name">${esc(this._config.title || dev.name_by_user || dev.name || settings.system_id || "Cradlepoint")}</div>
          <div class="sub">${esc(settings.model || dev.model || "")} · NCOS ${esc(settings.firmware || dev.sw_version || "?")} · up ${fmtUptime(uptimeE && uptimeE.st.attributes.uptime_seconds)}</div>
        </div>
        <span class="pill ${online ? "ok" : "bad"}">${online ? "Online" : "Offline"}</span>
        ${one("reboot") ? `<button class="btn danger" data-act="reboot" title="Reboot router"><ha-icon icon="mdi:restart"></ha-icon></button>` : ""}
      </div>`;

    const tile = (role, label, icon, fmt) => {
      const e = one(role);
      if (!e) return "";
      return `<div class="tile" data-more="${e.eid}"><ha-icon icon="${icon}"></ha-icon><div class="tv">${fmt(e.st.state, e)}</div><div class="tl">${label}</div></div>`;
    };
    const pct = (v) => `${fmtNum(v, 0)}%`;
    const bar = (role, label, icon) => {
      const e = one(role);
      if (!e) return "";
      const n = Math.max(0, Math.min(100, Number(e.st.state) || 0));
      const cls = n > 85 ? "bad" : n > 65 ? "warn" : "ok";
      return `<div class="bar" data-more="${e.eid}"><ha-icon icon="${icon}"></ha-icon><span class="bl">${label}</span><div class="track"><div class="fill ${cls}" style="width:${n}%"></div></div><span class="bv">${pct(e.st.state)}</span></div>`;
    };

    let stats = "";
    if (sec.has("stats")) {
      stats = `
      <div class="section">
        ${bar("cpu", "CPU", "mdi:cpu-64-bit")}
        ${bar("memory", "RAM", "mdi:memory")}
        ${bar("disk", "Disk", "mdi:harddisk")}
        <div class="tiles">
          ${tile("temperature", "Temp", "mdi:thermometer", (v) => `${fmtNum(v, 0)}°`)}
          ${tile("power", "Power", "mdi:flash", (v) => `${fmtNum(v, 1)} W`)}
          ${tile("lan_bw", "LAN total", "mdi:swap-vertical", fmtRate)}
          ${tile("wan_rx", "WAN ↓", "mdi:download", fmtRate)}
          ${tile("wan_tx", "WAN ↑", "mdi:upload", fmtRate)}
          ${tile("wifi_clients", "WiFi clients", "mdi:wifi", (v) => fmtNum(v, 0))}
          ${tile("dhcp", "DHCP leases", "mdi:lan-connect", (v) => fmtNum(v, 0))}
          ${tile("fw_conn", "Connections", "mdi:connection", (v) => fmtNum(v, 0))}
        </div>
      </div>`;
    }

    let ports = "";
    if (sec.has("ports") && many("port").length) {
      const rx = ix.many.port_rx || {}, tx = ix.many.port_tx || {};
      ports = `<div class="section"><div class="st">Ports</div><div class="ports">${many("port")
        .sort((a, b) => a.key - b.key)
        .map((p) => {
          const a = p.st.attributes;
          const enabled = p.st.state === "on";
          const up = a.link === "up";
          const label = (a.label || "").split(";").slice(-1)[0].trim() || a.label;
          return `<div class="port ${enabled ? "" : "off"} ${up ? "up" : "down"}" data-port="${p.key}" title="${esc(a.label)}\nClick to ${enabled ? "disable" : "enable"}">
            <div class="jack"><span class="led"></span><span class="pn">${a.is_wan ? "WAN" : p.key}</span></div>
            <div class="pl">${esc(label)}</div>
            <div class="ps">${up ? esc(a.speed || "up") : enabled ? "no link" : "disabled"}</div>
            <div class="pr">↓ ${fmtRate(rx[p.key] && rx[p.key].st.state)}<br>↑ ${fmtRate(tx[p.key] && tx[p.key].st.state)}</div>
          </div>`;
        })
        .join("")}</div></div>`;
    }

    const row = (title, subtitle, sw, extra = "") => `
      <div class="row">
        <div class="rt"><div>${title}</div>${subtitle ? `<div class="rs">${subtitle}</div>` : ""}</div>
        ${extra}
        ${sw ? `<ha-switch data-sw="${sw.eid}" ${sw.st.state === "on" ? "checked" : ""}></ha-switch>` : ""}
      </div>`;

    let wan = "";
    if (sec.has("wan") && many("wan").length) {
      const sig = ix.many.signal_signal_percent || {};
      wan = `<div class="section"><div class="st">WAN</div>${many("wan")
        .map((w) => {
          const a = w.st.attributes;
          const s = sig[w.key] ? ` · signal ${fmtNum(sig[w.key].st.state, 0)}%` : "";
          const extra = a.signal_rsrp !== undefined ? ` · RSRP ${a.signal_rsrp} · SINR ${a.signal_sinr}` : "";
          return row(
            `${a.primary ? "★ " : ""}${esc(a.name)}`,
            `${esc(a.state)} ${a.ip_address ? "· " + esc(a.ip_address) : ""}${s}${extra}${a.signal_carrier ? " · " + esc(a.signal_carrier) : ""}`,
            w,
            `<span class="dot ${a.state === "connected" ? "ok" : "bad"}"></span>`
          );
        })
        .join("")}</div>`;
    }

    let wifi = "";
    if (sec.has("wifi") && (one("wifi") || many("ssid").length)) {
      const names = ix.many.ssid_name || {}, pw = ix.many.ssid_password || {};
      const radios = many("radio")
        .map((r) => row(`<ha-icon icon="mdi:access-point"></ha-icon> ${esc(r.st.attributes.band)}`, `ch ${esc(r.st.attributes.channel ?? "?")} · ${r.st.attributes.clients ?? 0} clients`, r))
        .join("");
      const ssids = many("ssid")
        .sort((a, b) => String(a.key).localeCompare(String(b.key)))
        .map((s) => {
          const a = s.st.attributes;
          if (this._editing === s.key) {
            return `<div class="row edit">
              <input id="ed-name" value="${esc(a.ssid)}" maxlength="32" placeholder="SSID">
              ${pw[s.key] ? `<input id="ed-pass" type="password" maxlength="63" placeholder="New password (blank = keep)">` : ""}
              <button class="btn" data-save="${esc(s.key)}">Save</button>
              <button class="btn ghost" data-cancel="1">Cancel</button>
            </div>`;
          }
          return row(
            `${esc(a.ssid || "(no name)")}${a.hidden ? " <span class='tag'>hidden</span>" : ""}`,
            `${esc(a.band)} · ${esc(a.security)} · ${a.clients ?? 0} clients`,
            s,
            names[s.key] ? `<button class="btn ghost icon" data-edit="${esc(s.key)}" title="Edit name / password"><ha-icon icon="mdi:pencil"></ha-icon></button>` : ""
          );
        })
        .join("");
      wifi = `<div class="section"><div class="st">WiFi ${one("wifi") ? `<ha-switch data-sw="${one("wifi").eid}" ${one("wifi").st.state === "on" ? "checked" : ""}></ha-switch>` : ""}</div>${radios}${ssids}</div>`;
    }

    let vlans = "";
    if (sec.has("vlans") && many("vlan").length) {
      const stat = (role, key) => {
        const e = (ix.many[role] || {})[key];
        return e && !["unavailable", "unknown"].includes(e.st.state) ? e : null;
      };
      const traffic = (label, dir, key) => {
        const rate = stat(`vlan_${dir}`, key), total = stat(`vlan_${dir}_data`, key);
        if (!rate && !total) return "";
        const e = rate || total;
        const sum = total ? ` <span class="vt">(${fmtNum(total.st.state, 1)} ${esc(total.st.attributes.unit_of_measurement || "")})</span>` : "";
        return `<span class="vs" data-more="${e.eid}">${label} ${fmtRate(rate ? rate.st.state : undefined)}${sum}</span>`;
      };
      vlans = `<div class="section"><div class="st">VLANs</div>${many("vlan")
        .sort((a, b) => a.key - b.key)
        .map((v) => {
          const a = v.st.attributes;
          const ports = (a.ports || []).map((p) => `${p.port}${p.mode === "tagged" ? "T" : "U"}`).join(" ") || "no ports";
          const cl = stat("vlan_clients", v.key);
          const clients = cl ? `<span class="vs" data-more="${cl.eid}">${fmtNum(cl.st.state, 0)} wired clients</span>` : "";
          const line = traffic("RX", "rx", v.key) + traffic("TX", "tx", v.key) + clients;
          return row(`<span class="vid">${a.vid}</span> ${esc(a.name)}`, `${esc(a.mode)} · ${esc(ports)}${line ? `<div class="vl">${line}</div>` : ""}`, v);
        })
        .join("")}</div>`;
    }

    let nets = "";
    if (sec.has("networks") && many("lan").length) {
      const sch = ix.many.lan_schedule || {};
      nets = `<div class="section"><div class="st">Networks &amp; schedules</div>${many("lan")
        .map((l) => {
          const a = l.st.attributes;
          const s = sch[l.key];
          const days = s ? Object.entries(s.st.attributes.schedule || {}).filter(([, h]) => h !== "off") : [];
          const sumy = days.length ? days.map(([d, h]) => `${d.slice(0, 3)} ${h}`).join("; ") : "no hours set";
          return (
            row(esc(a.name), `${esc(a.ip_address || "")}/${esc(a.netmask || "")}`, l) +
            (s ? row(`<span class="indent">Schedule</span>`, esc(sumy), s) : "")
          );
        })
        .join("")}</div>`;
    }

    let fw = "";
    if (sec.has("firewall") && (many("firewall").length || many("forwarding").length)) {
      fw = `<div class="section"><div class="st">Firewall</div>${many("firewall")
        .map((f) => row(esc(f.st.attributes.friendly_name.replace(/^.*Firewall: /, "")), "", f))
        .join("")}${many("forwarding")
        .map((f) => {
          const a = f.st.attributes;
          return row(`${esc(a.src_zone)} → ${esc(a.dst_zone)}`, `${esc(a.policy)} (${esc(a.action)})`, f);
        })
        .join("")}</div>`;
    }

    this.shadowRoot.innerHTML = `<style>${CradlepointCard.styles}</style>
      <ha-card>${tabs}${header}${stats}${ports}${wan}${wifi}${vlans}${nets}${fw}</ha-card>`;
    this._bind(ix);
  }

  _bind(ix) {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-dev]").forEach((b) =>
      b.addEventListener("click", () => {
        this._selected = b.dataset.dev;
        this._render();
      })
    );
    root.querySelectorAll("[data-more]").forEach((b) => b.addEventListener("click", () => this._moreInfo(b.dataset.more)));
    root.querySelectorAll("[data-sw]").forEach((sw) =>
      sw.addEventListener("change", (ev) => {
        const eid = sw.dataset.sw;
        const role = this._hass.states[eid].attributes.cp_role;
        const risky = { wan: "Toggle this WAN connection?", firewall: "Change this firewall setting?", forwarding: "Change this firewall zone forwarding?", lan: "Toggle this LAN network?" }[role];
        if (risky && !window.confirm(risky)) {
          sw.checked = !sw.checked;
          return;
        }
        this._call("switch", ev.target.checked ? "turn_on" : "turn_off", { entity_id: eid });
      })
    );
    root.querySelectorAll("[data-port]").forEach((el) =>
      el.addEventListener("click", () => {
        const p = ix.many.port[el.dataset.port];
        const on = p.st.state === "on";
        const msg = `${on ? "Disable" : "Enable"} port ${p.key} (${p.st.attributes.label})?${p.st.attributes.is_wan && on ? "\n⚠ This is the WAN port." : ""}`;
        this._toggle(p, msg);
      })
    );
    const rb = root.querySelector('[data-act="reboot"]');
    if (rb)
      rb.addEventListener("click", () => {
        if (window.confirm("Reboot this Cradlepoint router? Network access will drop for ~2 minutes.")) {
          this._call("button", "press", { entity_id: ix.one.reboot.eid });
        }
      });
    root.querySelectorAll("[data-edit]").forEach((b) =>
      b.addEventListener("click", () => {
        this._editing = b.dataset.edit;
        this._render();
        const inp = this.shadowRoot.getElementById("ed-name");
        if (inp) inp.focus();
      })
    );
    root.querySelectorAll("[data-cancel]").forEach((b) =>
      b.addEventListener("click", () => {
        this._editing = null;
        this._render();
      })
    );
    root.querySelectorAll("[data-save]").forEach((b) =>
      b.addEventListener("click", async () => {
        const key = b.dataset.save;
        const name = root.getElementById("ed-name");
        const pass = root.getElementById("ed-pass");
        const nameE = (ix.many.ssid_name || {})[key];
        const passE = (ix.many.ssid_password || {})[key];
        if (pass && pass.value && (pass.value.length < 8 || pass.value.length > 63)) {
          this._toast("WiFi password must be 8-63 characters");
          return;
        }
        if (nameE && name && name.value && name.value !== nameE.st.state) {
          await this._call("text", "set_value", { entity_id: nameE.eid, value: name.value });
        }
        if (passE && pass && pass.value) {
          await this._call("text", "set_value", { entity_id: passE.eid, value: pass.value });
        }
        this._editing = null;
        this._render();
      })
    );
  }
}

CradlepointCard.styles = `
  ha-card { padding: 12px 14px 14px; }
  .empty { padding: 16px; color: var(--secondary-text-color); }
  .tabs { display:flex; gap:6px; margin-bottom:10px; flex-wrap:wrap; }
  .tab { border:1px solid var(--divider-color); background:none; color:var(--primary-text-color); border-radius:14px; padding:4px 12px; cursor:pointer; }
  .tab.sel { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .hdr { display:flex; align-items:center; gap:10px; }
  .logo { --mdc-icon-size: 34px; color: var(--primary-color); }
  .hdr-txt { flex:1; min-width:0; }
  .name { font-size: 1.2em; font-weight: 600; }
  .sub { color: var(--secondary-text-color); font-size: .85em; }
  .pill { padding: 2px 10px; border-radius: 10px; font-size:.8em; font-weight:600; }
  .pill.ok { background: rgba(67,160,71,.18); color: var(--success-color, #43a047); }
  .pill.bad { background: rgba(219,68,55,.18); color: var(--error-color, #db4437); }
  .btn { border:none; border-radius:8px; padding:6px 10px; cursor:pointer; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .btn.ghost { background:none; color: var(--primary-text-color); border:1px solid var(--divider-color); }
  .btn.icon { padding:2px 6px; } .btn.icon ha-icon { --mdc-icon-size:18px; }
  .btn.danger { background: var(--error-color, #db4437); }
  .section { margin-top: 14px; }
  .st { font-weight:600; margin-bottom:6px; display:flex; align-items:center; justify-content:space-between; color: var(--primary-text-color); }
  .bar { display:flex; align-items:center; gap:8px; margin:4px 0; cursor:pointer; }
  .bar ha-icon { --mdc-icon-size:18px; color: var(--secondary-text-color); }
  .bl { width:38px; font-size:.85em; } .bv { width:42px; text-align:right; font-size:.85em; }
  .track { flex:1; height:8px; border-radius:4px; background: var(--divider-color); overflow:hidden; }
  .fill { height:100%; border-radius:4px; } .fill.ok{background:var(--success-color,#43a047);} .fill.warn{background:var(--warning-color,#ffa600);} .fill.bad{background:var(--error-color,#db4437);}
  .tiles { display:grid; grid-template-columns: repeat(auto-fill, minmax(92px,1fr)); gap:8px; margin-top:10px; }
  .tile { background: var(--secondary-background-color); border-radius:10px; padding:8px; text-align:center; cursor:pointer; }
  .tile ha-icon { --mdc-icon-size:20px; color: var(--primary-color); }
  .tv { font-weight:600; font-size:1.05em; } .tl { font-size:.75em; color: var(--secondary-text-color); }
  .ports { display:grid; grid-template-columns: repeat(auto-fill, minmax(96px,1fr)); gap:8px; }
  .port { background: var(--secondary-background-color); border-radius:10px; padding:8px; cursor:pointer; border:2px solid transparent; font-size:.8em; }
  .port.up { border-color: rgba(67,160,71,.55); }
  .port.off { opacity:.5; border-style:dashed; border-color: var(--divider-color); }
  .jack { display:flex; align-items:center; gap:6px; font-weight:700; font-size:1.15em; }
  .led { width:10px; height:10px; border-radius:50%; background:#777; }
  .port.up .led { background:#43a047; box-shadow:0 0 6px #43a047; }
  .pl { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin-top:2px; }
  .ps, .pr { color: var(--secondary-text-color); }
  .row { display:flex; align-items:center; gap:8px; padding:6px 0; border-bottom:1px solid var(--divider-color); }
  .row:last-child { border-bottom:none; }
  .row.edit input { flex:1; min-width:0; padding:6px 8px; border-radius:6px; border:1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  .rt { flex:1; min-width:0; } .rs { font-size:.8em; color: var(--secondary-text-color); overflow:hidden; text-overflow:ellipsis; }
  .rt ha-icon { --mdc-icon-size:16px; }
  .dot { width:9px; height:9px; border-radius:50%; } .dot.ok{background:#43a047;} .dot.bad{background:#db4437;}
  .vl { display:flex; flex-wrap:wrap; gap:2px 12px; margin-top:2px; color: var(--primary-text-color); }
  .vs { cursor:pointer; white-space:nowrap; } .vt { color: var(--secondary-text-color); }
  .vid { display:inline-block; min-width:34px; font-weight:700; color: var(--primary-color); }
  .tag { font-size:.7em; padding:1px 6px; border-radius:6px; background: var(--divider-color); }
  .indent { padding-left: 14px; color: var(--secondary-text-color); }
`;

customElements.define("cradlepoint-card", CradlepointCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "cradlepoint-card",
  name: "Cradlepoint Router",
  description: "Ports, bandwidth, CPU/RAM/disk, power, WAN, WiFi, VLANs, schedules and firewall for Cradlepoint routers.",
  preview: true,
});
// eslint-disable-next-line no-console
console.info(`%c CRADLEPOINT-CARD %c v${CP_VERSION} `, "background:#0067b8;color:#fff", "background:#ddd;color:#000");
