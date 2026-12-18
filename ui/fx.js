// --== VARIABLES ==--

const FX_MAX = 260;
const fx = { cv: null, ctx: null, parts: [], emit: [], drawn: false, last: 0 };
const SMOKE = ["#33383d", "#4a5158", "#5d6670", "#7a8794"];
const EMBER = ["#ffb0c0", "#ffe0b0"];
const SPARK = ["#ffffff", "#ffffff", "#e0fff4", "#b0ffe0", "#d8f0ff", "#fff0d8"];
const jumps = {};


// --== EMITTERS ==--

// -= 0 below warn, 1 at hot =-
function heat(v, warn, hot) {
  if (v == null || !(hot > warn)) return 0;
  return Math.max(0, Math.min(1, (v - warn) / (hot - warn)));
}

// -= Element box in stage pixels =-
function stageBox(el) {
  const s = $("#screen").getBoundingClientRect(), r = el.getBoundingClientRect(), k = s.width / $("#screen").offsetWidth;
  return { x: (r.left - s.left) / k, y: (r.top - s.top) / k, w: r.width / k, h: r.height / k };
}

// -= Longest gap between drawn frames that still counts as drawing =-
const fxStale = () => Math.max(500, 2500 / (cfg.anim_fps || 1));

// -= True while the main screen is being drawn =-
const fxLive = (now) => fx.last > 0 && now - fx.last < fxStale();

// -= Spark a corner when a load climbs over 50 points within 2 s =-
function watchJump(key, el, v, now) {
  if (v == null || !el) return;
  const j = jumps[key] || (jumps[key] = { hist: [], at: -1e9 });
  j.hist.push([now, v]);
  while (j.hist.length && now - j.hist[0][0] > 2000) j.hist.shift();
  const low = Math.min(...j.hist.map((h) => h[1]));
  if (v - low > 50 && now - j.at > 4000) {
    j.at = now;
    j.hist = [[now, v]];
    if (!fxLive(now)) return;
    burst(stageBox(el));
    if (typeof uiLog === "function") uiLog("event", `SPARK ${key} ${Math.round(low)} -> ${Math.round(v)}`);
  }
}

// -= Check every load for a jump =-
function updateJumps(s) {
  if (cfg.sparks === false) return;
  const now = performance.now(), rows = $("#disks").children;
  watchJump("cpu", $("#cpu"), s.cpu?.load, now);
  watchJump("gpu", $("#gpu"), s.gpu?.load, now);
  watchJump("ram", $(".p-ram"), s.ram?.load, now);
  (s.disks || []).forEach((d, i) => watchJump(`disk${i}`, rows[i], d.active, now));
}

// -= Work out what is smoking from a snapshot =-
function updateSmoke(s) {
  fx.emit = [];
  updateJumps(s);
  if (cfg.smoke === false) return;
  const a = cfg.alerts || {}, tw = cfg.temp_warn || {}, th = cfg.temp_hot || {};
  const add = (el, k, ember) => { if (el && k > 0) fx.emit.push({ box: stageBox(el), k, ember }); };
  add($("#cpu"), heat(s.cpu?.temp, tw.cpu ?? 70, th.cpu ?? 85), true);
  add($("#gpu"), heat(s.gpu?.temp, tw.gpu ?? 75, th.gpu ?? 85), true);
  add($(".p-ram"), heat(s.ram?.load, (a.ram ?? 90) - 10, a.ram ?? 90), false);
  const rows = $("#disks").children;
  (s.disks || []).forEach((d, i) => {
    if (rows[i]) add($(".bar", rows[i]), heat(d.active, 50, 95), false);
  });
}


// --== PARTICLES ==--

// -= Spawn puffs along the top of each emitter =-
function spawn(dt) {
  for (const e of fx.emit) {
    let n = e.k * dt * 28;
    while (n > 0 && fx.parts.length < FX_MAX) {
      if (n < 1 && Math.random() > n) break;
      n -= 1;
      const b = e.box, spark = e.ember && e.k > 0.5 && Math.random() < 0.18;
      fx.parts.push({
        x: b.x + 10 + Math.random() * (b.w - 20), y: b.y + (b.h < 40 ? 0 : 4),
        vx: (Math.random() - 0.5) * 14, vy: -(spark ? 70 : 26) - Math.random() * 30 * (0.5 + e.k),
        size: spark ? 3 : 6 + Math.random() * 8, grow: spark ? 0 : 10 + Math.random() * 10,
        life: 0, max: spark ? 0.9 + Math.random() * 0.6 : 1.6 + Math.random() * 1.6 * (0.6 + e.k),
        color: spark ? EMBER[Math.random() < 0.6 ? 0 : 1] : SMOKE[Math.floor(Math.random() * SMOKE.length)],
        alpha: spark ? 0.95 : 0.18 + 0.24 * e.k, wob: Math.random() * 6.28,
      });
    }
  }
}

// -= Bright burst out of a box's top left corner =-
function burst(b) {
  const x = b.x + 2, y = b.y + 2;
  if (fx.parts.length >= FX_MAX) return;
  fx.parts.push({ x, y, vx: 0, vy: 0, size: 40, grow: 160, life: 0, max: 0.45, color: "#ffffff", alpha: 1, wob: 0, flash: true });
  for (let i = 0; i < 64 && fx.parts.length < FX_MAX + 60; i++) {
    const a = Math.PI * (-0.6 + Math.random() * 1.1), sp = 150 + Math.random() * 320;
    fx.parts.push({
      x, y, vx: Math.cos(a) * sp, vy: -Math.sin(a) * sp * 0.8, g: 380,
      size: Math.random() < 0.35 ? 8 : 4, grow: -4, life: 0, max: 0.6 + Math.random() * 0.8,
      color: SPARK[Math.floor(Math.random() * SPARK.length)], alpha: 1, wob: 0, spark: true,
    });
  }
}

// -= Faint wavy haze rising off hot panels =-
function drawHaze(ctx, t) {
  if (cfg.haze === false) return;
  for (const e of fx.emit) {
    if (!e.ember) continue;
    const b = e.box, rise = 70, sec = t / 1000;
    ctx.strokeStyle = EMBER[1];
    ctx.lineWidth = 2;
    for (let i = 0; i < 7; i++) {
      const ph = (sec * 0.35 + i / 7) % 1, y = b.y + 30 - ph * rise;
      ctx.globalAlpha = 0.1 * e.k * Math.sin(ph * Math.PI);
      ctx.beginPath();
      for (let x = b.x + 20; x <= b.x + b.w - 20; x += 16) {
        const yy = y + Math.sin(x / 38 + sec * 2.4 + i * 1.7) * 3 + Math.sin(x / 13 - sec * 3.1) * 1.2;
        x === b.x + 20 ? ctx.moveTo(x, yy) : ctx.lineTo(x, yy);
      }
      ctx.stroke();
    }
  }
}

// -= Move, fade and draw =-
function drawSmoke(t) {
  if (!fx.cv) {
    fx.cv = $("#fx");
    fx.ctx = fx.cv.getContext("2d");
  }
  const dt = Math.min(0.1, fx.last ? (t - fx.last) / 1000 : 0);
  if (fx.last && t - fx.last > fxStale()) fx.parts.length = 0;
  fx.last = t;
  if (!fx.emit.length && !fx.parts.length) {
    if (fx.drawn) fx.ctx.clearRect(0, 0, fx.cv.width, fx.cv.height);
    fx.drawn = false;
    return;
  }
  spawn(dt);
  const ctx = fx.ctx;
  ctx.clearRect(0, 0, fx.cv.width, fx.cv.height);
  drawHaze(ctx, t);
  fx.parts = fx.parts.filter((p) => (p.life += dt) < p.max);
  for (const p of fx.parts) {
    p.wob += dt * 2.2;
    p.x += (p.vx + (p.spark || p.flash ? 0 : Math.sin(p.wob) * 10)) * dt;
    p.y += p.vy * dt;
    p.vy = p.vy * (1 - dt * 0.35) + (p.g || 0) * dt;
    p.size += p.grow * dt;
    const f = p.life / p.max, s = Math.round(p.size / 2) * 2;
    if (p.flash) {
      const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.size);
      g.addColorStop(0, "rgba(255, 255, 255, 1)");
      g.addColorStop(0.25, tint("--accent-rgb", 0.7));
      g.addColorStop(1, tint("--accent-rgb", 0));
      ctx.globalAlpha = 1 - p.life / p.max;
      ctx.globalCompositeOperation = "lighter";
      ctx.shadowBlur = 0;
      ctx.fillStyle = g;
      ctx.fillRect(p.x - p.size, p.y - p.size, p.size * 2, p.size * 2);
      continue;
    }
    ctx.globalAlpha = p.spark ? p.alpha * (1 - f * f) : p.alpha * (f < 0.15 ? f / 0.15 : 1 - (f - 0.15) / 0.85);
    ctx.fillStyle = p.color;
    ctx.globalCompositeOperation = p.spark ? "lighter" : "source-over";
    ctx.shadowBlur = p.spark ? 20 : 0;
    ctx.shadowColor = p.color;
    ctx.fillRect(Math.round(p.x / 2) * 2 - s / 2, Math.round(p.y / 2) * 2 - s / 2, s, s);
  }
  ctx.globalAlpha = 1;
  ctx.shadowBlur = 0;
  ctx.globalCompositeOperation = "source-over";
  fx.drawn = true;
}


// --== LIQUID RAM ==--

const liquid = { cv: null, ctx: null, level: 0, vel: 0, goal: -1, tilt: 0, swing: 0, bubbles: [], last: 0, on: false };

// -= Canvas behind the RAM panel's text =-
function liquidCanvas() {
  if (liquid.cv) return liquid.cv;
  const panel = $(".p-ram");
  if (!panel) return null;
  const cv = document.createElement("canvas");
  cv.className = "liquid";
  panel.prepend(cv);
  liquid.cv = cv;
  liquid.ctx = cv.getContext("2d");
  return cv;
}

// -= Hex color as an rgba string =-
const liquidRgba = (hex, a) => `rgba(${hexRgb(hex)}, ${a})`;

// -= Fill the RAM panel like a tank: the level springs to the load and sloshes when it moves =-
function drawLiquid(t) {
  const on = cfg.liquid_ram !== false && !!cfg.anim_fps;
  const cv = on ? liquidCanvas() : liquid.cv;
  if (!cv) return;
  if (!on) { if (liquid.on) { liquid.on = false; cv.hidden = true; liquid.last = 0; } return; }
  if (!liquid.on) { liquid.on = true; cv.hidden = false; }
  const w = cv.clientWidth, h = cv.clientHeight;
  if (!w || !h) return;
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const dt = liquid.last ? Math.min(0.1, (t - liquid.last) / 1000) : 0;
  liquid.last = t;
  const goal = Math.max(0, Math.min(1, (lastStats?.ram?.load || 0) / 100));
  if (liquid.goal < 0) liquid.level = goal;
  else if (Math.abs(goal - liquid.goal) > 0.001) liquid.swing += (goal - liquid.goal) * 9;
  liquid.goal = goal;
  liquid.vel += (goal - liquid.level) * 14 * dt;
  liquid.vel *= Math.exp(-dt * 5);
  liquid.level += liquid.vel * dt;
  liquid.swing += (-liquid.tilt * 30 - liquid.swing * 1.6) * dt;
  liquid.tilt += liquid.swing * dt;
  liquid.tilt = Math.max(-0.12, Math.min(0.12, liquid.tilt));
  const s = t / 1000, top = h - h * liquid.level, amp = 3 + Math.min(10, Math.abs(liquid.swing) * 40 + Math.abs(liquid.vel) * 60);
  const surf = (x) => top + amp * Math.sin(x / 38 + s * 1.6) + amp * 0.45 * Math.sin(x / 13 - s * 2.3) + liquid.tilt * (x - w / 2);
  const ctx = liquid.ctx, ok = color("--ok");
  ctx.clearRect(0, 0, w, h);
  ctx.beginPath();
  ctx.moveTo(0, h);
  for (let x = 0; x <= w; x += 6) ctx.lineTo(x, surf(x));
  ctx.lineTo(w, h);
  ctx.closePath();
  const g = ctx.createLinearGradient(0, top - 20, 0, h);
  g.addColorStop(0, liquidRgba(ok, 0.13));
  g.addColorStop(1, liquidRgba(ok, 0.26));
  ctx.fillStyle = g;
  ctx.fill();
  ctx.beginPath();
  for (let x = 0; x <= w; x += 6) x ? ctx.lineTo(x, surf(x)) : ctx.moveTo(x, surf(x));
  ctx.strokeStyle = liquidRgba(ok, 0.5);
  ctx.lineWidth = 2.5;
  ctx.shadowColor = liquidRgba(ok, 0.6);
  ctx.shadowBlur = 10;
  ctx.stroke();
  ctx.shadowBlur = 0;
  const want = Math.round(4 + liquid.level * 14);
  if (liquid.bubbles.length < want && Math.random() < dt * 6) liquid.bubbles.push({ x: Math.random() * w, y: h + 6, r: 2 + Math.random() * 4, v: 30 + Math.random() * 50, p: Math.random() * 6.3 });
  ctx.strokeStyle = liquidRgba(ok, 0.45);
  ctx.lineWidth = 1.5;
  liquid.bubbles = liquid.bubbles.filter((b) => {
    b.y -= b.v * dt;
    b.p += dt * 3;
    const x = b.x + Math.sin(b.p) * 4;
    if (b.y < surf(x) + b.r) return false;
    ctx.beginPath();
    ctx.arc(x, b.y, b.r, 0, Math.PI * 2);
    ctx.stroke();
    return true;
  });
}


// --== WARP STARS ==--

const WARP_STYLES = {
  soft: { n: 260, streak: 0.05, bright: 0.55, inner: 0, dot: false },
  dust: { n: 520, streak: 0, bright: 0.6, inner: 0, dot: true },
  edge: { n: 320, streak: 0.07, bright: 0.6, inner: 0.42, dot: false },
};
const warp = { cv: null, ctx: null, stars: [], speed: 0, last: 0, on: false, style: "" };

// -= Canvas behind the whole screen =-
function warpCanvas() {
  if (warp.cv) return warp.cv;
  const cv = document.createElement("canvas");
  cv.id = "warp";
  document.body.insertBefore(cv, $("#screen"));
  warp.cv = cv;
  warp.ctx = cv.getContext("2d");
  return cv;
}

// -= A star somewhere in the tunnel, far away unless spread =-
const warpStar = (spread) => ({ x: (Math.random() - 0.5) * 2, y: (Math.random() - 0.5) * 2, z: spread ? 0.05 + Math.random() * 0.95 : 1 });

// -= Stars streaming out from the middle, faster with higher FPS =-
function drawWarp(t) {
  const on = cfg.warp_stars !== false && !!cfg.anim_fps;
  const cv = on ? warpCanvas() : warp.cv;
  if (!cv) return;
  if (!on) { if (warp.on) { warp.on = false; cv.hidden = true; warp.last = 0; document.body.classList.remove("warp"); } return; }
  if (!warp.on) { warp.on = true; cv.hidden = false; document.body.classList.add("warp"); }
  const st = WARP_STYLES[cfg.warp_style] || WARP_STYLES.dust;
  if (warp.style !== cfg.warp_style) { warp.style = cfg.warp_style; warp.stars = Array.from({ length: st.n }, () => warpStar(true)); }
  const w = innerWidth, h = innerHeight;
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const dt = warp.last ? Math.min(0.1, (t - warp.last) / 1000) : 0;
  warp.last = t;
  const f = lastStats?.fps, pace = 0.12 + 0.88 * Math.min(1, (f?.fps || 0) / Math.max(60, f?.hz || 144));
  warp.speed += (pace - warp.speed) * (1 - Math.exp(-dt / 1.2));
  const ctx = warp.ctx, cx = w / 2, cy = h / 2, k = Math.min(w, h) * 0.5, rgb = color("--glow-rgb"), edge = st.inner * Math.hypot(cx, cy);
  ctx.clearRect(0, 0, w, h);
  ctx.lineCap = "round";
  for (const s of warp.stars) {
    const z0 = s.z;
    s.z -= dt * 0.35 * warp.speed;
    if (s.z <= 0.03) { Object.assign(s, warpStar(false)); continue; }
    const px = cx + (s.x / s.z) * k, py = cy + (s.y / s.z) * k;
    if (px < -20 || px > w + 20 || py < -20 || py > h + 20) { Object.assign(s, warpStar(false)); continue; }
    const r = Math.hypot(px - cx, py - cy);
    let a = st.bright * Math.min(1, (1 - s.z) * 1.6) * Math.min(1, r / (k * 0.6));
    if (edge) a *= Math.max(0, Math.min(1, (r - edge) / (edge * 0.35)));
    if (a < 0.02) continue;
    if (st.dot) {
      ctx.fillStyle = `rgba(${rgb}, ${a.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(px, py, 0.8 + (1 - s.z) * 1.4, 0, Math.PI * 2);
      ctx.fill();
    } else {
      const tail = Math.min(1, z0 + st.streak * (0.4 + warp.speed));
      ctx.strokeStyle = `rgba(${rgb}, ${a.toFixed(3)})`;
      ctx.lineWidth = 1 + (1 - s.z) * 1.2;
      ctx.beginPath();
      ctx.moveTo(cx + (s.x / tail) * k, cy + (s.y / tail) * k);
      ctx.lineTo(px, py);
      ctx.stroke();
    }
  }
}
