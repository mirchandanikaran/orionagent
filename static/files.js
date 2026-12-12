/* ORION Vault. Names come from the share, so they are only ever set as text, never as HTML. */
"use strict";
const $ = s => document.querySelector(s);
const size = n => { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return (i ? n.toFixed(1) : n) + " " + u[i]; };
const join = (a, b) => a ? a + "/" + b : b;
const enc = encodeURIComponent;
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

let path = decodeURIComponent(location.hash.slice(1));
let dir = { path: "", items: [] };
const picked = new Set();
let view = localStorage.getItem("orion-files-view") || "grid";

/* ---------- icons: fixed strings, safe as HTML */
const svg = d => `<svg viewBox="0 0 24 24">${d}</svg>`;
const SHEET = '<path d="M6 2h8l5 5v15H6z"/><path d="M14 2v5h5" fill="none"/>';
const TYPES = [
  ["image", "#f472b6", /\.(jpe?g|png|gif|webp|bmp|heic|svg|tiff?)$/i, '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="M4 18l5.5-5.5 4 4 2.5-2.5 4 4" fill="none"/>'],
  ["video", "#fb7185", /\.(mp4|mkv|avi|mov|webm|m4v|flv|wmv)$/i, '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10 9l5 3-5 3z"/>'],
  ["audio", "#fbbf24", /\.(mp3|flac|wav|m4a|aac|ogg|opus)$/i, '<path d="M9 18V5l11-2v13" fill="none"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>'],
  ["archive", "#a78bfa", /\.(zip|rar|7z|tar|gz|bz2|xz|zst)$/i, '<path d="M4 7l8-4 8 4v10l-8 4-8-4z"/><path d="M4 7l8 4 8-4M12 11v10" fill="none"/>'],
  ["disc", "#34d399", /\.(iso|img|dmg|vhdx?|vmdk|qcow2)$/i, '<circle cx="12" cy="12" r="9.5"/><circle cx="12" cy="12" r="2.6"/><path d="M12 5.5a6.5 6.5 0 0 1 6.5 6.5" fill="none"/>'],
  ["document", "#60a5fa", /\.(pdf|docx?|xlsx?|pptx?|odt|ods|txt|md|rtf|csv|epub)$/i, SHEET + '<path d="M9 12h7M9 15.5h7M9 19h4" fill="none"/>'],
  ["code", "#2dd4bf", /\.(py|js|ts|sh|c|cpp|h|java|go|rs|php|html|css|json|xml|ya?ml|conf|ini|log)$/i, SHEET + '<path d="M10 12l-2.5 3 2.5 3M14 12l2.5 3-2.5 3" fill="none"/>'],
  ["program", "#fb923c", /\.(exe|msi|apk|deb|bin|run|appimage|dll)$/i, '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" fill="none"/><rect x="10" y="10" width="4" height="4"/>'],
];
const FOLDER = ["folder", "#22d3ee", null, '<path d="M2.5 6a2 2 0 0 1 2-2h5l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2z"/><path d="M2.5 10h19" fill="none"/>'];
const OTHER = ["file", "#94a3b8", null, SHEET];
const kind = it => it.dir ? FOLDER : TYPES.find(t => t[2].test(it.name)) || OTHER;
const ACT = {
  download: '<path d="M12 3v12M7 11l5 5 5-5M4 21h16"/>',
  rename: '<path d="M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4"/>',
  delete: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/>',
};

/* ---------- basics */
let toastTimer;
function say(text, bad) {
  if (!text) return;
  const t = $("#toast"); t.textContent = text; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = "", bad ? 5000 : 2800);
}
function show(authed) {
  $("#login").classList.toggle("hidden", authed);
  $("#browser").classList.toggle("hidden", !authed);
  $("#logout").classList.toggle("hidden", !authed);
  if (!authed) {
    $("#grid").textContent = ""; dir = { path: "", items: [] }; picked.clear(); bar();
    if ($("#dlg").open) $("#dlg").close();
    $("#login").classList.remove("open"); $("#vtitle").textContent = "Access restricted"; $("#pw").focus();
  }
}
async function call(url, body) {
  let r;
  try { r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Orion": "1" }, body: JSON.stringify(body) }); }
  catch (_) { return { ok: false, msg: "Lost the link to the server." }; }
  const j = await r.json().catch(() => ({ msg: "The server refused that (" + r.status + ")." }));
  if (r.status === 401 && !url.endsWith("/login")) show(false);
  return { ...j, ok: r.ok, status: r.status };
}
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
function go(p) { if (p === path) return load(); location.hash = enc(p); }

/* ---------- dialog in place of the browser's prompt/confirm */
function ask(title, body, value, danger) {
  const d = $("#dlg"), i = $("#d-input");
  $("#d-title").textContent = title; $("#d-body").textContent = body || "";
  i.classList.toggle("hidden", value === null); i.value = value || "";
  d.classList.toggle("danger", !!danger); $("#d-yes").textContent = danger ? "Delete" : "OK";
  d.returnValue = ""; d.showModal();
  if (value !== null) { i.focus(); i.select(); }
  return new Promise(res => d.addEventListener("close", () => res(d.returnValue === "yes" ? (value === null ? true : i.value) : null), { once: true }));
}

/* ---------- downloads */
let starting = 0;  // the reply is an attachment, so the page stays: no "leave site?" question
async function download(url) {
  const s = await call("/api/files/session");  // signed out meanwhile? show the lock, not an error page
  if (!s.ok) return say(s.msg, true);
  if (!s.authed) return show(false);
  // A plain navigation, not <a download>: that one is dropped under ORION's self-signed certificate.
  starting = Date.now(); location.assign(url);
  say("Download started");
}
const fileUrl = name => "/api/files/download?path=" + enc(join(dir.path, name));
const zipUrl = names => "/api/files/zip?path=" + enc(dir.path) + names.map(n => "&n=" + enc(n)).join("");
const urlFor = it => it.dir ? zipUrl([it.name]) : fileUrl(it.name);

/* ---------- listing */
async function load() {
  const r = await call("/api/files/list?path=" + enc(path));
  if (!r.ok) { say(r.msg, true); if (path && r.status !== 401) location.hash = ""; return; }
  if (r.path !== dir.path) { picked.clear(); $("#q").value = ""; }
  dir = r;
  for (const n of [...picked]) if (!r.items.some(i => i.name === n)) picked.delete(n);
  show(true); hud(); crumbs(); render(true);
}
function hud() {
  const used = 1 - dir.free / dir.total;
  $("#arc").style.strokeDashoffset = 314.2 * (1 - used);
  $("#pct").textContent = Math.round(used * 100) + "%";
  $("#s-free").textContent = size(dir.free);
  $("#s-count").textContent = dir.items.length;
  $("#s-size").textContent = size(dir.items.reduce((a, i) => a + (i.dir ? 0 : i.size), 0));
}
function crumbs() {
  const c = $("#crumbs"); c.textContent = "";
  const top = el("a", "", "⬢ " + dir.root); top.href = "#"; c.append(top);
  let acc = "";
  for (const part of dir.path ? dir.path.split("/") : []) { acc = join(acc, part); const a = el("a", "", part); a.href = "#" + enc(acc); c.append(a); }
}
function shown() {
  const q = $("#q").value.trim().toLowerCase(), by = $("#sort").value;
  const cmp = { name: (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }), new: (a, b) => b.t - a.t, size: (a, b) => b.size - a.size }[by];
  return dir.items.filter(i => i.name.toLowerCase().includes(q)).sort((a, b) => (b.dir - a.dir) || cmp(a, b));
}
function actButton(name, label, fn, cls) {
  const b = el("button", "act " + (cls || "")); b.type = "button"; b.title = label; b.setAttribute("aria-label", label);
  b.innerHTML = svg(ACT[name]); b.onclick = fn; return b;
}
function card(it, i, animate) {
  const [type, colour, , art] = kind(it);
  const c = el("article", "card" + (picked.has(it.name) ? " on" : ""));
  c.style.setProperty("--c", colour);
  if (animate) c.style.setProperty("--d", Math.min(i, 24) * 0.028 + "s"); else c.style.animation = "none";

  const pick = el("label", "pick"), box = el("input"); box.type = "checkbox"; box.checked = picked.has(it.name);
  box.setAttribute("aria-label", "Select " + it.name);
  box.onchange = () => { box.checked ? picked.add(it.name) : picked.delete(it.name); c.classList.toggle("on", box.checked); bar(); };
  pick.append(box);

  const open = el("a", "open"); open.href = it.dir ? "#" + enc(join(dir.path, it.name)) : fileUrl(it.name); open.title = it.name;
  if (!it.dir) open.onclick = e => { e.preventDefault(); download(fileUrl(it.name)); };
  const ico = el("span", "ico"); ico.innerHTML = svg(art);
  const txt = el("span", "txt");
  txt.append(el("span", "name", it.name), el("span", "meta", (it.dir ? "FOLDER" : size(it.size)) + " · " + new Date(it.t * 1000).toLocaleDateString()));
  open.append(ico, txt);

  const acts = el("div", "acts");
  acts.append(
    actButton("download", it.dir ? "Download folder as zip" : "Download", () => download(urlFor(it))),
    actButton("rename", "Rename", () => rename(it)),
    actButton("delete", "Delete", () => remove(it), "del"));
  c.append(pick, open, acts);

  if (!still && matchMedia("(hover: hover)").matches) {
    c.onpointermove = e => { if (view !== "grid") return; const r = c.getBoundingClientRect();
      c.style.setProperty("--ry", ((e.clientX - r.left) / r.width - .5) * 10 + "deg"); c.style.setProperty("--rx", (.5 - (e.clientY - r.top) / r.height) * 10 + "deg"); };
    c.onpointerleave = () => { c.style.removeProperty("--rx"); c.style.removeProperty("--ry"); };
  }
  return c;
}
function render(animate) {
  const g = $("#grid"), items = shown();
  g.className = view === "list" ? "list" : "";
  $("#view").textContent = view === "list" ? "▦ Grid" : "☰ List";
  g.textContent = "";
  items.forEach((it, i) => { try { g.append(card(it, i, animate)); } catch (e) { if (!(e instanceof URIError)) throw e; } });  // unreadable name encoding
  $("#empty").classList.toggle("hidden", items.length > 0);
  $("#empty").textContent = dir.items.length ? "Nothing matches that filter" : "Empty sector · drop files here";
  bar();
}
function bar() {
  const items = dir.items.filter(i => picked.has(i.name));
  $("#selbar").classList.toggle("hidden", !items.length);
  const bytes = items.reduce((a, i) => a + (i.dir ? 0 : i.size), 0);
  $("#selinfo").textContent = `${items.length} selected${items.some(i => i.dir) ? "" : " · " + size(bytes)}`;
}

/* ---------- actions */
async function act(url, body) { const r = await call(url, body); say(r.msg, !r.ok); if (r.ok) load(); }
async function rename(it) {
  const full = join(dir.path, it.name);
  const n = await ask("Rename", it.name, it.name);
  if (n && n !== it.name) act("/api/files/rename", { path: full, name: n });
}
async function remove(it) {
  const full = join(dir.path, it.name);
  if (await ask("Delete " + (it.dir ? "folder" : "file"), `${it.name}${it.dir ? " and everything inside it" : ""} will be gone for good.`, null, true)) act("/api/files/delete", { path: full });
}
$("#mkdir").onclick = async () => { const here = dir.path, n = await ask("New folder", "", ""); if (n) act("/api/files/mkdir", { path: here, name: n }); };
$("#q").oninput = () => render(false);
$("#sort").onchange = () => render(true);
$("#view").onclick = () => { view = view === "list" ? "grid" : "list"; localStorage.setItem("orion-files-view", view); render(true); };
$("#selall").onclick = () => { const items = shown(), all = items.every(i => picked.has(i.name)); items.forEach(i => all ? picked.delete(i.name) : picked.add(i.name)); render(false); };
$("#selclear").onclick = () => { picked.clear(); render(false); };
$("#zipall").onclick = () => dir.items.length ? download(zipUrl([])) : say("This folder is empty", true);
$("#seldl").onclick = () => {
  const items = dir.items.filter(i => picked.has(i.name));
  if (items.length === 1) return download(urlFor(items[0]));
  const url = zipUrl(items.map(i => i.name));
  if (items.length === dir.items.length) return download(zipUrl([]));
  if (url.length > 30000) return say("Too many picked at once. Use Select all, or download the folder.", true);
  download(url);
};

/* ---------- upload: button or drag and drop, one file at a time */
function send(file, where, label) {
  return new Promise(done => {
    const x = new XMLHttpRequest(), t0 = Date.now();
    x.open("POST", `/api/files/upload?path=${enc(where)}&name=${enc(file.name)}`);
    x.setRequestHeader("X-Orion", "1"); x.setRequestHeader("Content-Type", "application/octet-stream");
    $("#upname").textContent = label + file.name; $("#upbar").style.width = "0"; $("#upinfo").textContent = "Starting…";
    x.upload.onprogress = e => { if (!e.lengthComputable) return; const p = e.loaded / e.total;
      $("#upbar").style.width = p * 100 + "%";
      $("#upinfo").textContent = `${Math.round(p * 100)}% · ${size(e.loaded)} of ${size(e.total)} · ${size(Math.round(e.loaded / Math.max(.5, (Date.now() - t0) / 1000)))}/s`; };
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (_) {} if (x.status === 401) show(false); done({ ok: x.status === 200, msg: j.msg || "Upload failed (" + x.status + ")." }); };
    x.onerror = () => done({ ok: false, msg: "Upload failed: connection lost." });
    x.send(file);
  });
}
let busy = false;
async function upload(files) {
  if (!files.length) return;
  if (busy) return say("Wait for the current upload to finish", true);
  busy = true; const where = dir.path; $("#dock").classList.remove("hidden");
  let n = 0, r;
  for (const f of files) { r = await send(f, where, files.length > 1 ? `${n + 1}/${files.length} · ` : ""); if (!r.ok) break; n++; }
  busy = false; $("#dock").classList.add("hidden");
  say(!r.ok ? r.msg : n > 1 ? `Uploaded ${n} files` : r.msg, !r.ok);
  if (!$("#browser").classList.contains("hidden")) load();
}
$("#up").onchange = e => { upload([...e.target.files]); e.target.value = ""; };
window.addEventListener("beforeunload", e => { if (busy && Date.now() - starting > 1000) e.preventDefault(); });
const dragsFiles = e => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
let depth = 0;
addEventListener("dragenter", e => { if (dragsFiles(e) && !$("#browser").classList.contains("hidden")) { depth++; $("#drop").classList.remove("hidden"); } });
addEventListener("dragleave", e => { if (dragsFiles(e) && --depth <= 0) { depth = 0; $("#drop").classList.add("hidden"); } });
addEventListener("dragover", e => { if (dragsFiles(e)) e.preventDefault(); });
addEventListener("drop", e => {
  if (!dragsFiles(e)) return;
  e.preventDefault(); depth = 0; $("#drop").classList.add("hidden");
  if ($("#browser").classList.contains("hidden")) return;
  const items = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry());
  if (items.some(i => i && i.isDirectory)) return say("Folders can't be dropped. Drop the files inside, or zip the folder.", true);
  upload([...e.dataTransfer.files]);
});

/* ---------- sign in */
$("#login").onsubmit = async e => {
  e.preventDefault();
  const f = $("#login"), r = await call("/api/files/login", { password: $("#pw").value });
  $("#pw").value = ""; $("#lmsg").textContent = r.ok ? "" : r.msg;
  f.classList.remove("bad");
  if (!r.ok) { void f.offsetWidth; f.classList.add("bad"); return; }
  f.classList.add("open"); $("#vtitle").textContent = "Access granted";
  await new Promise(res => setTimeout(res, still ? 0 : 900));
  load();
};
$("#logout").onclick = async () => { await call("/api/files/logout", {}); show(false); };
addEventListener("hashchange", () => { path = decodeURIComponent(location.hash.slice(1)); if (!$("#browser").classList.contains("hidden")) load(); });

/* ---------- background: stars over a moving floor grid */
(function background() {
  const c = $("#bg"), x = c.getContext("2d");
  let W, H, stars = [], last = 0;
  function fit() {
    W = c.width = innerWidth; H = c.height = innerHeight;
    stars = Array.from({ length: Math.min(90, W / 12) }, () => ({ x: Math.random() * W, y: Math.random() * H, z: .2 + Math.random() * .8 }));
    draw(0);
  }
  function draw(t) {
    x.clearRect(0, 0, W, H);
    for (const s of stars) { x.globalAlpha = s.z * .7; x.fillStyle = s.z > .75 ? "#a78bfa" : "#22d3ee"; x.fillRect(s.x, (s.y + t * s.z * .008) % H, s.z * 2, s.z * 2); }
    const top = H * .68, mid = W / 2; x.lineWidth = 1; x.strokeStyle = "#22d3ee";
    x.globalAlpha = .09; x.beginPath();
    for (let i = -14; i <= 14; i++) { x.moveTo(mid + i * 22, top); x.lineTo(mid + i * W / 7, H); }
    x.stroke();
    for (let i = 0; i < 10; i++) { const k = ((i + t / 1400) % 10) / 10, y = top + (H - top) * k * k; x.globalAlpha = .03 + k * .13; x.beginPath(); x.moveTo(0, y); x.lineTo(W, y); x.stroke(); }
    x.globalAlpha = 1;
  }
  function loop(t) { if (t - last > 40) { draw(t); last = t; } requestAnimationFrame(loop); }  // 25 fps is plenty
  addEventListener("resize", fit); fit(); if (!still) requestAnimationFrame(loop);
})();

(async () => {
  const s = await call("/api/files/session");
  if (s.authed) return load();
  show(false);
  if (!s.ok) $("#lmsg").textContent = s.msg;
  else if (!s.ready) $("#lmsg").textContent = "Root has no password yet, so nobody can sign in. On the server, run: sudo passwd root";
})();
