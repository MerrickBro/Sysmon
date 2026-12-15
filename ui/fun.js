// --== VARIABLES ==--

const snow = { cv: null, ctx: null, flakes: [], piles: [], drips: [], last: 0, on: false, epoch: -1, rectAt: 0, k: 1 };
const tilt = { on: false, x: -1, y: -1, inside: false, last: 0, panels: [] };
const away = { on: false, input: performance.now(), clock: null };
const SNOW_COL = 6, SNOW_MAX = 16, TILT_DEG = 6;


// --== SHARED ==--

// -= Panels and where they sit in the window, refreshed on resize and every two seconds =-
function panelRects(t) {
  if (snow.epoch === sizeEpoch && t - snow.rectAt < 2000 && snow.piles.length) return snow.piles;
  const scr = $("#screen"), sr = scr.getBoundingClientRect(), k = sr.width / (scr.offsetWidth || 1920);
  const old = new Map(snow.piles.map((p) => [p.el, p]));
  snow.k = k;
  snow.piles = [...document.querySelectorAll("#screen .panel")].filter((el) => el.offsetWidth).map((el) => {
    const r = { left: sr.left + el.offsetLeft * k, top: sr.top + el.offsetTop * k, width: el.offsetWidth * k, height: el.offsetHeight * k };
    const n = Math.max(1, Math.round(r.width / (SNOW_COL * k)));
    const was = old.get(el);
    const cols = was && was.cols.length === n ? was.cols : new Float32Array(n);
    return { el, x: r.left, y: r.top, w: r.width, h: r.height, cols, heat: was?.heat || 0, kind: el.querySelector("#cpu") || el.id === "cpu" ? "cpu" : el.querySelector("#gpu") || el.id === "gpu" ? "gpu" : "" };
  });
  snow.epoch = sizeEpoch;
  snow.rectAt = t;
  return snow.piles;
}

// -= Where a point on a panel's top edge lands once the panel is tilted =-
function tiltEdge(p, q, x) {
  const k = snow.k, lx = (x - p.x) / k - p.w / k / 2, ly = -p.h / k / 2;
  if (!q || Math.abs(q.rx) + Math.abs(q.ry) < 0.02) return [x, p.y];
  const ry = (q.ry * Math.PI) / 180, rx = (q.rx * Math.PI) / 180;
  const x1 = lx * Math.cos(ry), z1 = -lx * Math.sin(ry);
  const y2 = ly * Math.cos(rx) - z1 * Math.sin(rx), z2 = ly * Math.sin(rx) + z1 * Math.cos(rx);
  const s = 1600 / (1600 - z2);
  return [p.x + p.w / 2 + x1 * s * k, p.y + p.h / 2 + y2 * s * k];
}


// -= How many panel tops sit lower under a falling flake, so every row gets its share =-
function snowBelow(piles, p, x) {
  let n = 0;
  for (const o of piles) if (o !== p && x > o.x && x < o.x + o.w && o.y > p.y + p.h / 2) n++;
  return n;
}


// --== SETTINGS ==--

// -= Apply the CRT and settle snow and tilt when switched off, even with no frame loop =-
function applyFun() {
  applyCrt();
  const t = performance.now();
  if (snow.on) drawSnow(t);
  if (tilt.on) animTilt(t);
}


// --== CRT TUBE ==--

// -= Rounded dark glass, color fringe, deeper scanlines and a faint flicker over the whole screen =-
function applyCrt() {
  const on = cfg.crt_tube === true;
  document.body.classList.toggle("crt", on);
  document.body.classList.toggle("crt-still", on && !cfg.anim_fps);
  document.documentElement.style.setProperty("--crt", (Math.max(10, Math.min(100, cfg.crt_strength ?? 60)) / 100).toFixed(2));
}


// --== SNOW ==--

// -= Snow only in December unless set to fall all year =-
const snowSeason = () => cfg.snow_when === "always" || new Date().getMonth() === 11;

// -= Canvas over the panels =-
function snowCanvas() {
  if (snow.cv) return snow.cv;
  const cv = document.createElement("canvas");
  cv.id = "snow";
  document.body.appendChild(cv);
  snow.cv = cv;
  snow.ctx = cv.getContext("2d");
  return cv;
}

// -= A flake above the top edge, or anywhere when spread =-
const snowFlake = (w, h, spread) => ({ x: Math.random() * w, y: spread ? Math.random() * h : -10 - Math.random() * 60, r: 0.8 + Math.random() * 1.8, v: 22 + Math.random() * 34, p: Math.random() * 6.3, f: 0.6 + Math.random() * 1.1 });

// -= How fast a panel melts its pile, from its part's temperature =-
function snowHeat(kind) {
  const part = kind && lastStats?.[kind];
  if (!part || part.temp == null) return 0;
  const hot = cfg.temp_hot?.[kind] ?? 90;
  return Math.max(0, Math.min(1, (part.temp - 50) / Math.max(5, hot - 50)));
}

// -= Flakes fall, pile up on panel tops, hot panels melt theirs and drip =-
function drawSnow(t) {
  const on = cfg.snow !== false && !!cfg.anim_fps && snowSeason() && !away.on;
  const cv = on ? snowCanvas() : snow.cv;
  if (!cv) return;
  if (!on) { if (snow.on) { snow.on = false; cv.hidden = true; snow.last = 0; snow.flakes = []; snow.drips = []; for (const p of snow.piles) p.cols.fill(0); } return; }
  const w = innerWidth, h = innerHeight;
  if (!snow.on) { snow.on = true; cv.hidden = false; }
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const piles = panelRects(t), k = snow.k, want = Math.round(150 * (w * h) / (1920 * 1080));
  while (snow.flakes.length < want) snow.flakes.push(snowFlake(w, h, !snow.last));
  if (snow.flakes.length > want) snow.flakes.length = want;
  const dt = snow.last ? Math.min(0.1, (t - snow.last) / 1000) : 0;
  snow.last = t;
  const cap = SNOW_MAX * k, sec = t / 1000, ready = $("#boot").classList.contains("done") && (!document.body.classList.contains("tube") || document.body.classList.contains("tube-open"));
  const tl = tilt.on ? new Map(tilt.panels.map((q) => [q.el, q])) : null;
  for (const p of piles) {
    const heat = snowHeat(p.kind);
    p.heat += (heat - p.heat) * (1 - Math.exp(-dt / 2));
    if (p.heat > 0.02) {
      const melt = p.heat * 4 * k * dt;
      for (let i = 0; i < p.cols.length; i++) p.cols[i] = Math.max(0, p.cols[i] - melt);
      if (p.heat > 0.15 && Math.random() < p.heat * dt * 3) {
        const i = Math.floor(Math.random() * p.cols.length);
        if (p.cols[i] > 1.5 * k) snow.drips.push({ x: p.x + (i + 0.5) * (p.w / p.cols.length), y: p.y, v: 0, end: p.y + Math.min(p.h * 0.5, (40 + Math.random() * 110) * k), r: 1.6 * k });
      }
    }
    const c = p.cols;
    for (let i = 1; i < c.length; i++) {
      const d = c[i] - c[i - 1];
      if (Math.abs(d) > 1.2 * k) { c[i] -= d * 0.25; c[i - 1] += d * 0.25; }
    }
  }
  for (const f of snow.flakes) {
    const y0 = f.y;
    f.y += f.v * k * dt;
    f.x += Math.sin(sec * f.f + f.p) * 14 * k * dt;
    let landed = false;
    for (const p of ready ? piles : []) {
      if (f.x < p.x || f.x > p.x + p.w) continue;
      const i = Math.min(p.cols.length - 1, Math.floor((f.x - p.x) / (p.w / p.cols.length)));
      const top = tiltEdge(p, tl && tl.get(p.el), f.x)[1] - p.cols[i];
      if (y0 <= top && f.y >= top) {
        if (Math.random() * (snowBelow(piles, p, f.x) + 1) >= 1) continue;
        if (p.heat < 0.9) p.cols[i] = Math.min(cap, p.cols[i] + f.r * 0.9 * k);
        landed = true;
        break;
      }
    }
    if (landed || f.y > h + 10) Object.assign(f, snowFlake(w, h, false));
    if (f.x < -10) f.x += w + 20;
    else if (f.x > w + 10) f.x -= w + 20;
  }
  const ctx = snow.ctx;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = tint("--glow-rgb", 0.85);
  ctx.beginPath();
  for (const f of snow.flakes) {
    if (ready && piles.some((p) => f.x > p.x && f.x < p.x + p.w && f.y > p.y && f.y < p.y + p.h)) continue;
    ctx.moveTo(f.x + f.r * k, f.y);
    ctx.arc(f.x, f.y, f.r * k, 0, Math.PI * 2);
  }
  ctx.fill();
  for (const p of ready ? piles : []) {
    const c = p.cols, cw = p.w / c.length, low = 0.6 * k, q = tl && tl.get(p.el);
    if (!c.some((v) => v > low)) continue;
    ctx.fillStyle = p.heat > 0.15 ? tint("--glow-rgb", 0.55 + 0.35 * (1 - p.heat)) : tint("--glow-rgb", 0.9);
    ctx.beginPath();
    for (let i = 0; i < c.length; i++) {
      if (c[i] <= low) continue;
      let j = i;
      while (j + 1 < c.length && c[j + 1] > low) j++;
      const a = tiltEdge(p, q, p.x + i * cw), b = tiltEdge(p, q, p.x + (j + 1) * cw);
      ctx.moveTo(a[0], a[1]);
      for (let n = i; n <= j; n++) { const e = tiltEdge(p, q, p.x + (n + 0.5) * cw); ctx.lineTo(e[0], e[1] - c[n]); }
      ctx.lineTo(b[0], b[1]);
      ctx.closePath();
      i = j;
    }
    ctx.fill();
  }
  if (snow.drips.length) {
    ctx.fillStyle = tint("--glow-rgb", 0.7);
    ctx.beginPath();
    snow.drips = snow.drips.filter((d) => {
      d.v += 260 * k * dt;
      d.y += d.v * dt;
      if (d.y > d.end) return false;
      ctx.moveTo(d.x + d.r, d.y);
      ctx.ellipse(d.x, d.y, d.r, d.r * 1.9, 0, 0, Math.PI * 2);
      return true;
    });
    ctx.fill();
  }
}


// --== TILT ==--

// -= Remember where the mouse is =-
function tiltMouse(e) {
  tilt.x = e.clientX;
  tilt.y = e.clientY;
  tilt.inside = true;
}

// -= Panels lean a few degrees toward the mouse, with a soft sheen where it points =-
function animTilt(t) {
  const on = cfg.tilt !== false && !!cfg.anim_fps && !away.on;
  if (!on) {
    if (tilt.on) {
      tilt.on = false;
      document.body.classList.remove("tilt");
      for (const p of tilt.panels) { p.el.style.transform = ""; p.sheen.remove(); }
      tilt.panels = [];
    }
    return;
  }
  if (!tilt.on) {
    tilt.on = true;
    document.body.classList.add("tilt");
    tilt.panels = [...document.querySelectorAll("#screen .panel")].map((el) => {
      const sheen = document.createElement("i");
      sheen.className = "sheen";
      el.appendChild(sheen);
      return { el, sheen, rx: 0, ry: 0, glow: 0, out: "" };
    });
  }
  const dt = tilt.last ? Math.min(0.1, (t - tilt.last) / 1000) : 0;
  tilt.last = t;
  const ease = 1 - Math.exp(-dt / 0.18), awake = tilt.inside && !document.body.classList.contains("idle");
  const rects = panelRects(t), reach = Math.max(innerWidth, innerHeight) * 0.75;
  tilt.panels.forEach((p, n) => {
    const r = rects[n] && rects[n].el === p.el ? rects[n] : rects.find((q) => q.el === p.el);
    if (!r) return;
    let tx = 0, ty = 0, near = 0, sx = 50, sy = 50;
    if (awake) {
      const cx = r.x + r.w / 2, cy = r.y + r.h / 2, dx = tilt.x - cx, dy = tilt.y - cy;
      near = Math.max(0, 1 - Math.hypot(dx, dy) / reach);
      tx = Math.max(-1, Math.min(1, dx / (r.w / 2 + 200))) * TILT_DEG * near;
      ty = -Math.max(-1, Math.min(1, dy / (r.h / 2 + 200))) * TILT_DEG * near;
      sx = ((tilt.x - r.x) / r.w) * 100;
      sy = ((tilt.y - r.y) / r.h) * 100;
    }
    p.ry += (tx - p.ry) * ease;
    p.rx += (ty - p.rx) * ease;
    p.glow += (near - p.glow) * ease;
    const out = `perspective(1600px) rotateX(${p.rx.toFixed(2)}deg) rotateY(${p.ry.toFixed(2)}deg)`;
    if (out !== p.out) { p.out = out; p.el.style.transform = Math.abs(p.rx) + Math.abs(p.ry) < 0.02 ? "" : out; }
    p.sheen.style.background = p.glow > 0.02 ? `radial-gradient(circle at ${sx.toFixed(0)}% ${sy.toFixed(0)}%, ${tint("--glow-rgb", (0.09 * p.glow).toFixed(3))}, transparent 60%)` : "";
  });
}


// --== AWAY MODE ==--

// -= Any input on the window wakes it =-
function awayInput() {
  away.input = performance.now();
  if (away.on) awaySet(false);
}

// -= A game is running, so stay on the panels even with no mouse =-
function awayGame() {
  return Object.values(lastStats?.kinds || {}).includes("game");
}

// -= Check once a second whether to fade to the clock or come back =-
function awayTick() {
  const page = (performance.now() - away.input) / 1000, sys = lastStats?.idle_s;
  const idle = sys == null ? page : Math.min(sys, page);
  const open = (fn) => typeof window[fn] === "function" && window[fn]();
  const busy = open("detailOpen") || open("settingsOpen") || open("keysOpen");
  const want = cfg.away_mode !== false && !busy && !awayGame() && idle >= (cfg.away_min || 10) * 60;
  if (want !== away.on) awaySet(want);
  if (away.on) awayClock();
}

// -= Big clock text from the main clock =-
function awayClock() {
  setText($("#aw-time"), $("#hhmm").textContent);
  setText($("#aw-sec"), $("#ss").textContent);
  setText($("#aw-date"), `${$("#day").textContent} // ${$("#date").textContent}`);
}

// -= Fade the panels into the clock and the turning card, or back =-
function awaySet(on) {
  away.on = on;
  document.body.classList.toggle("away", on);
  if (on) {
    awayClock();
    if (typeof holoShow === "function" && cfg.hologram !== false && cfg.anim_fps) holoShow($("#aw-holo"), "gpu", "away", { fans: 3 });
  } else if (typeof holoShow === "function" && holo.cv === $("#aw-holo")) holoShow(null);
}

// -= Away frame: turn the card and keep the stars moving; true skips the panels =-
function awayFrame(t) {
  if (!away.on) return false;
  if (typeof holoFrame === "function") holoFrame(t);
  if (typeof drawWarp === "function") drawWarp(t);
  drawSnow(t);
  animTilt(t);
  return true;
}


// -= Cut a hole in the snow over a hovered title bar button and its tip so the text stays clear =-
function snowHole(e) {
  const cv = snow.cv || document.getElementById("snow"), el = e.target.closest?.(".titlebar > span");
  if (!cv) return;
  if (e.type === "mouseout") {
    if (!el || !el.contains(e.relatedTarget)) cv.style.clipPath = "";
    return;
  }
  if (!el || !el.offsetWidth) return;
  const r = el.getBoundingClientRect(), k = r.width / el.offsetWidth || 1, tip = el.dataset.tip ? getComputedStyle(el, "::after") : null;
  const tw = tip ? (parseFloat(tip.width) + 40) * k : 0, th = tip ? (parseFloat(tip.height) + 34) * k : 0;
  const w = Math.max(r.width + 16 * k, tw), x = r.left + r.width / 2 - w / 2, y = r.top - 6 * k, h = r.height + 12 * k + th;
  cv.style.clipPath = `path(evenodd, "M0 0H${innerWidth}V${innerHeight}H0Z M${x.toFixed(1)} ${y.toFixed(1)}h${w.toFixed(1)}v${h.toFixed(1)}h${(-w).toFixed(1)}Z")`;
}


// --== START ==--

addEventListener("mousemove", tiltMouse);
document.querySelector(".titlebar")?.addEventListener("mouseover", snowHole);
document.querySelector(".titlebar")?.addEventListener("mouseout", snowHole);
document.addEventListener("mouseleave", () => { tilt.inside = false; });
for (const ev of ["mousemove", "mousedown", "keydown", "wheel", "touchstart"]) addEventListener(ev, awayInput, { passive: true });
setInterval(awayTick, 1000);
