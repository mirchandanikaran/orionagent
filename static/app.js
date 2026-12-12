/* ORION front end: HUD, mascot, voice. Plain JS, no dependencies. */
"use strict";
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtB = n => { n = +n || 0; const u = ["B","KB","MB","GB","TB"]; let i = 0; while (Math.abs(n) >= 1024 && i < u.length-1) { n /= 1024; i++; } return (i ? n.toFixed(1) : Math.round(n)) + " " + u[i]; };
const ago = t => { const s = Date.now()/1000 - t; if (s < 60) return Math.round(s)+"s"; if (s < 3600) return Math.round(s/60)+"m"; if (s < 86400) return Math.round(s/3600)+"h"; return Math.round(s/86400)+"d"; };
const shortUp = s => { const d = Math.floor(s/86400), h = Math.floor(s%86400/3600), m = Math.floor(s%3600/60); return (d ? d+"d " : "") + h + "h " + m + "m"; };

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { "Content-Type": "application/json", "X-Orion": "1", ...(opts.headers || {}) } });
  return r.json();
}
const post = (p, body) => api(p, { method: "POST", body: JSON.stringify(body || {}) });

function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 3500); }

function confirmBox(title, body) {
  return new Promise(res => {
    $("#m-title").textContent = title; $("#m-body").textContent = body; $("#modal").classList.remove("hidden");
    const done = v => { $("#modal").classList.add("hidden"); $("#m-yes").onclick = $("#m-no").onclick = null; res(v); };
    $("#m-yes").onclick = () => done(true); $("#m-no").onclick = () => done(false);
  });
}

/* ================= ICONS ================= */
const IC = {
  play: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 4v16l13-8z"/></svg>',
  stop: '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1"/></svg>',
  restart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5"/></svg>',
  x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M6 6l12 12M18 6L6 18"/></svg>',
};

/* ================= MASCOT: ORI ================= */
const Ori = {
  el: $("#ori"), mood: "idle", speaking: false, lastActive: Date.now(),
  moods: { idle: "calm", happy: "cheerful", alert: "on alert", crit: "critical", confused: "puzzled", sleep: "dozing", thinking: "thinking", party: "partying" },
  set(m, hold = 2500) {
    const el = this.el;
    el.classList.remove("happy", "alert", "crit", "confused", "sleep", "party");
    if (m && m !== "idle" && m !== "thinking") { void el.getBBox(); el.classList.add(m); }
    $("#happyeye").setAttribute("opacity", m === "happy" ? 1 : 0);
    $("#pupil").setAttribute("opacity", m === "happy" ? 0 : 1);
    $("#mood").textContent = "Mood · " + (this.moods[m] || m);
    this.mood = m;
    clearTimeout(this._t);
    if (["happy", "confused", "party"].includes(m)) this._t = setTimeout(() => this.set(this.base()), hold);
  },
  base() { const t = State.sec && State.sec.threat.level; return State.health === "crit" || t === "red" ? "crit" : State.health === "warn" || t === "amber" ? "alert" : "idle"; },
  say(text) { $("#bubble").textContent = text; },
  wake() { this.lastActive = Date.now(); if (this.mood === "sleep") this.set(this.base()); },
  blink() {
    const lid = $("#lid"); let h = 0, dir = 1;
    const step = () => { h += dir * 11; if (h >= 44) dir = -1; lid.setAttribute("height", Math.max(0, h)); if (h > 0) requestAnimationFrame(step); };
    if (this.mood !== "sleep") step();
  },
  look(x, y) {
    const r = this.el.getBoundingClientRect(); const cx = r.left + r.width/2, cy = r.top + r.height*0.37;
    const dx = x - cx, dy = y - cy, d = Math.hypot(dx, dy) || 1, k = Math.min(6, d/40);
    $("#pupil").setAttribute("transform", `translate(${(dx/d*k).toFixed(1)} ${(dy/d*k*0.7).toFixed(1)})`);
  },
  mouthLoop() {
    const bars = $$("#mouth rect");
    const tick = () => {
      bars.forEach((b, i) => {
        const h = this.speaking ? 2 + Math.abs(Math.sin(Date.now()/90 + i*1.7)) * 9 * Math.random() + 1 : 3;
        b.setAttribute("height", h.toFixed(1)); b.setAttribute("y", (108.5 - h/2).toFixed(1));
      });
      requestAnimationFrame(tick);
    };
    tick();
  },
  init() {
    this.mouthLoop();
    const loop = () => { this.blink(); setTimeout(loop, 2500 + Math.random()*4000); }; setTimeout(loop, 3000);
    document.addEventListener("pointermove", e => { this.look(e.clientX, e.clientY); this.wake(); });
    document.addEventListener("keydown", () => this.wake());
    setInterval(() => { if (Date.now() - this.lastActive > 180000 && !this.speaking && this.mood === "idle") { this.set("sleep"); $("#lid").setAttribute("height", 44); } }, 5000);
    const quips = ["Hey! That tickles.", "Systems humming along.", "Need something? Just ask.", "I watch the logs so you don't have to.", "Beep boop. Kidding, I'm sophisticated.", "Click me again and I'll file a ticket."];
    this.el.addEventListener("click", () => { $("#lid").setAttribute("height", 0); this.wake(); this.set("happy"); speak(quips[Math.floor(Math.random()*quips.length)]); });
  },
};

/* ================= REACTOR GAUGES ================= */
const R = 46, CIRC = 2*Math.PI*R, SWEEP = CIRC*0.75;
const REACT = [
  { id: "cpu", label: "CPU" , unit: "%" },
  { id: "mem", label: "Memory", unit: "%" },
  { id: "temp", label: "Thermal", unit: "°C" },
  { id: "disk", label: "Storage", unit: "%" },
];
function buildReactors() {
  const ticks = Array.from({ length: 36 }, (_, i) => { const a = (135 + i*7.5) * Math.PI/180; const r1 = 56, r2 = i % 4 ? 58 : 60;
    return i*7.5 <= 270 ? `<line x1="${60+r1*Math.cos(a)}" y1="${60+r1*Math.sin(a)}" x2="${60+r2*Math.cos(a)}" y2="${60+r2*Math.sin(a)}"/>` : ""; }).join("");
  $("#reactors").innerHTML = REACT.map(g => `
    <div class="reactor" id="r-${g.id}">
      <svg viewBox="0 0 120 120">
        <g class="ticks" stroke-width="1">${ticks}</g>
        <circle class="spin" cx="60" cy="60" r="38" fill="none" stroke="rgba(34,211,238,.25)" stroke-width="1" stroke-dasharray="2 6"/>
        <circle class="spin2" cx="60" cy="60" r="32" fill="none" stroke="rgba(34,211,238,.18)" stroke-width="4" stroke-dasharray="20 14"/>
        <circle class="trk" cx="60" cy="60" r="${R}" fill="none" stroke-width="6" stroke-dasharray="${SWEEP} ${CIRC}" transform="rotate(135 60 60)" stroke-linecap="round"/>
        <circle class="arc" cx="60" cy="60" r="${R}" fill="none" stroke-width="6" stroke-dasharray="${SWEEP} ${CIRC}" stroke-dashoffset="${SWEEP}" transform="rotate(135 60 60)"/>
        <text class="val" x="60" y="64" text-anchor="middle">--</text>
        <text class="unit" x="60" y="78" text-anchor="middle">${g.unit === "%" ? "PERCENT" : "CELSIUS"}</text>
      </svg>
      <div class="lbl">${g.label}</div><div class="sub">—</div>
    </div>`).join("");
}
function setReactor(id, v, max, sub, warnAt, critAt) {
  const el = $("#r-" + id); if (!el) return;
  const p = v == null ? 0 : Math.max(0, Math.min(1, v/max));
  el.querySelector(".arc").setAttribute("stroke-dashoffset", (SWEEP*(1-p)).toFixed(1));
  el.querySelector(".val").textContent = v == null ? "--" : Math.round(v);
  el.querySelector(".sub").textContent = sub;
  el.classList.toggle("warn", v >= warnAt && v < critAt); el.classList.toggle("crit", v >= critAt);
}
function focusEl(id) { const el = $(id); if (!el) return; const pv = el.closest("[data-view]"); if (pv && typeof goView === "function") goView(pv.dataset.view.split(" ")[0]); el.classList.remove("focus"); void el.offsetWidth; el.classList.add("focus"); el.scrollIntoView({ behavior: "smooth", block: "nearest" }); }

/* ================= CHARTS (canvas, hover crosshair) ================= */
class Chart {
  constructor(canvas, opts) {
    this.c = canvas; this.ctx = canvas.getContext("2d"); this.o = opts; this.data = [[], []]; this.hover = null;
    this.tip = canvas.parentElement.querySelector(".tip");
    canvas.addEventListener("pointermove", e => { const r = canvas.getBoundingClientRect(); this.hover = e.clientX - r.left; this.draw(); });
    canvas.addEventListener("pointerleave", () => { this.hover = null; this.tip.style.display = "none"; this.draw(); });
    new ResizeObserver(() => this.draw()).observe(canvas);
  }
  set(a, b) { this.data = [a, b]; this.draw(); }
  draw() {
    const c = this.c, dpr = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight; if (!W) return;
    if (c.width !== W*dpr) { c.width = W*dpr; c.height = H*dpr; }
    const x = this.ctx; x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
    const L = 44, T = 6, B = 18, PW = W - L - 6, PH = H - T - B;
    const [a, b] = this.data, n = Math.max(a.length, 2), N = 120;
    let max = this.o.max || Math.max(1, ...a, ...b) * 1.15;
    if (!this.o.max) { const p = Math.pow(10, Math.floor(Math.log10(max))); max = Math.ceil(max/p) * p; }
    x.font = "10px ui-monospace,monospace"; x.fillStyle = "#5b7f8f"; x.strokeStyle = "rgba(34,211,238,.1)"; x.lineWidth = 1;
    for (let i = 0; i <= 3; i++) { const yy = T + PH - PH*i/3; x.beginPath(); x.moveTo(L, yy + .5); x.lineTo(L + PW, yy + .5); x.stroke();
      x.textAlign = "right"; x.fillText(this.o.fmt(max*i/3), L - 6, yy + 3); }
    x.textAlign = "left"; x.fillText("-2m", L, H - 4); x.textAlign = "right"; x.fillText("now", L + PW, H - 4);
    const px = i => L + PW - (a.length - 1 - i) * PW/(N - 1), py = v => T + PH - Math.min(1, v/max)*PH;
    const line = (arr, col, fill) => {
      if (arr.length < 2) return;
      x.beginPath(); arr.forEach((v, i) => i ? x.lineTo(px(i), py(v)) : x.moveTo(px(i), py(v)));
      x.strokeStyle = col; x.lineWidth = 2; x.lineJoin = "round"; x.shadowColor = col; x.shadowBlur = 8; x.stroke(); x.shadowBlur = 0;
      if (fill) { x.lineTo(px(arr.length-1), T+PH); x.lineTo(px(0), T+PH); x.closePath(); const g = x.createLinearGradient(0, T, 0, T+PH); g.addColorStop(0, col + "40"); g.addColorStop(1, col + "00"); x.fillStyle = g; x.fill(); }
    };
    line(b, "#f472b6", false); line(a, "#22d3ee", true);
    if (this.hover != null && a.length > 1) {
      let i = Math.round(a.length - 1 - (L + PW - this.hover) * (N - 1)/PW); i = Math.max(0, Math.min(a.length - 1, i));
      const hx = px(i);
      x.strokeStyle = "rgba(215,246,255,.35)"; x.beginPath(); x.moveTo(hx + .5, T); x.lineTo(hx + .5, T + PH); x.stroke();
      [[a, "#22d3ee"], [b, "#f472b6"]].forEach(([arr, col]) => { if (arr[i] == null) return; x.beginPath(); x.arc(hx, py(arr[i]), 4, 0, 7); x.fillStyle = col; x.fill(); x.strokeStyle = "#03080d"; x.lineWidth = 2; x.stroke(); });
      const secs = a.length - 1 - i;
      this.tip.innerHTML = `<div class="dim">${secs ? secs + "s ago" : "now"}</div><div><i style="background:#22d3ee"></i>${this.o.names[0]} ${this.o.fmt(a[i])}</div><div><i style="background:#f472b6"></i>${this.o.names[1]} ${this.o.fmt(b[i] ?? 0)}</div>`;
      this.tip.style.display = "block";
      const tw = this.tip.offsetWidth; this.tip.style.left = Math.min(W - tw - 4, Math.max(4, hx + 12 - (hx > W*0.6 ? tw + 24 : 0))) + "px"; this.tip.style.top = "6px";
    }
  }
}

/* ================= STATE + POLLING ================= */
const State = { health: "ok", seenAlerts: new Set(), firstAlerts: true, ov: null };
let chLoad, chNet;

async function pollOverview() {
  try {
    const o = await api("/api/overview"); State.ov = o;
    $("#h-host").textContent = o.host; $("#h-up").textContent = shortUp(o.uptime); $("#h-load").textContent = o.load.join(" · ");
    $("#cpuinfo").textContent = `${o.cores} cores${o.freq ? " · " + o.freq + " MHz" : ""}`;
    setReactor("cpu", o.cpu, 100, `load ${o.load[0]}`, 75, 92);
    setReactor("mem", o.mem.pct, 100, `${fmtB(o.mem.used)} / ${fmtB(o.mem.total)}`, 80, 92);
    setReactor("temp", o.temp, 100, o.temp == null ? "no sensor" : (o.temp < 60 ? "cool" : o.temp < 75 ? "warm" : "hot"), 72, 82);
    setReactor("disk", o.disk.pct, 100, `${fmtB(o.disk.free)} free`, 85, 93);
    const h = o.history;
    $("#kv-swap").textContent = `${Math.round(o.swap.pct)}% · ${fmtB(o.swap.used)}`;
    $("#kv-procs").textContent = o.procs;
    $("#kv-rx").textContent = fmtB(h.rx.at(-1) || 0) + "/s"; $("#kv-tx").textContent = fmtB(h.tx.at(-1) || 0) + "/s";
    chLoad.set(h.cpu, h.mem); chNet.set(h.rx, h.tx);
    $("#cores").innerHTML = o.percore.map((c, i) => `<div class="core">CORE ${i} <span style="float:right">${c.toFixed(0)}%</span><div class="bar"><b style="width:${c}%"></b></div></div>`).join("")
      + (o.temp != null ? `<div class="core">PACKAGE TEMP <span style="float:right">${o.temp}°C</span><div class="bar"><b style="width:${o.temp}%;background:${o.temp > 80 ? "var(--crit)" : o.temp > 70 ? "var(--warn)" : "var(--cyan)"}"></b></div></div>` : "");
    $("#tempinfo").textContent = o.temp != null ? `${o.temp}°C` : "";
    renderAlerts(o.alerts);
    const crit = (o.temp ?? 0) > 82 || o.cpu > 95, warn = o.cpu > 85 || o.mem.pct > 88 || (o.temp ?? 0) > 72 || o.disk.pct > 90;
    const nh = crit ? "crit" : warn ? "warn" : "ok";
    if (nh !== State.health) { State.health = nh; if (!["happy", "confused", "party", "sleep"].includes(Ori.mood)) Ori.set(Ori.base()); }
    $("#ori-state").textContent = nh === "ok" ? "ONLINE" : nh === "warn" ? "STRAINED" : "CRITICAL";
    const tl = State.sec ? State.sec.threat.level : "green";
    const lvl = nh === "crit" || tl === "red" ? "red" : nh === "warn" || tl === "amber" ? "amber" : "green";
    $("#ho-cpu").textContent = Math.round(o.cpu); $("#ho-mem").textContent = Math.round(o.mem.pct); $("#ho-temp").textContent = o.temp != null ? Math.round(o.temp) : "--";
    $("#ho-threat").textContent = tl.toUpperCase(); $("#ho-threat").className = "lv-" + tl; $("#ho-host").textContent = o.host.toUpperCase() + " · UP " + shortUp(o.uptime);
    const pill = $("#pill"); pill.className = "pill " + lvl; pill.querySelector("span").textContent = lvl === "green" ? "ONLINE" : lvl === "amber" ? "CAUTION" : "ALERT";
    if (window.ORION3D && ORION3D.holo) ORION3D.holo.set({ cpu: o.cpu, mem: o.mem.pct, level: lvl, hist: h.cpu });
  } catch (e) { if (e.message !== "auth") $("#ori-state").textContent = "LINK LOST"; }
}

function renderAlerts(list) {
  $("#alert-count").textContent = list.length ? list.length + " events" : "";
  $("#alerts").innerHTML = list.length ? list.map(a => `<div class="alert"><span class="ic ${a.level}">${a.level === "good" ? "OK" : a.level === "warning" ? "WARN" : "CRIT"}</span><span>${esc(a.msg)}</span><span class="t">${ago(a.t)}</span></div>`).join("")
    : `<div class="dim" style="padding:6px 0">No events. All quiet on the server front.</div>`;
  for (const a of list) {
    const k = a.key + a.t;
    if (!State.seenAlerts.has(k)) { State.seenAlerts.add(k); if (!State.firstAlerts && a.level !== "good") { Ori.set(a.level === "critical" ? "crit" : "alert"); speak("Alert. " + a.msg.replace("—", "."), true); } }
  }
  State.firstAlerts = false;
}

async function pollServices() {
  const sv = await api("/api/services");
  const up = sv.filter(s => s.active === "active").length;
  $("#svc-count").textContent = `${up}/${sv.length} up`;
  $("#services").innerHTML = sv.map(s => {
    const st = s.active === "active" ? "good" : s.active === "failed" ? "crit" : s.active === "activating" ? "warn" : "off";
    return `<div class="svc"><span class="dot ${st}" title="${esc(s.active)}"></span>
      <div class="nm"><b>${esc(s.name)}</b><small>${esc(s.desc)}</small></div>
      <div class="st">${esc(s.active === "active" ? (s.mem ? fmtB(s.mem) : "running") : s.active)}</div>
      ${s.active === "active"
        ? `<button class="ibtn" data-svc="${esc(s.name)}" data-act="restart" title="Restart">${IC.restart}</button><button class="ibtn" data-svc="${esc(s.name)}" data-act="stop" title="${s.protected ? "Protected: stopping would cut remote access" : "Stop"}" ${s.protected ? "disabled" : ""}>${IC.stop}</button>`
        : `<button class="ibtn" data-svc="${esc(s.name)}" data-act="start" title="Start">${IC.play}</button><button class="ibtn" disabled>${IC.stop}</button>`}
    </div>`;
  }).join("");
  const sel = $("#lunit");
  if (sel.options.length === 1) sv.forEach(s => sel.add(new Option(s.name, s.name)));
}
$("#services").addEventListener("click", async e => {
  const b = e.target.closest("[data-svc]"); if (!b) return;
  const { svc, act } = b.dataset;
  if (act === "stop" && !(await confirmBox("Stop service", `Stop ${svc}?`))) return;
  b.disabled = true; toast(`${act}ing ${svc}…`);
  const r = await post(`/api/services/${svc}/${act}`);
  toast(r.ok ? `${svc}: ${act} done` : `Failed: ${r.msg}`); if (r.ok) Ori.set("happy"); else Ori.set("confused");
  setTimeout(pollServices, 800);
});

async function pollNetwork() {
  const n = await api("/api/network");
  let h = `<div class="sect">Interfaces</div>`;
  h += n.interfaces.filter(i => i.ipv4.length).map(i => `<div class="dev"><span class="dot ${i.up ? "good" : "off"}"></span><span class="nm mono" style="color:var(--ink);font-size:13px">${esc(i.name)}</span><span class="mono">${esc(i.ipv4.join(", "))}</span></div>`).join("");
  h += `<div class="sect">Tailscale ${n.tailscale ? "· " + esc(n.tailscale.dns) : ""}</div>`;
  h += n.peers.length ? n.peers.map(p => `<div class="dev"><span class="dot ${p.online ? "good" : "off"}"></span><span class="nm">${esc(p.name)} <span class="dim">· ${esc(p.os)}</span></span><span class="mono">${esc(p.ip)}</span></div>`).join("") : `<div class="dim">No peers</div>`;
  h += `<div class="sect">Wi-Fi AP clients</div>` + (n.wifi_clients.length ? n.wifi_clients.map(c => `<div class="dev"><span class="dot good"></span><span class="nm mono">${esc(c.ip)}</span><span class="mono">${esc(c.mac)}</span></div>`).join("") : `<div class="dim" style="font-size:13px">None connected</div>`);
  $("#network").innerHTML = h;
  $("#tab-ports").innerHTML = `<table><thead><tr><th>Port</th><th>Process</th><th>Bound to</th></tr></thead><tbody>${n.ports.map(p => `<tr><td>${p.port}</td><td>${esc(p.proc)}</td><td class="cmd">${esc(p.addrs.join(", "))}</td></tr>`).join("")}</tbody></table>`;
}

/* ================= TABS ================= */
let curTab = "processes";
function showTab(t) {
  curTab = t;
  $$(".tab").forEach(b => b.classList.toggle("on", b.dataset.tab === t));
  ["processes", "logs", "ports", "connections", "lexicon", "maintenance"].forEach(x => { $("#tab-" + x).classList.toggle("hidden", x !== t); const c = $("#ctl-" + x); if (c) c.classList.toggle("hidden", x !== t); });
  refreshTab();
}
$$(".tab").forEach(b => b.onclick = () => showTab(b.dataset.tab));
async function refreshTab() {
  if (curTab === "processes") {
    const ps = await api("/api/processes?sort=" + $("#psort").value);
    $("#tab-processes").innerHTML = `<table><thead><tr><th>PID</th><th>Name</th><th>User</th><th>CPU</th><th>Memory</th><th>Command</th><th></th></tr></thead><tbody>${ps.map(p => `<tr><td>${p.pid}</td><td style="color:var(--ink)">${esc(p.name)}</td><td>${esc(p.user)}</td><td>${p.cpu.toFixed(1)}%</td><td>${fmtB(p.rss)}</td><td class="cmd" title="${esc(p.cmd)}">${esc(p.cmd)}</td><td><button class="ibtn" data-kill="${p.pid}" data-name="${esc(p.name)}" title="Terminate">${IC.x}</button></td></tr>`).join("")}</tbody></table>`;
  } else if (curTab === "logs") {
    const r = await api(`/api/logs?n=200&unit=${encodeURIComponent($("#lunit").value)}&p=${$("#lprio").value}`);
    const box = $("#tab-logs"), atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    $("#logs").innerHTML = esc(r.text).split("\n").map(l => /error|fail|fatal|denied/i.test(l) ? `<span class="e">${l}</span>` : /warn/i.test(l) ? `<span class="w">${l}</span>` : l).join("\n");
    if (atBottom || !box._init) { box.scrollTop = box.scrollHeight; box._init = true; }
  } else if (curTab === "lexicon") {
    await renderLexicon();
  } else if (curTab === "connections") {
    await renderConnections();
  } else if (curTab === "maintenance") {
    const u = await api("/api/updates");
    $("#upd-info").innerHTML = u.running ? "Refreshing package lists…" : u.count === 0 ? "Fully up to date." : `<b style="color:var(--warn)">${u.count}</b> upgradable: ${esc(u.list.slice(0, 8).join(", "))}${u.count > 8 ? "…" : ""}<br><span class="dim">Install over SSH: sudo apt upgrade</span>`;
  }
}
$("#psort").onchange = refreshTab; $("#lunit").onchange = refreshTab; $("#lprio").onchange = refreshTab; $("#lrefresh").onclick = refreshTab;
$("#tab-processes").addEventListener("click", async e => {
  const b = e.target.closest("[data-kill]"); if (!b) return;
  if (!(await confirmBox("Terminate process", `Send SIGTERM to ${b.dataset.name} (PID ${b.dataset.kill})?`))) return;
  const r = await post(`/api/processes/${b.dataset.kill}/kill`); toast(r.msg); refreshTab();
});
$$("[data-m]").forEach(b => b.onclick = async () => { b.disabled = true; const r = await post("/api/maintenance/" + b.dataset.m); toast(r.msg); speak(r.msg); b.disabled = false; refreshTab(); });
$$("[data-power]").forEach(b => b.onclick = async () => {
  const p = b.dataset.power;
  if (!(await confirmBox(p === "reboot" ? "Reboot server" : "Shut down server", p === "reboot" ? "The server goes offline for about a minute." : "The server stays off until someone presses the power button."))) return;
  await post("/api/assistant", { text: p === "reboot" ? "reboot server" : "shutdown" });
  handleReply(await post("/api/assistant", { text: "confirm" }));
});


/* ================= ASSISTANT ================= */
const CHIPS = ["Feed the dog", "Status report", "Security report", "Scan network", "Failed logins", "Define serendipity", "Timer 1 minute", "Temperature", "Top processes", "Who's online", "Restart samba", "Check updates", "Show errors", "Tell me a joke", "Help"];
$("#chips").innerHTML = CHIPS.map(c => `<button class="chip">${c}</button>`).join("");
$("#chips").onclick = e => { const b = e.target.closest(".chip"); if (b) ask(b.textContent); };

function logMsg(who, text, ui = {}) {
  const d = document.createElement("div"); d.className = "msg " + who;
  d.innerHTML = (ui.pre ? `<pre>${esc(text)}</pre>` : esc(text)) + `<span class="t">${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>`
    + (ui.interpreted ? `<span class="interp">↳ understood as: ${esc(ui.interpreted)}</span>` : "")
    + (ui.open ? `<span class="interp"><a href="${esc(ui.open)}" target="_blank" rel="noopener">↗ ${esc(ui.open)}</a></span>` : "");
  const log = $("#log"); log.appendChild(d); log.scrollTop = log.scrollHeight;
  while (log.children.length > 60) log.firstChild.remove();
}
async function ask(text) {
  text = text.trim(); if (!text) return;
  logMsg("me", text); Ori.wake(); Ori.set("thinking"); Ori.say("…");
  try { handleReply(await post("/api/assistant", { text })); }
  catch (e) { Ori.set("confused"); Ori.say("I lost the link to the server."); }
}
function handleReply(r) {
  logMsg("ai", r.reply, r.ui || {}); Ori.say(r.ui && r.ui.pre ? (r.ui.speak || "Done.") : r.reply);
  Ori.set(r.mood === "alert" ? "alert" : r.mood === "confused" ? "confused" : r.mood === "happy" ? "happy" : Ori.base(), 3500);
  const ui = r.ui || {};
  if (ui.confirm) Voice.confirmUntil = Date.now() + 25000;
  if (ui.pet) { goView("pet"); if (window.ORION3D && ORION3D.dog) ORION3D.dog.play(ui.pet.anim); renderPet(ui.pet.state); }
  showReplyCard(r.reply);
  if (ui.mute) { $("#opt-speak").checked = false; Voice.quiet(); Voice.resume(); }
  else speak(ui.speak || r.reply);
  if (ui.open) { const w = window.open(ui.open, "_blank", "noopener"); if (!w) toast("Pop-up blocked. Tap the link in the console."); }
  if (ui.go === "/files") setTimeout(() => location.href = "/files", 900);
  if (ui.timer) addTimer(ui.timer.secs, ui.timer.label);
  if (ui.lexicon) { renderLex(ui.lexicon); }
  if (ui.refresh === "lexicon" && curTab === "lexicon") refreshTab();
  if (ui.manual) openManual(ui.manual === true ? null : ui.manual);
  if (ui.tab) { goView("system"); if (ui.sort) $("#psort").value = ui.sort; if (ui.priority !== undefined) { $("#lprio").value = ui.priority; $("#lunit").value = ""; } showTab(ui.tab); $("#p-tabs").scrollIntoView({ behavior: "smooth", block: "nearest" }); }
  if (ui.focus) ({ cpu: () => focusEl("#r-cpu"), mem: () => focusEl("#r-mem"), temp: () => focusEl("#r-temp"), disk: () => focusEl("#r-disk"),
    services: () => focusEl("#p-services"), security: () => focusEl("#p-security"), network: () => focusEl("#p-network"), net: () => focusEl("#c-net") }[ui.focus] || (() => {}))();
  if (ui.refresh === "services") setTimeout(pollServices, 600);
  if (ui.refresh === "security" || ui.focus === "security") setTimeout(() => pollSecurity().catch(() => {}), 500);
  if (ui.effect === "lockdown") { document.body.classList.add("lockdown"); Ori.set("crit"); }
  if (ui.effect === "party") { document.body.classList.add("party"); Ori.set("party", 4000); setTimeout(() => document.body.classList.remove("party"), 4500); }
  if (ui.effect === "shutdown") document.body.classList.add("shutdown");
}
$("#cmdform").onsubmit = e => { e.preventDefault(); ask($("#cmd").value); $("#cmd").value = ""; };

/* ================= VOICE: TTS ================= */
let voice = null, utterance = null;
function pickVoice() {
  const vs = speechSynthesis.getVoices(); if (!vs.length) return;
  const pref = [/Google UK English Male/, /Daniel/, /Microsoft Ryan/, /Microsoft George/, /en-GB/i, /Google US English/, /en[-_]US/i, /^en/i];
  for (const p of pref) { voice = vs.find(v => p.test(v.name) || p.test(v.lang)); if (voice) break; }
}
if ("speechSynthesis" in window) { pickVoice(); speechSynthesis.onvoiceschanged = pickVoice; }
function speak(text, interrupt = true) {
  Ori.say(text);
  if (!$("#opt-speak").checked || !("speechSynthesis" in window)) { Ori.speaking = true; setTimeout(() => Ori.speaking = false, Math.min(4000, text.length*45)); return; }
  if (interrupt) speechSynthesis.cancel();
  const u = utterance = new SpeechSynthesisUtterance(text.replace(/°C/g, " degrees"));
  if (voice) u.voice = voice; u.rate = 1.03; u.pitch = 0.92;
  // Only the newest utterance may reopen the mic. The timer covers browsers that never report the end.
  let guard;
  const done = () => { clearTimeout(guard); if (u !== utterance) return; Ori.speaking = false; Voice.resume(); };
  const watch = ms => { guard = setTimeout(() => speechSynthesis.speaking && u === utterance ? watch(1000) : done(), ms); };
  u.onstart = () => { Ori.speaking = true; };
  u.onend = u.onerror = done;
  Voice.pause();  // before it starts, so the mic never hears the reply
  speechSynthesis.speak(u);
  watch(2000 + text.length * 90);
}

/* ================= VOICE: RECOGNITION ================= */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
// Spellings speech services produce for "Orion".
const WAKE = /\b(orion|o'?ryan|o ryan|orian|orien|oryan|onion|oreo|ryan|ori)\b[\s,.!?]*(.*)$/i;
const LEAD_WAKE = /^((hey|ok|okay) )?(orion|o'?ryan|o ryan|orian|orien|oryan)\b[\s,.!?]*/i;
const YESNO = /^(confirm(ed)?|conform|yes( confirm| please)?|do it|go ahead|proceed|affirmative|cancel|no|abort|never ?mind|stand down)[.!]?$/i;
/* One utterance per recognition session, sent when the session ends. Android Chrome repeats results
   in continuous mode, so the wake word works by restarting the session instead. */
const Voice = {
  rec: null, on: false, wake: false, armed: 0, confirmUntil: 0, speaking: false, heard: "", fails: 0, timer: null,
  init() {
    if (!SR) { $("#vstate").textContent = "NO MIC API"; $("#mic").title = "Voice input needs Chrome, Edge or Safari"; $("#mic").onclick = () => toast("Voice input needs Chrome, Edge or Safari. Typing works everywhere."); return; }
    const r = this.rec = new SR(); r.lang = /^en/i.test(navigator.language) ? navigator.language : "en-US";
    r.continuous = false; r.interimResults = true; r.maxAlternatives = 1;
    r.onstart = () => { this.on = true; this.heard = ""; $("#mic").classList.add("on"); $("#fab").classList.add("on"); $("#vstate").textContent = this.wake ? "LISTENING FOR 'ORION'" : "LISTENING"; };
    r.onresult = e => {
      let fin = "", interim = "";
      for (const res of e.results) res.isFinal ? (fin = res[0].transcript) : (interim += res[0].transcript);
      if (fin) { this.heard = fin; this.fails = 0; }
      $("#heard").textContent = (fin || interim) ? "» " + (fin || interim) : "";
    };
    r.onerror = e => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      if (["not-allowed", "service-not-allowed", "audio-capture"].includes(e.error)) {
        this.wake = false; $("#opt-wake").checked = false;
        toast(e.error === "audio-capture" ? "No microphone found." : "Microphone blocked. Allow mic access for this site.");
      } else if (!this.fails++) toast("Voice: " + e.error);
    };
    r.onend = () => {
      this.on = false; $("#mic").classList.remove("on"); $("#fab").classList.remove("on"); $("#vstate").textContent = this.wake ? "WAKE WORD ARMED" : "MIC IDLE";
      const said = this.heard.trim(); this.heard = "";
      if (said) { setTimeout(() => $("#heard").textContent = "", 2500); this.dispatch(said); }
      if (this.wake) this.schedule(Math.min(8000, 250 * 2 ** this.fails));
    };
    $("#mic").onclick = () => this.toggle();
    $("#opt-wake").onchange = e => { this.wake = e.target.checked; this.fails = 0; if (this.wake) this.start(); else this.stop(); };
    document.addEventListener("keydown", e => { if (e.code === "Space" && !e.repeat && !["INPUT", "SELECT", "TEXTAREA", "BUTTON"].includes(document.activeElement.tagName)) { e.preventDefault(); this.toggle(); } });
  },
  dispatch(said) {
    const now = Date.now(), m = said.match(WAKE);
    if (now < this.confirmUntil) {  // a question is waiting: "confirm" needs no wake word
      const a = (m ? m[2] : said).trim();
      if (YESNO.test(a)) { this.confirmUntil = 0; ask(a.replace(/^(confirmed|conform)/i, "confirm")); return; }
    }
    if (!this.wake) { ask(said.replace(LEAD_WAKE, "") || said); return; }
    if (m && m[2].trim()) { this.armed = 0; ask(m[2]); }
    else if (m) { this.armed = now + 10000; Ori.set("happy"); speak("Yes?"); }
    else if (now < this.armed) { this.armed = 0; ask(said); }
  },
  start() { if (!this.rec || this.on || this.speaking) return; try { this.rec.start(); } catch (_) {} },
  schedule(ms) { clearTimeout(this.timer); this.timer = setTimeout(() => { if (this.wake) this.start(); }, ms); },
  stop() { clearTimeout(this.timer); if (this.rec && this.on) this.rec.stop(); },
  quiet() { utterance = null; this.speaking = false; Ori.speaking = false; if ("speechSynthesis" in window) speechSynthesis.cancel(); },
  toggle() {
    if (!this.rec) return;
    Ori.wake(); this.quiet();
    if (this.wake) this.armed = Date.now() + 10000;  // tapped: the next sentence needs no wake word
    if (this.on && !this.wake) this.stop(); else this.start();
  },
  pause() { this.speaking = true; clearTimeout(this.timer); if (this.rec && this.on) { this.heard = ""; this.rec.abort(); } },
  resume() { this.speaking = false; if (this.wake) this.schedule(300); },
};

/* ================= DEFENSE GRID ================= */
const tsAgo = iso => { const t = Date.parse(iso.replace(" ", "T")); return isNaN(t) ? iso : ago(t/1000) + " ago"; };
async function pollSecurity() {
  const s = await api("/api/security"); State.sec = s;
  const th = s.threat, p = s.posture, ev = s.events, b = s.bans;
  const sh = $("#shield"); sh.className = "shield " + th.level;
  $("#sh-score").textContent = p.score;
  $("#sh-level").textContent = "THREAT " + th.level.toUpperCase();
  $("#sh-reasons").innerHTML = th.reasons.length ? th.reasons.map(esc).join("<br>") : "No threats detected.";
  document.body.classList.toggle("lockdown", !!p.lockdown);
  const lb = $("#lockbtn"); lb.classList.toggle("on", !!p.lockdown); lb.textContent = p.lockdown ? "Lift lockdown" : "Engage lockdown";
  $("#checks").innerHTML = p.checks.map(c => `<div class="chk"><span class="${c.ok ? "ok" : "no"}">${c.ok ? "✓" : "✗"}</span><div>${esc(c.name)}<small>${esc(c.detail)}${!c.ok && c.fix ? " · fix: " + esc(c.fix) : ""}</small></div></div>`).join("");
  $("#iw-failed").textContent = ev.failed; $("#iw-banned").textContent = b.active ? b.banned.length : "OFF";
  $("#iw-bantot").textContent = Object.values(b.jails).reduce((a, j) => a + j.banned_total, 0);
  const banned = new Set(b.banned.map(x => x.ip));
  $("#iw-top").innerHTML = (b.banned.map(x => `<div class="ipr"><span class="tag ban">BANNED</span>${esc(x.ip)}<span class="c">${esc(x.jail)}</span><button class="mini" data-unban="${esc(x.ip)}">Unban</button></div>`).join("")
    + ev.top.filter(t => !banned.has(t.ip)).map(t => `<div class="ipr"><span class="tag">${t.local ? "LOCAL" : "EXTERNAL"}</span>${esc(t.ip)}<span class="c">${t.count} fails</span>${t.local ? "" : `<button class="mini" data-ban="${esc(t.ip)}">Block</button>`}</div>`).join(""))
    || `<div class="dim" style="font-size:13px;padding:4px 0">No hostile activity. fail2ban ${b.active ? "is on guard" : "is OFFLINE"}.</div>`;
  $("#iw-logins").innerHTML = ev.logins.slice(0, 4).map(l => `<div class="ipr"><span class="tag">${esc(l.method)}</span>${esc(l.user)} ← ${esc(l.ip)}<span class="c">${tsAgo(l.t)}</span></div>`).join("") || `<div class="dim" style="font-size:13px">None in 24h</div>`;
  $("#devices").innerHTML = s.devices.map(d => `<div class="dev"><span class="dot ${d.online ? (d.trusted ? "good" : "warn") : "off"}"></span>
    <span class="nm">${esc(d.name || d.ip)} ${d.trusted ? "" : '<span class="tag new">NEW</span>'}<br><span class="dim" style="font-size:11px">${esc(d.vendor)} · ${esc(d.net)}</span></span>
    <span class="mono">${esc(d.mac)}</span>${d.trusted ? "" : `<button class="mini" data-trust="${esc(d.mac)}">Trust</button>`}</div>`).join("") || `<div class="dim">No sweep yet</div>`;
  const f = s.fim, bad = [...f.changed, ...f.removed, ...f.added];
  $("#sc-fim").innerHTML = `<b>File integrity</b>${bad.length ? '<button class="mini" data-sec="fim-accept" data-confirm="Only accept if you made these changes yourself.">Accept changes</button>' : ""}<div class="res">${bad.length ? `<span style="color:var(--crit)">${bad.length} changed:</span> ${esc(bad.slice(0, 3).join(", "))}` : `${f.count} critical files intact · baseline ${ago(f.t)} old`}</div>`;
  const job = (id, label, btn, act, fmt) => { const j = s.jobs[id]; const el = $("#sc-" + id); el.classList.toggle("run", !!(j && j.running));
    el.innerHTML = `<b>${label}</b><button class="mini" data-sec="${act}">${btn}</button><div class="res">${!j ? "Not run yet" : j.running ? "Working… started " + ago(j.start) + " ago" : j.result && j.result.error ? "Error: " + esc(j.result.error) : fmt(j.result) + ` <span class="dim">· ${ago(j.end)} ago</span>`}</div>`; };
  job("portscan", "Port scan · self", "Scan", "portscan", r => `${r.open.length} open: ${esc(r.open.map(p => p.port + " " + p.service).join(", "))}`);
  job("lynis", "Lynis audit", "Run", "lynis", r => `Hardening index <b style="color:${r.index >= 70 ? "var(--good)" : "var(--warn)"}">${r.index}</b>/100 · ${r.warnings.length} warnings · ${r.n_suggestions} suggestions${r.warnings[0] ? "<br>⚠ " + esc(r.warnings[0]) : ""}`);
  job("rootkit", "Rootkit scan", "Scan", "rootkit", r => r.infected.length ? `<span style="color:var(--crit)">${r.infected.length} suspicious:</span> ${esc(r.infected[0])}` : `<span style="color:var(--good)">Clean</span> · no rootkits found`);
  const open = openIssues();
  $("#clearbtn").classList.toggle("hidden", !open.files.length && !open.devs.length);
  $("#sec-updated").textContent = "updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
/* What "Clear issues" can settle: changed files and unknown devices. Failed logins age out by themselves. */
function openIssues() {
  const s = State.sec; if (!s) return { files: [], devs: [] };
  return { files: [...s.fim.changed, ...s.fim.removed, ...s.fim.added], devs: s.devices.filter(d => !d.trusted && d.online) };
}
$("#clearbtn").onclick = () => {
  const { files, devs } = openIssues(), lines = [];
  if (files.length) lines.push("Accept these file changes as yours:", ...files.map(f => "• " + f), "");
  if (devs.length) lines.push("Trust these devices:", ...devs.map(d => `• ${d.ip} · ${d.name || d.vendor} · ${d.mac}`), "");
  lines.push("Confirm only if you recognise everything listed.");
  secAction("clear-issues", { files, macs: devs.map(d => d.mac) }, lines.join("\n"));
};
async function secAction(action, body, confirmMsg) {
  if (confirmMsg && !(await confirmBox("Confirm", confirmMsg))) return;
  const r = await post("/api/security/" + action, body); toast(r.msg); speak(r.msg); Ori.set(r.ok ? "happy" : "confused");
  pollSecurity().catch(() => {}); setTimeout(() => pollSecurity().catch(() => {}), 4000);
}
$("#p-security").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.sec) secAction(b.dataset.sec, {}, b.dataset.confirm);
  else if (b.dataset.unban) secAction("unban", { ip: b.dataset.unban });
  else if (b.dataset.ban) secAction("ban", { ip: b.dataset.ban }, `Block ${b.dataset.ban}?`);
  else if (b.dataset.trust) secAction("trust", { mac: b.dataset.trust });
});
$("#banform").onsubmit = e => { e.preventDefault(); const ip = $("#banip").value.trim(); if (ip) secAction("ban", { ip }, `Block ${ip}?`); $("#banip").value = ""; };
$("#lockbtn").onclick = () => { const on = !(State.sec && State.sec.posture.lockdown);
  secAction(on ? "lockdown-on" : "lockdown-off", {}, on ? "Lockdown closes file sharing and this dashboard to the home LAN and Wi-Fi. SSH and Tailscale stay open." : null); };
async function renderConnections() {
  const cs = await api("/api/security/connections");
  $("#tab-connections").innerHTML = `<table><thead><tr><th>Process</th><th>Direction</th><th>Local port</th><th>Remote</th><th>Scope</th><th></th></tr></thead><tbody>${cs.map(c => `<tr><td style="color:var(--ink)">${esc(c.proc)}</td><td>${c.inbound ? "← inbound" : "→ outbound"}</td><td>${c.lport}</td><td>${esc(c.rip)}:${c.rport}</td><td>${c.local ? "local" : '<span style="color:var(--warn)">internet</span>'}</td><td>${c.local ? "" : `<button class="ibtn" data-cban="${esc(c.rip)}" title="Block this address">${IC.x}</button>`}</td></tr>`).join("")}</tbody></table>`;
}
$("#tab-connections").addEventListener("click", e => { const b = e.target.closest("[data-cban]"); if (b) secAction("ban", { ip: b.dataset.cban }, `Block ${b.dataset.cban}?`); });

/* ================= LEXICON + TIMERS ================= */
function renderLex(d) {
  if (!d || !d.word) return;
  $("#lexres").innerHTML = `<div><span class="hw">${esc(d.word)}</span>${d.ipa ? `<span class="ipa">/${esc(d.ipa)}/</span>` : ""}</div>`
    + (d.user ? `<div style="margin-top:6px"><span class="pos">yours</span>${esc(d.user)}</div>` : "")
    + d.senses.map(s => `<div style="margin-top:6px"><span class="pos">${esc(s.pos)}</span>${esc(s.definition)}${s.examples && s.examples[0] ? `<div class="ex">“${esc(s.examples[0])}”</div>` : ""}${s.synonyms && s.synonyms.length ? `<div class="syn">≈ ${esc(s.synonyms.join(", "))}</div>` : ""}</div>`).join("")
    + (!d.user && !d.senses.length ? `<div class="dim" style="margin-top:6px">Not found offline or online.</div>` : "")
    + `<div class="src">source · ${esc(d.source || "none")}</div>`;
}
async function renderLexicon() {
  const L = await api("/api/lexicon");
  $("#aliases").innerHTML = L.aliases.map(a => `<div class="lrow"><b>${esc(a.phrase)}</b><span>→ ${esc(a.command)}</span><small>${a.uses}×</small><button class="ibtn" data-dela="${esc(a.phrase)}" title="Forget">${IC.x}</button></div>`).join("")
    || `<div class="dim" style="font-size:13px;padding:6px 0">Nothing taught yet. Say "when I say movie time, do flush caches".</div>`;
  $("#mywords").innerHTML = L.words.map(w => `<div class="lrow"><b>${esc(w.word)}</b><span>${esc(w.definition)}</span><button class="ibtn" data-delw="${esc(w.word)}" title="Remove">${IC.x}</button></div>`).join("")
    || `<div class="dim" style="font-size:13px;padding:6px 0">Say "remember that zorp means a server gremlin".</div>`;
  const b = L.stats.built;
  $("#lexstats").textContent = `${b ? b.words.toLocaleString() + " words · " : ""}${L.stats.synsets.toLocaleString()} meanings offline · ${L.stats.cached} online lookups cached · Sources: ${L.stats.attribution}`;
}
$("#lexform").onsubmit = async e => { e.preventDefault(); const w = $("#lexq").value.trim(); if (!w) return; renderLex(await api("/api/lexicon/define?w=" + encodeURIComponent(w))); };
$("#aliasform").onsubmit = async e => { e.preventDefault(); const phrase = $("#al-phrase").value.trim(), command = $("#al-cmd").value.trim(); if (!phrase || !command) return;
  await post("/api/lexicon/alias", { phrase, command }); toast(`Learned: "${phrase}" → ${command}`); $("#al-phrase").value = $("#al-cmd").value = ""; renderLexicon(); };
$("#wordform").onsubmit = async e => { e.preventDefault(); const word = $("#w-word").value.trim(), definition = $("#w-def").value.trim(); if (!word || !definition) return;
  await post("/api/lexicon/word", { word, definition }); toast(`Saved: ${word}`); $("#w-word").value = $("#w-def").value = ""; renderLexicon(); };
$("#tab-lexicon").addEventListener("click", async e => {
  const a = e.target.closest("[data-dela]"), w = e.target.closest("[data-delw]");
  if (a) { await post("/api/lexicon/alias-delete", { phrase: a.dataset.dela }); renderLexicon(); }
  if (w) { await post("/api/lexicon/word-delete", { word: w.dataset.delw }); renderLexicon(); }
});
const Timers = [];
function addTimer(secs, label) {
  const t = { end: Date.now() + secs*1000, label, id: Math.random() }; Timers.push(t); drawTimers();
}
function drawTimers() {
  $("#timers").innerHTML = Timers.map(t => { const left = Math.max(0, Math.round((t.end - Date.now())/1000));
    return `<span class="timer">⏱ ${esc(t.label)} · ${Math.floor(left/60)}:${String(left%60).padStart(2, "0")}<button data-tid="${t.id}" title="Cancel">✕</button></span>`; }).join("");
}
$("#timers").onclick = e => { const b = e.target.closest("[data-tid]"); if (!b) return; const i = Timers.findIndex(t => String(t.id) === b.dataset.tid); if (i >= 0) Timers.splice(i, 1); drawTimers(); };
setInterval(() => {
  if (!Timers.length) return;
  for (let i = Timers.length - 1; i >= 0; i--) if (Date.now() >= Timers[i].end) {
    const t = Timers.splice(i, 1)[0]; Ori.wake(); Ori.set("happy", 5000);
    const msg = `Time's up: ${t.label}.`; logMsg("ai", msg); toast("⏱ " + msg); speak(msg);
    if ("vibrate" in navigator) navigator.vibrate([300, 150, 300]);
  }
  drawTimers();
}, 1000);

/* ================= MOBILE SHELL ================= */
const mq = matchMedia("(max-width: 820px)");
let view = localStorage.getItem("orion-view") || "home";
function setView(v) {
  view = v; localStorage.setItem("orion-view", v);
  document.body.dataset.view = v;
  $$("[data-view]").forEach(el => el.classList.toggle("vis", el.dataset.view.split(" ").includes(v)));
  $$("#bnav button").forEach(b => b.classList.toggle("on", b.dataset.go === v));
  if (mq.matches) window.scrollTo({ top: 0 });
  if (v === "system") refreshTab().catch(() => {});
  if (v === "talk") { const log = $("#log"); log.scrollTop = log.scrollHeight; }
}
function applyMode() { document.body.classList.toggle("m", mq.matches); setView(view); }
mq.addEventListener("change", applyMode);
$$("#bnav button").forEach(b => b.onclick = () => setView(b.dataset.go));
function goView(v) { if (mq.matches && v !== view) setView(v); }
$("#fab").onclick = () => { Voice.toggle(); $("#fab").classList.toggle("on", Voice.on || false); };
let rcTimer;
function showReplyCard(text) {
  if (!mq.matches || view === "talk") return;
  const c = $("#replycard"); $("#rc-text").textContent = text; c.classList.remove("hidden");
  clearTimeout(rcTimer); rcTimer = setTimeout(() => c.classList.add("hidden"), Math.min(12000, 3000 + text.length * 45));
}
$("#replycard").onclick = () => { $("#replycard").classList.add("hidden"); setView("talk"); };

/* ================= PET ================= */
function renderPet(p) {
  if (!p) return; window.__orionPetState = p;
  $("#pet-name").textContent = p.name;
  $("#pet-mood").textContent = p.mood.toUpperCase();
  for (const k of ["hunger", "happiness", "energy"]) { const b = $("#pb-" + k); b.style.width = p[k] + "%"; b.style.background = p[k] < 25 ? "var(--crit)" : p[k] < 50 ? "var(--warn)" : "var(--good)"; }
  $("#pet-msg").textContent = p.last || "";
  const pl = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  $("#pet-stats").textContent = `Day ${p.age_days + 1} · ${pl(p.meals, "meal")} · ${pl(p.pets, "pet")} · ${pl(p.games, "game")} · ${pl(p.walks, "walk")}`;
  const sb = $("#pb-sleep"); sb.dataset.pet = p.asleep ? "wake" : "sleep"; sb.innerHTML = p.asleep ? "☀️<span>Wake</span>" : "🌙<span>Sleep</span>";
  if (window.ORION3D && ORION3D.dog) ORION3D.dog.setState({ mood: p.mood });
}
async function pollPet() { renderPet(await api("/api/pet")); }
window.orionPet = async (action, arg) => {
  const r = await post("/api/pet/" + action, arg ? { arg } : {});
  if (window.ORION3D && ORION3D.dog) ORION3D.dog.play(r.anim);
  renderPet(r.pet); $("#pet-msg").textContent = r.msg;
  if (action !== "pet" || Math.random() < 0.35) speak(r.msg);
  Ori.set(r.ok ? "happy" : "idle");
};
$("#petbtns").onclick = e => { const b = e.target.closest("[data-pet]"); if (b) orionPet(b.dataset.pet); };
$("#pet-rename").onclick = () => { const n = prompt("New name for your dog:", window.__orionPetState ? __orionPetState.name : "Byte"); if (n && n.trim()) orionPet("rename", n.trim()); };
window.addEventListener("orion3d-ready", () => { if (window.__orionPetState && ORION3D.dog) ORION3D.dog.setState({ mood: __orionPetState.mood }); });

/* ================= MANUAL ================= */
let manualLoaded = false;
async function openManual(section) {
  const m = $("#manual"); m.classList.remove("hidden"); document.body.style.overflow = "hidden";
  if (!manualLoaded) {
    const html = await (await fetch("/static/manual.html", { cache: "no-cache" })).text();
    $("#mn-content").innerHTML = html + '<div class="mn-empty hidden" id="mn-empty">Nothing matches. Try another word.</div>';
    $$("#mn-content section").forEach(s => { s.dataset.orig = s.innerHTML; });
    $("#mn-toc").innerHTML = $$("#mn-content section").map(s => `<a href="#${s.id}" data-s="${s.id}">${esc(s.querySelector("h2").textContent.replace(/^\d+\s*·\s*/, ""))}</a>`).join("");
    manualLoaded = true;
  }
  if (section) { const el = document.getElementById(section) || $$("#mn-content section").find(s => s.dataset.k.includes(section)); if (el) setTimeout(() => el.scrollIntoView({ block: "start" }), 50); }
}
function closeManual() { $("#manual").classList.add("hidden"); document.body.style.overflow = ""; }
$("#helpbtn").onclick = () => openManual();
$("#mn-close").onclick = closeManual;
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#manual").classList.contains("hidden")) closeManual(); });
$("#mn-toc").addEventListener("click", e => { const a = e.target.closest("a"); if (!a) return; e.preventDefault(); const el = document.getElementById(a.dataset.s); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); });
$("#mn-content").addEventListener("click", e => {
  const t = e.target.closest("button.try");
  if (t) { closeManual(); goView("talk"); ask(t.textContent.trim()); return; }
  const a = e.target.closest('a[href^="#m-"]');
  if (a) { e.preventDefault(); const el = document.querySelector(a.getAttribute("href")); if (el) el.scrollIntoView({ behavior: "smooth" }); }
});
$("#mn-search").addEventListener("input", e => {
  const q = e.target.value.trim().toLowerCase(); let shown = 0;
  $$("#mn-content section").forEach(s => {
    s.innerHTML = s.dataset.orig;
    const hit = !q || s.textContent.toLowerCase().includes(q) || s.dataset.k.includes(q);
    s.classList.toggle("hidden", !hit); if (hit) shown++;
    $(`#mn-toc a[data-s="${s.id}"]`).classList.toggle("hidden", !hit);
    if (q && hit && q.length > 1) {
      const w = document.createTreeWalker(s, NodeFilter.SHOW_TEXT), nodes = []; while (w.nextNode()) nodes.push(w.currentNode);
      nodes.forEach(n => { const i = n.data.toLowerCase().indexOf(q); if (i < 0 || n.parentElement.closest("button")) return;
        const mark = document.createElement("mark"); const mid = n.splitText(i); mid.splitText(q.length); mark.textContent = mid.data; mid.replaceWith(mark); });
    }
  });
  $("#mn-empty").classList.toggle("hidden", shown > 0);
});
const mnObs = new IntersectionObserver(es => es.forEach(en => { if (en.isIntersecting) $$("#mn-toc a").forEach(a => a.classList.toggle("on", a.dataset.s === en.target.id)); }), { root: $("#mn-content"), rootMargin: "0px 0px -70% 0px" });
new MutationObserver(() => $$("#mn-content section").forEach(s => mnObs.observe(s))).observe($("#mn-content"), { childList: true });

/* ================= LOGS LINK ================= */
function openLogs() {
  setView("system"); $("#lunit").value = ""; $("#lprio").value = "";
  $("#tab-logs")._init = false; showTab("logs"); $("#p-tabs").scrollIntoView({ block: "start" });
}
$("#logslink").onclick = e => { e.preventDefault(); history.replaceState(null, "", "#logs"); openLogs(); };
window.addEventListener("hashchange", () => { if (location.hash === "#logs") openLogs(); });

/* ================= BOOT ================= */
function clock() { $("#clock span").textContent = new Date().toLocaleTimeString([], { hour12: false }); }
async function boot() {
  const lines = ["ORION KERNEL v1.0 ................ OK", "Linking telemetry bus ............. OK", "Calibrating core reactors ......... OK",
    "Handshake: systemd, journald ...... OK", "Scanning tailnet ................... OK", "Arming defense grid ................ OK", "Loading lexicon (127k words) ....... OK", "Rendering holo-core + companion .... OK", "Waking companion unit ORI .......... OK", "", "> ALL SYSTEMS ONLINE"];
  const pre = $("#bootlog");
  for (const l of lines) { pre.textContent += l + "\n"; await new Promise(r => setTimeout(r, 140)); }
  await new Promise(r => setTimeout(r, 350));
  $("#boot").classList.add("done"); setTimeout(() => $("#boot").remove(), 900);
}
(async function init() {
  buildReactors(); Ori.init(); Voice.init(); applyMode();
  chLoad = new Chart($("#c-load"), { max: 100, fmt: v => Math.round(v) + "%", names: ["CPU", "Memory"] });
  chNet = new Chart($("#c-net"), { fmt: v => fmtB(v) + "/s", names: ["Down", "Up"] });
  clock(); setInterval(clock, 1000);
  const bp = boot();
  await Promise.all([pollOverview(), pollServices().catch(() => {}), pollNetwork().catch(() => {}), refreshTab().catch(() => {}), pollSecurity().catch(() => {}), pollPet().catch(() => {})]);
  setInterval(() => pollPet().catch(() => {}), 20000);
  setInterval(() => pollSecurity().catch(() => {}), 20000);
  setInterval(pollOverview, 1500); setInterval(() => pollServices().catch(() => {}), 6000);
  setInterval(() => pollNetwork().catch(() => {}), 15000); setInterval(() => { if (!["maintenance", "lexicon"].includes(curTab)) refreshTab().catch(() => {}); }, 4000);
  await bp;
  if (location.hash === "#logs") openLogs();
  const r = await post("/api/assistant", { text: "hello" });
  logMsg("ai", r.reply); Ori.say(r.reply); Ori.set("happy");
  logMsg("ai", "Tip: tap the mic or press Space, then speak. Turn on the wake word to just say \"Orion, …\". Voices need one tap on the page first.");
})();
