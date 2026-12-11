// --== VARIABLES ==--

const FX_MAX = 260;
const fx = { cv: null, ctx: null, parts: [], emit: [], drawn: false, last: 0 };
const SMOKE = ["#33383d", "#4a5158", "#5d6670", "#7a8794"];
const EMBER = ["#ffb0c0", "#ffe0b0"];
const SPARK = ["#ffffff", "#b0ffe0", "#b0e0ff", "#ffe0b0"];
const jumps = {};


// --== EMITTERS ==--

// -= 0 below warn, 1 at hot =-
function heat(v, warn, hot) {
  if (v == null || !(hot > warn)) return 0;
  return Math.max(0, Math.min(1, (v - warn) / (hot - warn)));
}

// -= Element box in stage pixels =-
function stageBox(el) {
  const s = $("#screen").getBoundingClientRect(), r = el.getBoundingClientRect(), k = s.width / 1920;
  return { x: (r.left - s.left) / k, y: (r.top - s.top) / k, w: r.width / k, h: r.height / k };
}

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

// -= Bright burst out of a box's top right corner =-
function burst(b) {
  const x = b.x + b.w - 2, y = b.y + 2;
  fx.parts.push({ x, y, vx: 0, vy: 0, size: 20, grow: 140, life: 0, max: 0.32, color: "#ffffff", alpha: 0.9, wob: 0, flash: true });
  for (let i = 0; i < 46 && fx.parts.length < FX_MAX + 60; i++) {
    const a = Math.PI * (0.5 + Math.random() * 1.1), sp = 120 + Math.random() * 260;
    fx.parts.push({
      x, y, vx: Math.cos(a) * sp, vy: -Math.sin(a) * sp * 0.8, g: 380,
      size: Math.random() < 0.35 ? 6 : 4, grow: -4, life: 0, max: 0.45 + Math.random() * 0.6,
      color: SPARK[Math.floor(Math.random() * SPARK.length)], alpha: 1, wob: 0, spark: true,
    });
  }
}

// -= Faint wavy haze rising off hot panels =-
function drawHaze(ctx, t) {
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
  fx.last = t;
  if (!fx.emit.length && !fx.parts.length) {
    if (fx.drawn) fx.ctx.clearRect(0, 0, 1920, 1080);
    fx.drawn = false;
    return;
  }
  spawn(dt);
  const ctx = fx.ctx;
  ctx.clearRect(0, 0, 1920, 1080);
  drawHaze(ctx, t);
  fx.parts = fx.parts.filter((p) => (p.life += dt) < p.max);
  for (const p of fx.parts) {
    p.wob += dt * 2.2;
    p.x += (p.vx + (p.spark || p.flash ? 0 : Math.sin(p.wob) * 10)) * dt;
    p.y += p.vy * dt;
    p.vy = p.vy * (1 - dt * 0.35) + (p.g || 0) * dt;
    p.size += p.grow * dt;
    const f = p.life / p.max, s = Math.round(p.size / 2) * 2;
    ctx.globalAlpha = p.alpha * (f < 0.15 ? f / 0.15 : 1 - (f - 0.15) / 0.85);
    ctx.fillStyle = p.color;
    ctx.shadowBlur = p.spark || p.flash ? 12 : 0;
    ctx.shadowColor = p.color;
    ctx.fillRect(Math.round(p.x / 2) * 2 - s / 2, Math.round(p.y / 2) * 2 - s / 2, s, s);
  }
  ctx.globalAlpha = 1;
  ctx.shadowBlur = 0;
  fx.drawn = true;
}
