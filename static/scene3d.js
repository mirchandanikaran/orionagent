/* ORION 3D: holographic reactor core + Byte the virtual dog. three.js r187, served locally. */
import * as THREE from "three";

const COLORS = { green: new THREE.Color(0x22d3ee), amber: new THREE.Color(0xfbbf24), red: new THREE.Color(0xf87171) };
const visible = new WeakMap();
const io = new IntersectionObserver(es => es.forEach(e => visible.set(e.target, e.isIntersecting)));

function stage(canvas, fov, camPos, target) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(fov, 1, 0.1, 100);
  camera.position.copy(camPos); camera.lookAt(target);
  const fit = () => { const w = canvas.clientWidth, h = canvas.clientHeight; if (!w || !h) return; renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); };
  new ResizeObserver(fit).observe(canvas); fit(); io.observe(canvas);
  return { renderer, scene, camera, canvas, isOn: () => visible.get(canvas) !== false && !document.hidden && canvas.clientWidth > 0 };
}

function glowTexture(inner = "rgba(255,255,255,1)", outer = "rgba(255,255,255,0)") {
  const c = document.createElement("canvas"); c.width = c.height = 128; const g = c.getContext("2d");
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64); grd.addColorStop(0, inner); grd.addColorStop(1, outer);
  g.fillStyle = grd; g.fillRect(0, 0, 128, 128); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}
function textSprite(text, color = "#ffffff", px = 64) {
  const c = document.createElement("canvas"); c.width = 256; c.height = 128; const g = c.getContext("2d");
  g.font = `700 ${px}px system-ui, sans-serif`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = color;
  g.shadowColor = color; g.shadowBlur = 16; g.fillText(text, 128, 64);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, transparent: true, depthWrite: false })); s.scale.set(0.6, 0.3, 1); return s;
}
function dragRotate(canvas, onDrag, onTap) {
  let down = null, moved = 0;
  canvas.addEventListener("pointerdown", e => { down = { x: e.clientX, y: e.clientY }; moved = 0; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener("pointermove", e => { if (!down) return; const dx = e.clientX - down.x, dy = e.clientY - down.y; moved += Math.abs(dx) + Math.abs(dy); down = { x: e.clientX, y: e.clientY }; onDrag(dx, dy); });
  canvas.addEventListener("pointerup", e => { if (down && moved < 8 && onTap) onTap(e); down = null; });
  canvas.addEventListener("pointercancel", () => { down = null; });
}

/* =========================================================== HOLO CORE */
function holoCore(canvas) {
  const S = stage(canvas, 40, new THREE.Vector3(0, 0.9, 7.2), new THREE.Vector3(0, 0, 0));
  const root = new THREE.Group(); S.scene.add(root);
  const col = COLORS.green.clone();
  const mats = [];
  const M = (opts) => { const m = new THREE.MeshBasicMaterial({ color: col, transparent: true, ...opts }); mats.push(m); return m; };

  const shell = new THREE.Mesh(new THREE.IcosahedronGeometry(1.15, 1), M({ wireframe: true, opacity: 0.55 })); root.add(shell);
  const shell2 = new THREE.Mesh(new THREE.IcosahedronGeometry(0.85, 0), M({ wireframe: true, opacity: 0.35 })); root.add(shell2);
  const core = new THREE.Mesh(new THREE.SphereGeometry(0.42, 32, 16), new THREE.MeshBasicMaterial({ color: 0xecfeff })); root.add(core);
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTexture("rgba(34,211,238,0.9)", "rgba(34,211,238,0)"), color: col, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
  glow.scale.set(3.2, 3.2, 1); root.add(glow);

  const rings = [];
  [[1.7, 0.35, 0.2], [2.05, -0.5, 0.9], [2.4, 1.2, -0.4]].forEach(([r, tx, tz], i) => {
    const g = new THREE.Group(); g.rotation.set(tx, 0, tz);
    g.add(new THREE.Mesh(new THREE.TorusGeometry(r, 0.012, 6, 160), M({ opacity: 0.7 })));
    const sat = new THREE.Mesh(new THREE.SphereGeometry(0.06, 12, 8), new THREE.MeshBasicMaterial({ color: 0xffffff }));
    sat.position.x = r; g.add(sat); root.add(g); rings.push({ g, speed: 0.4 + i * 0.25 });
  });

  const BARS = 64, bars = new THREE.Group(); root.add(bars);
  const barGeo = new THREE.BoxGeometry(0.05, 1, 0.05); barGeo.translate(0, 0.5, 0);
  for (let i = 0; i < BARS; i++) { const a = (i / BARS) * Math.PI * 2; const b = new THREE.Mesh(barGeo, M({ opacity: 0.8 })); b.position.set(Math.cos(a) * 2.9, -1.35, Math.sin(a) * 2.9); b.scale.y = 0.05; bars.add(b); }

  const grid = new THREE.PolarGridHelper(3.4, 16, 6, 96, 0x0e7490, 0x0e7490); grid.position.y = -1.36; grid.material.transparent = true; grid.material.opacity = 0.35; root.add(grid);

  const N = 700, pos = new Float32Array(N * 3);
  for (let i = 0; i < N; i++) { const r = 3.2 + Math.random() * 3.5, th = Math.random() * Math.PI * 2, ph = Math.acos(2 * Math.random() - 1);
    pos.set([r * Math.sin(ph) * Math.cos(th), r * Math.cos(ph) * 0.6, r * Math.sin(ph) * Math.sin(th)], i * 3); }
  const pg = new THREE.BufferGeometry(); pg.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const dust = new THREE.Points(pg, new THREE.PointsMaterial({ color: col, size: 0.035, transparent: true, opacity: 0.7, blending: THREE.AdditiveBlending, depthWrite: false })); S.scene.add(dust); mats.push(dust.material);

  let data = { cpu: 0, mem: 0, level: "green", hist: [] }, target = COLORS.green, yaw = 0, pitch = 0.15, vyaw = 0;
  dragRotate(canvas, (dx, dy) => { vyaw = dx * 0.005; yaw += dx * 0.01; pitch = Math.max(-0.6, Math.min(0.8, pitch + dy * 0.006)); });
  const clock = new THREE.Timer();
  (function loop() {
    requestAnimationFrame(loop);
    clock.update(); const dt = Math.min(clock.getDelta(), 0.05), t = clock.getElapsed();
    if (!S.isOn()) return;
    const k = 0.25 + (data.cpu / 100) * 2.2;
    col.lerp(target, 0.05); mats.forEach(m => m.color.copy(col)); glow.material.color.copy(col);
    shell.rotation.y += dt * k * 0.6; shell.rotation.x += dt * k * 0.25;
    shell2.rotation.y -= dt * k * 0.9; shell2.rotation.z += dt * k * 0.3;
    const pulse = 1 + Math.sin(t * (2.5 + data.cpu / 25)) * 0.07;
    core.scale.setScalar(0.85 + data.mem / 250 + (pulse - 1)); glow.scale.setScalar(2.6 + data.mem / 60 + (pulse - 1) * 4);
    rings.forEach(r => (r.g.rotation.y += dt * r.speed * k));
    const h = data.hist; bars.children.forEach((b, i) => { const v = h.length ? h[Math.floor((i / BARS) * h.length)] || 0 : 0; b.scale.y += ((0.05 + v / 100 * 1.4) - b.scale.y) * 0.1; });
    bars.rotation.y += dt * 0.1; dust.rotation.y += dt * 0.03;
    vyaw *= 0.95; yaw += vyaw;
    root.rotation.set(pitch, yaw + t * 0.08, 0);
    S.renderer.render(S.scene, S.camera);
  })();
  return { set(d) { data = { ...data, ...d }; target = COLORS[d.level] || COLORS.green; } };
}

/* =========================================================== DOG */
function dog(canvas) {
  const S = stage(canvas, 34, new THREE.Vector3(0, 1.7, 4.6), new THREE.Vector3(0, 0.55, 0));
  S.scene.add(new THREE.HemisphereLight(0xdff7ff, 0x0b1a24, 1.25));
  const key = new THREE.DirectionalLight(0xffffff, 1.6); key.position.set(2.5, 4, 3); S.scene.add(key);
  const rim = new THREE.DirectionalLight(0x22d3ee, 1.4); rim.position.set(-3, 2, -3); S.scene.add(rim);

  const world = new THREE.Group(); S.scene.add(world);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(2.4, 64), new THREE.MeshBasicMaterial({ color: 0x06202d, transparent: true, opacity: 0.85 }));
  floor.rotation.x = -Math.PI / 2; world.add(floor);
  const ring = new THREE.Mesh(new THREE.RingGeometry(2.32, 2.4, 96), new THREE.MeshBasicMaterial({ color: 0x22d3ee, transparent: true, opacity: 0.6, side: THREE.DoubleSide }));
  ring.rotation.x = -Math.PI / 2; ring.position.y = 0.002; world.add(ring);
  const grid = new THREE.PolarGridHelper(2.3, 12, 4, 64, 0x0e7490, 0x0e7490); grid.position.y = 0.003; grid.material.transparent = true; grid.material.opacity = 0.3; world.add(grid);

  const fur = new THREE.MeshStandardMaterial({ color: 0xd9a066, roughness: 0.85 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x8b5a2b, roughness: 0.9 });
  const light = new THREE.MeshStandardMaterial({ color: 0xf3d9b1, roughness: 0.9 });
  const black = new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.3 });
  const white = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const pink = new THREE.MeshStandardMaterial({ color: 0xff7a9c, roughness: 0.6 });
  const collarM = new THREE.MeshStandardMaterial({ color: 0x0e7490, emissive: 0x22d3ee, emissiveIntensity: 0.9 });
  const mesh = (geo, mat, x = 0, y = 0, z = 0) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); return m; };
  const grp = (x = 0, y = 0, z = 0) => { const g = new THREE.Group(); g.position.set(x, y, z); return g; };

  const D = grp(); world.add(D);                   // whole dog (position/heading)
  const lift = grp(); D.add(lift);                  // jumps / rolls
  const torso = grp(0, 0.74, 0); lift.add(torso);
  const body = mesh(new THREE.CapsuleGeometry(0.36, 0.78, 8, 18), fur); body.rotation.x = Math.PI / 2; torso.add(body);
  const belly = mesh(new THREE.CapsuleGeometry(0.28, 0.6, 6, 14), light, 0, -0.1, 0.02); belly.rotation.x = Math.PI / 2; torso.add(belly);

  const head = grp(0, 0.34, 0.6); torso.add(head);
  const skull = mesh(new THREE.SphereGeometry(0.33, 24, 18), fur); skull.scale.set(1, 0.95, 1); head.add(skull);
  const snout = mesh(new THREE.CapsuleGeometry(0.15, 0.16, 6, 12), light, 0, -0.08, 0.3); snout.rotation.x = Math.PI / 2; head.add(snout);
  head.add(mesh(new THREE.SphereGeometry(0.075, 12, 10), black, 0, -0.03, 0.5));
  const jaw = grp(0, -0.17, 0.22); head.add(jaw);
  jaw.add(mesh(new THREE.BoxGeometry(0.2, 0.05, 0.26), light, 0, 0, 0.08));
  const tongue = mesh(new THREE.BoxGeometry(0.1, 0.02, 0.18), pink, 0, 0.0, 0.2); jaw.add(tongue);
  const eyes = [];
  [-1, 1].forEach(sx => { const e = grp(sx * 0.13, 0.08, 0.27); e.add(mesh(new THREE.SphereGeometry(0.055, 14, 10), black));
    e.add(mesh(new THREE.SphereGeometry(0.017, 8, 6), white, sx * 0.012, 0.02, 0.045)); head.add(e); eyes.push(e); });
  const brows = [-1, 1].map(sx => { const b = mesh(new THREE.BoxGeometry(0.09, 0.02, 0.02), dark, sx * 0.13, 0.17, 0.27); head.add(b); return b; });
  const ears = [-1, 1].map(sx => { const p = grp(sx * 0.25, 0.2, -0.02); const ear = mesh(new THREE.CapsuleGeometry(0.08, 0.22, 4, 10), dark, 0, -0.16, 0); ear.scale.set(1, 1, 0.45); p.add(ear); head.add(p); return p; });
  const collar = mesh(new THREE.TorusGeometry(0.25, 0.04, 10, 32), collarM, 0, -0.24, -0.06); collar.rotation.x = Math.PI / 2.4; head.add(collar);
  head.add(mesh(new THREE.SphereGeometry(0.05, 10, 8), new THREE.MeshStandardMaterial({ color: 0xfbbf24, metalness: 0.8, roughness: 0.3 }), 0, -0.36, 0.16));

  const legs = {};
  [["fl", -1, 1], ["fr", 1, 1], ["bl", -1, -1], ["br", 1, -1]].forEach(([k, sx, sz]) => {
    const hip = grp(sx * 0.2, -0.14, sz * 0.38); torso.add(hip);
    hip.add(mesh(new THREE.CapsuleGeometry(0.09, 0.36, 4, 10), sz < 0 ? fur : fur, 0, -0.27, 0));
    hip.add(mesh(new THREE.SphereGeometry(0.105, 12, 8), light, 0, -0.5, 0.03)); legs[k] = hip;
  });
  const tail = grp(0, 0.16, -0.6); torso.add(tail);
  const tailM = mesh(new THREE.CapsuleGeometry(0.05, 0.42, 4, 8), dark, 0, 0.23, 0); tail.add(tailM);

  const shadow = new THREE.Mesh(new THREE.CircleGeometry(0.7, 32), new THREE.MeshBasicMaterial({ map: glowTexture("rgba(0,0,0,0.55)", "rgba(0,0,0,0)"), transparent: true, depthWrite: false }));
  shadow.rotation.x = -Math.PI / 2; shadow.position.y = 0.005; world.add(shadow);

  // props
  const ball = mesh(new THREE.SphereGeometry(0.09, 16, 12), new THREE.MeshStandardMaterial({ color: 0xc6f432, roughness: 0.7 })); ball.visible = false; world.add(ball);
  const bowl = grp(0, 0, 0.95); bowl.visible = false; world.add(bowl);
  bowl.add(mesh(new THREE.CylinderGeometry(0.26, 0.2, 0.12, 24, 1, true), new THREE.MeshStandardMaterial({ color: 0x22d3ee, side: THREE.DoubleSide, metalness: 0.5, roughness: 0.3 }), 0, 0.06, 0));
  const kibble = mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.04, 20), new THREE.MeshStandardMaterial({ color: 0x7a4a21 }), 0, 0.09, 0); bowl.add(kibble);
  const fx = new THREE.Group(); world.add(fx);
  const heartTex = textSprite("❤", "#ff6b9a", 90).material.map, zTex = textSprite("Z", "#a5f3fc", 80).material.map;

  function burst(tex, n, at, spread = 0.4, life = 1.6, rise = 0.9) {
    for (let i = 0; i < n; i++) { const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false }));
      s.position.copy(at).add(new THREE.Vector3((Math.random() - 0.5) * spread, Math.random() * 0.2, (Math.random() - 0.5) * spread));
      s.scale.set(0.22, 0.22, 1); s.userData = { born: clock.getElapsed() + i * 0.12, life, rise, vx: (Math.random() - 0.5) * 0.3 }; fx.add(s); }
  }
  function word(text, color) { const s = textSprite(text, color, 70); s.position.set(D.position.x, 1.75, D.position.z + 0.3); s.userData = { born: clock.getElapsed(), life: 1.3, rise: 0.4, vx: 0, word: true }; fx.add(s); }

  // ---------------- animation state
  let state = { mood: "content" }, action = null, look = 0, blinkAt = 2, heading = 0, viewYaw = -0.6;
  const clock = new THREE.Timer();
  const DUR = { wag: 1.6, pet: 2.2, feed: 3.6, treat: 1.4, jump: 1.2, fetch: 4.4, walk: 6, sit: 2.6, roll: 1.8, speak: 1.4, paw: 2, spin: 1.3, shake: 1.2, tired: 2.2, wake: 1.8 };
  function play(name) {
    if (!name || name === "sleep") { if (name === "sleep") state = { ...state, mood: "sleeping" }; return; }
    if (name === "wake") state = { ...state, mood: "content" };
    action = { name, t0: clock.getElapsed(), dur: DUR[name] || 1.5 };
    if (name === "pet") burst(heartTex, 5, new THREE.Vector3(D.position.x, 1.3, D.position.z + 0.4));
    if (name === "treat" || name === "jump") burst(heartTex, 2, new THREE.Vector3(D.position.x, 1.5, D.position.z + 0.3));
    if (name === "speak") word("WOOF!", "#fbbf24");
    if (name === "feed") { bowl.visible = true; kibble.scale.set(1, 1, 1); kibble.position.y = 0.09; }
    if (name === "fetch") { ball.visible = true; }
  }

  const ease = p => p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
  function gait(t, speed, amp = 0.7) {
    const a = Math.sin(t * speed) * amp;
    legs.fl.rotation.x = a; legs.br.rotation.x = a; legs.fr.rotation.x = -a; legs.bl.rotation.x = -a;
    torso.position.y = 0.74 + Math.abs(Math.sin(t * speed)) * 0.05;
  }

  dragRotate(canvas, dx => { viewYaw += dx * 0.01; }, e => {
    const r = canvas.getBoundingClientRect(), ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), S.camera);
    if (ray.intersectObject(D, true).length && window.orionPet) window.orionPet("pet");
  });
  canvas.addEventListener("pointermove", e => { const r = canvas.getBoundingClientRect(); look = ((e.clientX - r.left) / r.width - 0.5) * 1.2; });
  canvas.addEventListener("pointerleave", () => { look = 0; });

  (function loop() {
    requestAnimationFrame(loop);
    clock.update(); const dt = Math.min(clock.getDelta(), 0.05), t = clock.getElapsed();
    if (!S.isOn()) return;
    const mood = state.mood, sleeping = mood === "sleeping";
    // ---- reset to rest pose
    D.position.set(0, 0, 0); lift.position.set(0, 0, 0); lift.rotation.set(0, 0, 0); heading = 0;
    torso.position.set(0, 0.74, 0); torso.rotation.set(0, 0, 0); torso.scale.set(1, 1, 1);
    head.rotation.set(0, 0, 0); jaw.rotation.x = 0; tongue.visible = false;
    Object.values(legs).forEach(l => l.rotation.set(0, 0, 0));
    tail.rotation.set(-0.7, 0, 0); ears.forEach((e, i) => e.rotation.set(0, 0, (i ? -1 : 1) * 0.25));
    let eyeOpen = 1, wagAmp = 0.4, wagFreq = 7;
    if (mood === "playful") { wagAmp = 0.7; wagFreq = 13; tongue.visible = true; jaw.rotation.x = 0.15; }
    if (mood === "sad" || mood === "hungry") { wagAmp = 0.12; wagFreq = 2.5; tail.rotation.x = -0.1; ears.forEach((e, i) => (e.rotation.z = (i ? -1 : 1) * 0.05)); head.rotation.x = 0.2; }
    if (mood === "tired") { wagAmp = 0.15; wagFreq = 3; head.rotation.x = 0.3; eyeOpen = 0.5; }
    // ---- idle life
    torso.scale.y = 1 + Math.sin(t * (sleeping ? 1.3 : 2.4)) * 0.018;
    head.rotation.y = look * 0.6 + Math.sin(t * 0.45) * 0.25; head.rotation.z = Math.sin(t * 0.3) * 0.06;
    if (t > blinkAt) { if (t > blinkAt + 0.13) blinkAt = t + 2 + Math.random() * 4; else eyeOpen = 0.1; }
    if (sleeping) {
      torso.position.y = 0.38; torso.rotation.x = 0.04;
      legs.fl.rotation.x = -1.45; legs.fr.rotation.x = -1.45; legs.bl.rotation.x = 1.45; legs.br.rotation.x = 1.45;
      head.rotation.set(0.45, 0.35, 0.15); eyeOpen = 0.08; tail.rotation.set(-1.6, 0.9, 0); wagAmp = 0;
      if (Math.floor(t * 0.8) !== Math.floor((t - dt) * 0.8)) burst(zTex, 1, new THREE.Vector3(0.25, 1.1, 0.75), 0.05, 2.6, 0.7);
    }
    tail.rotation.y = Math.sin(t * wagFreq) * wagAmp;
    // ---- actions
    if (action) {
      const p = Math.min(1, (t - action.t0) / action.dur), n = action.name;
      if (n === "wag" || n === "pet") { tail.rotation.y = Math.sin(t * 20) * 0.9; torso.rotation.z = Math.sin(t * 10) * 0.04; }
      if (n === "pet") { eyeOpen = 0.15; head.rotation.z = 0.28 * Math.sin(p * Math.PI); head.rotation.x = -0.15; tongue.visible = true; jaw.rotation.x = 0.2; }
      if (n === "treat" || n === "jump") { const h = Math.sin(p * Math.PI); lift.position.y = h * 0.65; Object.values(legs).forEach((l, i) => (l.rotation.x = (i < 2 ? -1 : 1) * h * 0.8)); jaw.rotation.x = h * 0.3; tail.rotation.y = Math.sin(t * 22) * 0.9; }
      if (n === "feed") {
        const eat = p > 0.12 && p < 0.88; head.rotation.x = eat ? 0.75 + Math.sin(t * 14) * 0.12 : 0.2; torso.rotation.x = eat ? 0.18 : 0; jaw.rotation.x = eat ? Math.abs(Math.sin(t * 14)) * 0.3 : 0;
        kibble.scale.set(Math.max(0.05, 1 - p), 1, Math.max(0.05, 1 - p)); tail.rotation.y = Math.sin(t * 16) * 0.7;
        if (p >= 1) bowl.visible = false;
      }
      if (n === "fetch") {
        const far = new THREE.Vector3(0.3, 0, -1.8);
        if (p < 0.18) { const q = p / 0.18; ball.position.set(THREE.MathUtils.lerp(0, far.x, q), 1.2 + Math.sin(q * Math.PI) * 1.2 - q * 1.1, THREE.MathUtils.lerp(1.8, far.z, q)); head.rotation.x = -0.4 * (1 - q); }
        else if (p < 0.45) { const q = ease((p - 0.18) / 0.27); heading = Math.PI * Math.min(1, q * 3); D.position.lerpVectors(new THREE.Vector3(), far.clone().multiplyScalar(0.8), q); gait(t, 22, 0.9); ball.position.copy(far).setY(0.09); }
        else if (p < 0.55) { heading = Math.PI; D.position.copy(far).multiplyScalar(0.8); head.rotation.x = 0.7; }
        else if (p < 0.9) { const q = ease((p - 0.55) / 0.35); heading = Math.PI * (1 - Math.min(1, q * 2.5)); D.position.lerpVectors(far.clone().multiplyScalar(0.8), new THREE.Vector3(), q); gait(t, 22, 0.9); }
        if (p >= 0.45) { const m = new THREE.Vector3(0, -0.08, 0.5).applyMatrix4(head.matrixWorld); ball.position.copy(world.worldToLocal(m)); }
        tail.rotation.y = Math.sin(t * 22) * 0.9;
        if (p >= 1) ball.visible = false;
      }
      if (n === "walk") { const a = p * Math.PI * 2; D.position.set(Math.sin(a) * 1.1, 0, Math.cos(a) * 1.1 - 1.1 + 0.0); heading = a + Math.PI / 2; gait(t, 9, 0.55); head.rotation.y = Math.sin(t * 2) * 0.4; }
      if (n === "sit") { const h = Math.sin(Math.min(1, p * 3, (1 - p) * 4) * Math.PI / 2); torso.rotation.x = -0.55 * h; torso.position.y = 0.74 - 0.14 * h; legs.bl.rotation.x = -1.3 * h; legs.br.rotation.x = -1.3 * h; legs.fl.rotation.x = 0.55 * h; legs.fr.rotation.x = 0.55 * h; head.rotation.x = 0.4 * h - 0.1; }
      if (n === "roll") { lift.rotation.z = ease(p) * Math.PI * 2; lift.position.y = Math.sin(p * Math.PI) * 0.25; Object.values(legs).forEach(l => (l.rotation.x = Math.sin(p * Math.PI) * 1.2)); }
      if (n === "speak") { head.rotation.x = -0.35; jaw.rotation.x = Math.max(0, Math.sin(p * Math.PI * 4)) * 0.5; ears.forEach((e, i) => (e.rotation.z = (i ? -1 : 1) * 0.6)); }
      if (n === "paw") { const h = Math.sin(Math.min(1, p * 2.5, (1 - p) * 3) * Math.PI / 2); torso.rotation.x = -0.4 * h; torso.position.y = 0.74 - 0.12 * h; legs.bl.rotation.x = -1.2 * h; legs.br.rotation.x = -1.2 * h; legs.fr.rotation.x = -1.5 * h + Math.sin(t * 8) * 0.1 * h; head.rotation.z = 0.25 * h; }
      if (n === "spin") { heading = ease(p) * Math.PI * 2; gait(t, 18, 0.5); tail.rotation.y = Math.sin(t * 22) * 0.9; }
      if (n === "shake") { head.rotation.y = Math.sin(p * Math.PI * 6) * 0.5; ears.forEach((e, i) => (e.rotation.z = (i ? -1 : 1) * (0.25 + Math.sin(p * Math.PI * 12) * 0.4))); }
      if (n === "tired" || n === "wake") { head.rotation.x = n === "tired" ? 0.45 : -0.3 * Math.sin(p * Math.PI); jaw.rotation.x = Math.sin(p * Math.PI) * 0.45; eyeOpen = 0.3; torso.rotation.x = n === "wake" ? -0.2 * Math.sin(p * Math.PI) : 0; }
      if (p >= 1) action = null;
    }
    eyes.forEach(e => (e.scale.y = Math.max(0.08, eyeOpen)));
    brows.forEach((b, i) => { b.rotation.z = (mood === "sad" || mood === "hungry" ? (i ? -1 : 1) * 0.3 : 0); });
    D.rotation.y = heading;
    world.rotation.y += (viewYaw - world.rotation.y) * 0.15;
    shadow.position.set(D.position.x, 0.005, D.position.z); shadow.scale.setScalar(1 - lift.position.y * 0.6);
    ring.material.opacity = 0.45 + Math.sin(t * 2) * 0.15;
    // fx sprites
    for (let i = fx.children.length - 1; i >= 0; i--) { const s = fx.children[i], u = s.userData, a = (t - u.born) / u.life;
      if (a < 0) { s.visible = false; continue; } s.visible = true;
      if (a >= 1) { fx.remove(s); s.material.dispose(); continue; }
      s.position.y += dt * u.rise; s.position.x += dt * u.vx; s.material.opacity = 1 - a; if (!u.word) s.scale.setScalar(0.18 + a * 0.15); }
    S.renderer.render(S.scene, S.camera);
  })();
  return { play, setState(s) { const was = state.mood; state = { ...state, ...s }; if (was === "sleeping" && s.mood !== "sleeping" && !action) play("wake"); } };
}

/* =========================================================== boot */
let holo = null, pup = null;
try { const c = document.getElementById("holo3d"); if (c) holo = holoCore(c); } catch (e) { console.warn("holo 3D unavailable", e); }
try { const c = document.getElementById("dog3d"); if (c) pup = dog(c); } catch (e) { console.warn("dog 3D unavailable", e); }
window.ORION3D = { holo, dog: pup };
if (window.__orionPetState && pup) pup.setState(window.__orionPetState);
window.dispatchEvent(new Event("orion3d-ready"));
