// --== VARIABLES ==--

const $ = (sel, root = document) => root.querySelector(sel);
let HISTORY = 120;
const TICKS = 54;
const SVG_NS = "http://www.w3.org/2000/svg";
const DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];

let cfg = { refresh_ms: 500, anim_fps: 25, fps_ms: 125, temp_warn: { cpu: 70, gpu: 75 }, temp_hot: { cpu: 85, gpu: 85 } };
let armed = null, armTimer, lastProcs = null, shownProcs = null, procHover = false, lastStats = null;
let scrollPhase = 0, lastSample = 0, lastFrame = 0, sampleNo = 0;
const hist = { fps: [], cpu: [], gpu: [], down: [], up: [], ping: [] };
let fpsLive = 0, fpsApps = [], fpsPin = null;
let LONG = 600, longStart = 0, longCount = 0;
const long = {};

// -= Push to 10 minute history =-
function pushLong(key, value) {
  const list = long[key] || (long[key] = []);
  list.push(value == null ? null : value);
  while (list.length > LONG) list.shift();
}
const peak = { cpuClock: 5000, gpuClock: 2600, cpuFan: 2000, gpuFan: 2400 };
const css = getComputedStyle(document.documentElement);
const colorCache = {};
const color = (name) => colorCache[name] || (colorCache[name] = css.getPropertyValue(name).trim());
const tint = (name, a) => `rgba(${color(name)}, ${a})`;
const THEMES = ["blue", "amber", "green", "white", "red", "purple", "pink", "cyan", "custom"];


// --== HELPERS ==--

// -= Pad number =-
const pad = (n) => String(n).padStart(2, "0");

// -= Safe fixed =-
const fix = (v, d = 0) => (v == null || isNaN(v) ? "--" : Number(v).toFixed(d));

// -= Push to rolling history =-
function push(list, value) {
  list.push(value);
  while (list.length > HISTORY) list.shift();
}

// -= Bytes to readable =-
function bytes(b, unit) {
  if (b == null) return "-";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = unit != null ? unit : 0;
  let v = b / 1024 ** i;
  if (unit == null) while (v >= 1000 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i > 1 ? 1 : 0)} ${units[i]}`;
}

// -= Bytes as GB with one decimal =-
const gb1 = (b) => (b == null ? "-" : `${(b / 1073741824).toFixed(1)} GB`);

// -= Program name without .exe =-
const prog = (name) => (!name ? "-" : name.startsWith("svc:") ? (lastStats?.titles?.[name] || name.slice(4)).toUpperCase() : name.replace(/\.exe$/i, "").toUpperCase());
const short = (name, n = 12) => { const p = prog(name); return p.length > n ? `${p.slice(0, n - 1)}…` : p; };

// -= Set HTML only when it changed =-
function setHTML(el, html) {
  if (el && el._html !== html) { el.innerHTML = html; el._html = html; }
}

// -= Rate split into value and unit =-
function rate(bps) {
  if (bps == null) return ["-", ""];
  const mb = bps / 1048576;
  if (mb >= 1) return [mb.toFixed(1), "MB/s"];
  return [(bps / 1024).toFixed(0), "KB/s"];
}

// -= Level class for a temperature =-
function level(v, warn, hot) {
  if (v == null) return "";
  return v >= hot ? "hot" : v >= warn ? "warn" : "";
}

// -= Set a segmented bar =-
function setBar(bar, pct, cls = "") {
  const i = bar.querySelector("i"), v = Math.max(0, Math.min(100, pct || 0));
  i.style.width = `${v}%`;
  i.className = cls;
  const tip = tipStrength(v).toFixed(2);
  if (bar._tip !== tip) { bar._tip = tip; bar.style.setProperty("--tip", tip); }
}

// -= How hard the lit tip glows: nothing up to half, full at 100 =-
const tipStrength = (pct) => Math.max(0, Math.min(1, (pct - 50) / 50));


// --== GAUGE ==--

// -= Build tick ring =-
function buildGauge(svg) {
  const start = 135, sweep = 270;
  for (let n = 0; n < TICKS; n++) {
    const a = ((start + (sweep * n) / (TICKS - 1)) * Math.PI) / 180;
    const line = document.createElementNS(SVG_NS, "line");
    line.setAttribute("x1", 150 + Math.cos(a) * 120);
    line.setAttribute("y1", 150 + Math.sin(a) * 120);
    line.setAttribute("x2", 150 + Math.cos(a) * 146);
    line.setAttribute("y2", 150 + Math.sin(a) * 146);
    line.setAttribute("stroke", color("--track"));
    svg.appendChild(line);
  }
  tipFilter();
  const tips = document.createElementNS(SVG_NS, "g");
  tips.setAttribute("class", "tips");
  tips.setAttribute("filter", "url(#tipblur)");
  svg.querySelectorAll("line").forEach((l) => { const c = l.cloneNode(); c.setAttribute("stroke", "none"); tips.appendChild(c); });
  svg.appendChild(tips);
}

// -= Shared blur that makes the lit tip of a dial glow =-
function tipFilter() {
  if (document.getElementById("tipblur")) return;
  const host = document.createElementNS(SVG_NS, "svg");
  host.setAttribute("width", "0");
  host.setAttribute("height", "0");
  host.style.position = "absolute";
  host.innerHTML = '<filter id="tipblur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>';
  document.body.appendChild(host);
}

// -= Light the leading lit ticks of a busy dial =-
function drawTips(panel, lit) {
  const g = $(".gauge g.tips", panel);
  if (!g) return;
  const tip = bloom.on ? tipStrength(panel._gCur) : 0;
  const k = tip ? Math.max(2, Math.round(lit * 0.22)) : 0;
  if (k !== panel._tipK || lit !== panel._tipLit) {
    const on = color("--text"), end = color("--ok");
    g.querySelectorAll("line").forEach((l, n) => l.setAttribute("stroke", n >= lit - k && n < lit ? (n === lit - 1 ? end : on) : "none"));
    panel._tipK = k;
    panel._tipLit = lit;
  }
  const o = tip.toFixed(2);
  if (g._o !== o) { g._o = o; g.style.opacity = o; }
}

// -= Light ticks for a value =-
function setGauge(panel, pct, watts) {
  panel._gTarget = pct || 0;
  if (panel._gCur == null) panel._gCur = 0;
  gauges.add(panel);
  if (!cfg.anim_fps) { panel._sweepAt = 0; panel._gCur = panel._gTarget; animGauges(); }
  setText($(".g-watt", panel), watts == null ? "-- W" : `${fix(watts, 1)} W`);
}

// -= Tick of the highest load in the last minute, or -1 =-
function peakTick(list) {
  if (!list || !list.length) return -1;
  const recent = list.slice(-Math.round(60000 / cfg.refresh_ms)).filter((v) => v != null);
  const top = recent.length ? Math.max(...recent) : 0;
  return top > 0 ? Math.max(0, Math.min(TICKS - 1, Math.round((top / 100) * TICKS) - 1)) : -1;
}

// -= Startup sweep: up to full, a short hold, then down to the reading, by ms since it began =-
const SWEEP_UP = 550, SWEEP_HOLD = 120, SWEEP_DOWN = 650;
function sweepValue(e, target) {
  if (e <= 0) return 0;
  if (e < SWEEP_UP) return 100 * (1 - (1 - e / SWEEP_UP) ** 3);
  if (e < SWEEP_UP + SWEEP_HOLD) return 100;
  const t = Math.min(1, (e - SWEEP_UP - SWEEP_HOLD) / SWEEP_DOWN), k = t * t * (3 - 2 * t);
  return 100 + ((target || 0) - 100) * k;
}
const SWEEP_MS = SWEEP_UP + SWEEP_HOLD + SWEEP_DOWN;

// -= Start the sweep on the CPU and GPU dials after a delay =-
function sweepGauges(delay = 0) {
  if (cfg.dial_sweep === false || !cfg.anim_fps) return;
  for (const panel of [$("#cpu"), $("#gpu")]) {
    if (!panel) continue;
    panel._sweepAt = performance.now() + delay;
    if (panel._gTarget == null) panel._gTarget = 0;
    if (panel._gCur == null) panel._gCur = 0;
    gauges.add(panel);
  }
}

// -= Ease every gauge toward its reading =-
const gauges = new Set();
function animGauges() {
  for (const panel of gauges) {
    if (panel.classList.contains("panel-off")) continue;
    const diff = panel._gTarget - panel._gCur;
    if (panel._sweepAt) {
      const e = performance.now() - panel._sweepAt;
      panel._gCur = sweepValue(e, panel._gTarget);
      if (e >= SWEEP_MS) { panel._sweepAt = 0; panel._gVel = 0; panel._gCur = panel._gTarget; }
    } else if (cfg.spring_gauges) {
      panel._gVel = ((panel._gVel || 0) + diff * 0.14) * 0.74;
      panel._gCur = Math.abs(diff) < 0.2 && Math.abs(panel._gVel) < 0.2 ? panel._gTarget : Math.max(0, Math.min(100, panel._gCur + panel._gVel));
    } else {
      panel._gCur = Math.abs(diff) < 0.3 ? panel._gTarget : panel._gCur + diff * 0.2;
    }
    const lit = Math.round((panel._gCur / 100) * TICKS);
    const pk = cfg.peak_ticks === false || panel._sweepAt ? -1 : peakTick(hist[panel.id]);
    if (lit !== panel._gLit || pk !== panel._gPk) {
      const lines = panel.querySelectorAll(".gauge svg > line");
      const on = color("--text"), tip = color("--ok"), off = color("--track"), mark = color("--warn");
      lines.forEach((l, n) => {
        const peakOnly = n === pk && n > lit - 1;
        l.setAttribute("stroke", peakOnly ? mark : n < lit - 1 ? on : n === lit - 1 ? tip : off);
        l.setAttribute("stroke-opacity", peakOnly ? 0.55 : 1);
      });
      panel._gLit = lit;
      panel._gPk = pk;
    }
    drawTips(panel, lit);
    setText($(".g-val", panel), fix(panel._gCur));
  }
}

// -= On the phone view: look only =-
const onPhone = () => document.body.classList.contains("phone");

// -= Send a line to sysmon.log =-
function uiLog(kind, text) {
  if (onPhone()) return;
  if (kind === "event" && !cfg.debug_log) return;
  fetch("/api/log", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ kind, text: String(text).slice(0, 600) }) }).catch(() => {});
}
addEventListener("error", (e) => uiLog("error", `${e.message} @ ${(e.filename || "").split("/").pop()}:${e.lineno}:${e.colno}`));
addEventListener("unhandledrejection", (e) => uiLog("error", `PROMISE ${e.reason?.stack || e.reason}`));

// -= Roll a number toward its reading, or write it at once when rolling is off =-
const rolls = new Map();
function roll(key, value, draw) {
  if (!cfg.roll_numbers || value == null || !cfg.anim_fps) { rolls.delete(key); return draw(value); }
  const r = rolls.get(key);
  if (!r) return rolls.set(key, { cur: value, to: value, draw }), draw(value);
  r.to = value; r.draw = draw;
}

// -= Step every rolling number =-
function animRolls() {
  for (const r of rolls.values()) {
    if (r.cur === r.to) continue;
    const d = r.to - r.cur;
    r.cur = Math.abs(d) <= Math.abs(r.to) * 0.002 + 0.05 ? r.to : r.cur + d * 0.22;
    r.draw(r.cur);
  }
}

// -= Type a new name out letter by letter =-
const typing = new Set();
function typeText(el, text) {
  text = String(text);
  if (el._full === text) return;
  el._full = text;
  if (!cfg.typewriter || !cfg.anim_fps) { typing.delete(el); el.classList.remove("typing"); return setText(el, text); }
  el._i = 0;
  el.classList.add("typing");
  typing.add(el);
}

// -= Step every name being typed =-
function animTyping() {
  for (const el of typing) {
    el._i += Math.max(1, Math.ceil(el._full.length / 8));
    setText(el, el._full.slice(0, el._i));
    if (el._i >= el._full.length) { typing.delete(el); el.classList.remove("typing"); }
  }
}

// -= Fan icons spin with real RPM, scaled so it reads =-
function spinFan(panel, rpm) {
  const g = $(".fan-ico", panel);
  if (!g) return;
  if (cfg.fan_spin === false) rpm = 0;
  const dur = rpm > 0 ? Math.max(0.3, Math.min(4, 1500 / rpm)) : 0;
  const key = Math.round(dur * 10);
  if (g._key === key) return;
  g._key = key;
  if (!dur) { g.getAnimations().forEach((a) => a.pause()); return; }
  const a = g.getAnimations()[0] || g.animate([{ transform: "rotate(0deg)" }, { transform: "rotate(360deg)" }], { duration: 1000, iterations: Infinity });
  a.playbackRate = 1 / dur;
  a.play();
}

// -= Drive R and W lights flicker with real reads and writes =-
function blinkLeds() {
  const off = cfg.drive_leds === false;
  document.querySelectorAll("#disks .disk").forEach((el) => {
    for (const [cls, v] of [["r", el._rd], ["w", el._wr]]) {
      const led = el._leds?.[cls];
      if (!led) continue;
      const p = off ? 0 : v > 0 ? Math.max(0.15, Math.min(0.9, (Math.log10(v) - 3) / 4)) : 0;
      led.classList.toggle("on", Math.random() < p);
    }
  });
}

// -= Faint grid over the screen, brighter and faster with load (runs on the compositor) =-
const bgGrid = { anims: null, v: 0, op: "" };
function driftGrid() {
  const el = $("#bg-grid"), s = lastStats || {};
  const load = Math.max(s.cpu?.load || 0, s.gpu?.load || 0) / 100;
  if (!bgGrid.anims) {
    const inner = el.firstElementChild;
    bgGrid.anims = [
      el.animate([{ transform: "translateX(0)" }, { transform: "translateX(64px)" }], { duration: 16000, iterations: Infinity }),
      inner.animate([{ transform: "translateY(0)" }, { transform: "translateY(64px)" }], { duration: 16000 / 0.6, iterations: Infinity }),
    ];
  }
  const v = 4 + load * 36;
  if (Math.abs(v - bgGrid.v) > 0.05) {
    bgGrid.v = v;
    for (const a of bgGrid.anims) a.playbackRate = v / 4;
  }
  const op = (0.015 + load * 0.045).toFixed(3);
  if (op !== bgGrid.op) el.style.opacity = bgGrid.op = op;
}

// -= Thin cursor sweeping a graph =-
function sweep(ctx, w, h, t, period = 4000) {
  const x = Math.round(((t % period) / period) * w) + 0.5;
  const g = ctx.createLinearGradient(x - 40, 0, x, 0);
  g.addColorStop(0, tint("--glow-rgb", 0));
  g.addColorStop(1, tint("--glow-rgb", 0.06));
  ctx.fillStyle = g;
  ctx.fillRect(x - 40, 0, 40, h);
  ctx.strokeStyle = tint("--glow-rgb", 0.25);
  ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
}

// -= Set text only when it changed =-
function setText(el, text) {
  if (el && el.textContent !== String(text)) el.textContent = text;
}


// --== CANVAS GRAPHS ==--

// -= Size canvas to its box =-
let sizeEpoch = 0;
addEventListener("resize", () => sizeEpoch++);
const canvasWatch = typeof ResizeObserver === "function" ? new ResizeObserver((list) => { for (const e of list) e.target._w = 0; redrawNow(); }) : null;

// -= Redraw graphs in the same frame their box changed size, so nothing is ever shown stretched =-
function redrawNow() {
  if (!lastStats) return;
  drawGraphs(lastStats.fps?.hz);
  if (typeof detailOpen === "function" && detailOpen() && typeof drawDetailCards === "function") drawDetailCards();
}
const dropCanvases = (el) => { if (canvasWatch) el.querySelectorAll("canvas").forEach((cv) => canvasWatch.unobserve(cv)); };
function fitCanvas(cv) {
  if (!cv._watched && canvasWatch) { cv._watched = true; canvasWatch.observe(cv); }
  if (cv._epoch !== sizeEpoch || !cv._w) { cv._w = cv.clientWidth; cv._h = cv.clientHeight; cv._epoch = sizeEpoch; }
  const w = cv._w, h = cv._h;
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  return cv.getContext("2d");
}

// -= Draw grid =-
function grid(ctx, w, h, step) {
  ctx.strokeStyle = tint("--glow-rgb", 0.07);
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = w; x > 0; x -= step) { ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, h); }
  for (let y = h; y > 0; y -= step) { ctx.moveTo(0, y + 0.5); ctx.lineTo(w, y + 0.5); }
  ctx.stroke();
}

// -= Draw a line series (mode 0 main, 1 live popout, 2 saved history) =-
function series(ctx, w, h, data, max, stroke, fill, span = HISTORY, mode = 0) {
  if (!data.length) return;
  if (fill && cfg.graph_style && cfg.graph_style !== "line") return bars(ctx, w, h, data, max, stroke, span, mode, cfg.graph_style === "blocks");
  const dx = w / (span - 1);
  const x0 = w - (data.length - 1) * dx - (mode < 2 ? scrollPhase : 0) * dx;
  const pts = [];
  let lastY = h;
  data.forEach((v, n) => {
    if (v == null && mode) { if (pts.length && pts.at(-1)) pts.push(null); return; }
    lastY = h - 3 - (Math.min(v || 0, max) / max) * (h - 8);
    pts.push([x0 + n * dx, lastY]);
  });
  if (pts.length && !pts.at(-1)) pts.pop();
  if (!pts.length) return;
  if (mode < 2) pts.push([w, lastY]);
  ctx.beginPath();
  pts.forEach((p, i) => { if (p) (i && pts[i - 1]) ? ctx.lineTo(...p) : ctx.moveTo(...p); });
  ctx.strokeStyle = stroke;
  ctx.globalAlpha = 0.18;
  ctx.lineWidth = 6;
  ctx.stroke();
  ctx.globalAlpha = 1;
  ctx.lineWidth = 2;
  ctx.stroke();
  const holes = pts.map((p, i) => (p ? null : [pts[i - 1], pts[i + 1]])).filter(Boolean);
  if (holes.length) {
    ctx.beginPath();
    holes.forEach(([a, b]) => { ctx.moveTo(...a); ctx.lineTo(...b); });
    ctx.setLineDash([3, 6]);
    ctx.globalAlpha = 0.4;
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
  }
  if (fill) {
    const solid = pts.filter(Boolean);
    ctx.beginPath();
    solid.forEach((p, i) => (i ? ctx.lineTo(...p) : ctx.moveTo(...p)));
    ctx.lineTo(solid.at(-1)[0], h);
    ctx.lineTo(solid[0][0], h);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
  }
}

// -= The same data as columns, each one the highest reading of its slice =-
function bars(ctx, w, h, data, max, stroke, span, mode, blocks) {
  const dx = w / (span - 1), per = Math.max(1, Math.round((blocks ? 12 : 8) / dx)), bw = per * dx, cell = 7;
  const x0 = w - (data.length - 1) * dx - (mode < 2 ? scrollPhase : 0) * dx;
  const base = (mode < 2 ? sampleNo : 0) - data.length + 1;
  ctx.fillStyle = stroke;
  for (let n = 0; n < data.length;) {
    const slot = Math.floor((base + n) / per), start = n;
    let top = null;
    for (; n < data.length && Math.floor((base + n) / per) === slot; n++) if (data[n] != null && (top == null || data[n] > top)) top = data[n];
    if (top == null) continue;
    const x = x0 + (slot * per - base) * dx, bh = (Math.min(Math.max(top, 0), max) / max) * (h - 8);
    if (blocks) {
      const count = Math.max(1, Math.round(bh / cell));
      for (let k = 0; k < count; k++) {
        ctx.globalAlpha = k === count - 1 ? 1 : 0.4;
        ctx.fillRect(x, h - 1 - (k + 1) * cell, bw - 3, cell - 2);
      }
    } else {
      ctx.globalAlpha = 0.28;
      ctx.fillRect(x, h - 3 - bh, bw - 2, bh + 3);
      ctx.globalAlpha = 1;
      ctx.fillRect(x, h - 3 - bh, bw - 2, 2);
    }
  }
  ctx.globalAlpha = 1;
}

// -= Canvas font in the theme font =-
let fontFamily = null;
const canvasFont = (px) => `${px}px ${fontFamily || (fontFamily = getComputedStyle(document.body).fontFamily)}`;

// -= Scale value at the top left =-
function scaleText(ctx, text, px = 16, y = 4) {
  ctx.font = canvasFont(px);
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  ctx.fillStyle = color("--dim");
  ctx.fillText(text, 6, y);
}

// -= Mark and label the highest point =-
function peakLabel(ctx, w, h, data, max, fmt, stroke, span = HISTORY, px = 16) {
  let best = -1, val = -Infinity;
  data.forEach((v, n) => { if (v != null && v > val) { val = v; best = n; } });
  if (best < 0 || val <= 0) return;
  const dx = w / (span - 1);
  const x = w - (data.length - 1 - best) * dx - scrollPhase * dx;
  const y = h - 3 - (Math.min(val, max) / max) * (h - 8);
  ctx.fillStyle = stroke;
  ctx.fillRect(x - 3, y - 3, 6, 6);
  ctx.font = canvasFont(px);
  const text = fmt(val);
  const tw = ctx.measureText(text).width;
  const tx = Math.min(Math.max(x - tw / 2, 2), w - tw - 2);
  const below = y < px + 8;
  ctx.textAlign = "left";
  ctx.textBaseline = below ? "top" : "bottom";
  ctx.fillStyle = "rgba(0, 0, 0, 0.7)";
  ctx.fillRect(tx - 3, below ? y + 6 : y - px - 8, tw + 6, px + 2);
  ctx.fillStyle = stroke;
  ctx.fillText(text, tx, below ? y + 7 : y - 6);
}

// -= Redraw all graphs =-
function drawGraphs(hz) {
  if (!$(".p-fps").classList.contains("panel-off")) drawFpsHistory(hz);
  drawLoadHistory();
  if (!$(".p-net").classList.contains("panel-off")) drawNetHistory();
}

function drawFpsHistory(hz) {
  const fcv = $("#fps-graph"), fctx = fitCanvas(fcv);
  const fmax = Math.max(60, hz || 0, ...hist.fps.map((v) => v || 0)) * 1.1;
  setText($("#fps-max"), Math.round(fmax));
  fctx.clearRect(0, 0, fcv.width, fcv.height);
  grid(fctx, fcv.width, fcv.height, 16);
  if (hz) {
    const y = fcv.height - 3 - (hz / fmax) * (fcv.height - 8);
    fctx.setLineDash([12, 4]);
    fctx.strokeStyle = "rgba(255, 224, 176, 0.35)";
    fctx.beginPath(); fctx.moveTo(0, y); fctx.lineTo(fcv.width, y); fctx.stroke();
    fctx.setLineDash([]);
  }
  series(fctx, fcv.width, fcv.height, hist.fps, fmax, color("--ok"), tint("--accent-rgb", 0.06));
  peakLabel(fctx, fcv.width, fcv.height, hist.fps, fmax, (v) => `${fix(v)} FPS`, color("--ok"));
  sweep(fctx, fcv.width, fcv.height, performance.now(), 5000);

}

function drawLoadHistory() {
  for (const id of ["cpu", "gpu"]) {
    if ($("#" + id).classList.contains("panel-off")) continue;
    const cv = $(`#${id} .spark canvas`), ctx = fitCanvas(cv);
    ctx.clearRect(0, 0, cv.width, cv.height);
    grid(ctx, cv.width, cv.height, 16);
    const full = 100 * (cv.height - 8) / (cv.height - 30);
    ctx.fillStyle = tint("--glow-rgb", 0.18);
    ctx.fillRect(0, 26, cv.width, 1);
    series(ctx, cv.width, cv.height, hist[id], full, color("--text"), tint("--glow-rgb", 0.08));
    scaleText(ctx, "100% // 120S", 14, 2);
    sweep(ctx, cv.width, cv.height, performance.now() + (id === "gpu" ? 1500 : 0), 5000);
    const pk = Math.max(0, ...hist[id].filter((v) => v != null));
    setText($(`#${id} .pk`), `PEAK ${fix(pk)}%`);
  }

}

function drawNetHistory() {
  const ncv = $("#net-graph"), nctx = fitCanvas(ncv);
  const pmax = Math.max(50, ...hist.ping.map((v) => v || 0)) * 1.2;
  const nmax = Math.max(131072, ...hist.down, ...hist.up) * 1.1;
  nctx.clearRect(0, 0, ncv.width, ncv.height);
  grid(nctx, ncv.width, ncv.height, 16);
  series(nctx, ncv.width, ncv.height, hist.down, nmax, color("--ok"), tint("--accent-rgb", 0.06));
  series(nctx, ncv.width, ncv.height, hist.up, nmax, color("--up"), null);
  nctx.setLineDash([6, 4]);
  series(nctx, ncv.width, ncv.height, hist.ping, pmax, "rgba(255, 224, 176, 0.7)", null);
  nctx.setLineDash([]);
  scaleText(nctx, `${rate(nmax).join(" ")} // PING ${fix(pmax)} ms`, 15);
  const nPeak = Math.max(...hist.down) >= Math.max(...hist.up) ? [hist.down, color("--ok")] : [hist.up, color("--up")];
  peakLabel(nctx, ncv.width, ncv.height, nPeak[0], nmax, (v) => rate(v).join(" "), nPeak[1], HISTORY, 15);
  sweep(nctx, ncv.width, ncv.height, performance.now() + 3000, 5000);
}


// --== RENDER ==--

// -= Clock tick =-
function tickClock() {
  const d = new Date();
  setText($("#hhmm"), `${pad(d.getHours())}:${pad(d.getMinutes())}`);
  setText($("#ss"), pad(d.getSeconds()));
  setText($("#date"), `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`);
  setText($("#day"), DAYS[d.getDay()]);
}

// -= Clock style duration from ms =-
function clockDur(ms) {
  const t = Math.floor((ms || 0) / 1000);
  return `${Math.floor(t / 3600)}:${pad(Math.floor((t % 3600) / 60))}:${pad(t % 60)}`;
}

// -= Level class for a missed frame percent =-
const lagLvl = (pct) => (pct >= 2 ? "hot" : pct >= 0.5 ? "warn" : "");

// -= OBS state text and class =-
function obsState(o) {
  if (o?.status === "auth") return ["WRONG PASSWORD", "warn"];
  if (o.reconnecting) return ["RECONNECTING", "warn"];
  if (o.live) return [`● LIVE ${clockDur(o.live_ms)}`, "hot"];
  if (o.rec) return [o.paused ? `● PAUSED ${clockDur(o.rec_ms)}` : `● REC ${clockDur(o.rec_ms)}`, o.paused ? "warn" : "hot"];
  return ["READY", "ok"];
}

// -= Time until the recording drive fills, and how urgent that is =-
const leftDur = (s) => (s >= 360000 ? `${fix(s / 86400)} DAYS` : s >= 3600 ? `${Math.floor(s / 3600)} H ${Math.floor((s % 3600) / 60)} M` : `${Math.max(0, Math.floor(s / 60))} MIN`);
const leftLvl = (o) => (o?.rec && o.rec_left_s != null ? (o.rec_left_s < 600 ? "hot" : o.rec_left_s < 1800 ? "warn" : "") : "");

// -= OBS rows in the clock panel =-
function renderObs(o) {
  const on = o?.status === "on", show = on || o?.status === "auth";
  $(".clock-side").classList.toggle("obs", show);
  if (!show) return;
  const [txt, cls] = obsState(o);
  const st = $("#obs-state");
  setText(st, txt);
  st.className = `v ${cls}`;
  const html = (el, h) => { if (el._html !== h) { el.innerHTML = h; el._html = h; } };
  html($("#obs-lag"), on ? `R <b class="${lagLvl(o.render_pct)}">${fix(o.render)}</b> // E <b class="${lagLvl(o.encode_pct)}">${fix(o.encode)}</b>` : "-");
  const space = on && o.rec && !o.live;
  setText($("#obs-drop").previousElementSibling, space ? "SPACE" : "DROPPED");
  if (space) return html($("#obs-drop"), o.rec_left_s != null ? `<b class="${leftLvl(o)}">${leftDur(o.rec_left_s)} LEFT</b>` : `<b class="dim">${o.paused ? "PAUSED" : "MEASURING"}</b>`);
  html($("#obs-drop"), on && o.live ? `<b class="${lagLvl(o.drop_pct)}">${fix(o.drop)} (${fix(o.drop_pct, 1)}%)</b>` : '<b class="dim">NOT LIVE</b>');
}

// -= Parsec tag in the header, toast when a watched friend comes on =-
let parsecSeen = null;
function renderParsecTag(p) {
  const el = $("#parsec-btn"), up = (p?.up || []).map((u) => u.user);
  const lost = p?.status === "expired";
  setText($(".tb-txt", el), up.length ? `${up.join(", ").toUpperCase()} ON` : lost ? "LOGIN" : "");
  el.dataset.tip = up.length ? `PARSEC // ${up.length} ON (P)` : lost ? "PARSEC // LOG IN AGAIN (P)" : "PARSEC (P)";
  el.classList.toggle("on", up.length > 0);
  el.classList.toggle("warn", lost);
  el.classList.toggle("dim", !up.length && !lost);
  if (parsecSeen) (p?.up || []).filter((u) => !parsecSeen.has(u.user)).forEach((u) => toast(`${u.user.toUpperCase()} IS ON PARSEC`, u.host.toUpperCase()));
  parsecSeen = new Set(up);
}

// -= Uptime string =-
function uptime(sec) {
  if (sec == null) return "-";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return d ? `${d}D ${pad(h)}H ${pad(m)}M` : `${pad(h)}H ${pad(m)}M`;
}

// -= CPU or GPU panel =-
function renderHw(id, data, warn, hot) {
  const panel = $(`#${id}`);
  panel.classList.toggle("na", !data);
  if (!data) return;
  setText($(`#${id}-name`), (data.name || id).toUpperCase());
  const tk = $('.row[data-k="temp"] .k', panel);
  const throt = !!data.throttle && cfg.show_throttle !== false;
  setText(tk, throt ? "THROTTLING" : "TEMPERATURE");
  tk.classList.toggle("throt", throt);
  setGauge(panel, data.load, data.power);
  spinFan(panel, data.fan);
  push(hist[id], data.load);

  const clockKey = `${id}Clock`, fanKey = `${id}Fan`;
  if (data.clock > peak[clockKey]) peak[clockKey] = data.clock;
  if (data.fan > peak[fanKey]) peak[fanKey] = data.fan;

  const rows = {
    temp: [data.temp, `${fix(data.temp)}°C`, level(data.temp, warn, hot)],
    clock: [(data.clock / peak[clockKey]) * 100, `${fix(data.clock)} MHz`, "info"],
    fan: [(data.fan / peak[fanKey]) * 100, data.fan == null ? "-- RPM" : `${fix(data.fan)} RPM`, "info"],
  };
  for (const [k, [pct, text, cls]] of Object.entries(rows)) {
    const row = $(`.row[data-k="${k}"]`, panel);
    setBar($(".bar", row), pct, cls);
    const raw = { temp: data.temp, clock: data.clock, fan: data.fan }[k];
    const unit = { temp: "°C", clock: " MHz", fan: " RPM" }[k];
    if (raw == null) setText($(".v", row), text);
    else roll(`${id}.${k}`, raw, (v) => setText($(".v", row), `${fix(v)}${unit}`));
  }
  if (rowHover?.id === id) markRow(data);
}

// --== ROW HOVER MARKS ==--

let rowHover = null;
const ROW_LONG = { temp: "temp", clock: "clock", fan: "rpm" };

// -= Lowest, average and highest of the last 10 minutes as marks on the hovered bar, with the sensor's name =-
function markRow(data) {
  const { id, k, row } = rowHover, list = (long[`${id}.${ROW_LONG[k]}`] || []).filter((v) => v != null);
  const pct = (v) => k === "temp" ? v : (v / peak[`${id}${k === "clock" ? "Clock" : "Fan"}`]) * 100;
  const bar = $(".bar", row);
  if (!bar.querySelector(".mk")) bar.insertAdjacentHTML("beforeend", '<b class="mk lo"></b><b class="mk hi"></b><b class="mk avg"></b>');
  let hv = $(".hv", row);
  if (!hv) { $(".k", row).insertAdjacentHTML("afterend", '<span class="hv"></span>'); hv = $(".hv", row); }
  const src = data?.src?.[k] || { temp: "TEMPERATURE", clock: "CLOCK", fan: "FAN" }[k];
  row.classList.add("hov");
  if (!hv.firstChild) hv.innerHTML = '<i class="hn"></i><i class="hs"></i>';
  setText(hv.firstChild, src);
  if (list.length < 2) { bar.classList.remove("marked"); setText(hv.lastChild, ""); return; }
  const lo = Math.min(...list), hi = Math.max(...list), avg = list.reduce((a, b) => a + b, 0) / list.length;
  for (const [cls, v] of [["lo", lo], ["hi", hi], ["avg", avg]]) bar.querySelector(`.mk.${cls}`).style.left = `${Math.max(0, Math.min(100, pct(v)))}%`;
  bar.classList.add("marked");
  setText(hv.lastChild, `LO ${fix(lo)} AVG ${fix(avg)} HI ${fix(hi)}`);
}

// -= Start or stop marks as the mouse moves over the CPU and GPU rows =-
function onRowHover(e) {
  const row = e.target.closest(".p-cpu .row[data-k], .p-gpu .row[data-k]");
  if (row === rowHover?.row) return;
  if (rowHover) { rowHover.row.classList.remove("hov"); $(".bar", rowHover.row).classList.remove("marked"); }
  rowHover = row ? { id: row.closest(".panel").id, k: row.dataset.k, row } : null;
  if (rowHover) markRow(lastStats?.[rowHover.id]);
}

// -= Top RAM user and fastest riser =-
function renderProcs(p, total, force = false) {
  lastProcs = [p, total];
  if (!force && (armed || procHover) && shownProcs) return;
  shownProcs = [p, total];
  const frozen = new Set(p.suspended || []);
  const hungs = new Set((lastStats?.hung || []).map((h) => h.name));
  const tag = (el, name) => {
    el.dataset.name = name || "";
    el.classList.toggle("susp", !!name && frozen.has(name));
    el.classList.toggle("hung", !!name && hungs.has(name));
    el.classList.toggle("armed", !!name && armed === name);
    return name && armed === name ? `KILL ${prog(name)}?` : prog(name);
  };
  typeText($("#p-top"), tag($("#p-top"), p.top));
  setIcon($("#p-top-icon"), p.top);
  setText($("#p-top-v"), p.top ? bytes(p.top_bytes) : "-");
  setBar($(".p-proc .bar"), total ? (p.top_bytes / total) * 100 : 0, "info");
  const rising = p.rise && p.rise_bytes >= 1048576;
  setIcon($("#p-rise-icon"), rising ? p.rise : null);
  typeText($("#p-rise"), rising ? tag($("#p-rise"), p.rise) : (tag($("#p-rise"), null), "STABLE"));
  $("#p-rise").classList.toggle("dim", !rising);
  setText($("#p-rise-v"), rising ? `+${bytes(p.rise_bytes)}` : "NO GROWTH");
  $("#p-rise-v").classList.toggle("up", rising);
  $("#p-rise-v").classList.toggle("dim", !rising);
  setText($("#p-rise-t"), rising && p.rise_total ? bytes(p.rise_total) : "");
  $("#p-list").innerHTML = (p.list || []).slice(1, 5).map((x) => {
    const cls = [frozen.has(x.name) ? "susp" : "", hungs.has(x.name) ? "hung" : "", armed === x.name ? "armed" : ""].join(" ");
    const label = armed === x.name ? `KILL ${prog(x.name)}?` : prog(x.name);
    return `<div class="${cls}" data-name="${x.name.replace(/"/g, "")}"><span>${label}</span><span>${bytes(x.bytes)}</span></div>`;
  }).join("");
}

// -= Show a program's own icon; hidden until it loads, and when it has none =-
function setIcon(el, name) {
  if (cfg.icons === false) name = null;
  if (el.dataset.name === (name || "")) return;
  el.dataset.name = name || "";
  el.classList.remove("on");
  if (name) el.src = `/api/icon?name=${encodeURIComponent(name)}`;
}

// -= Click a program twice to kill it =-
async function onProcClick(e) {
  if (onPhone()) return;
  const el = e.target.closest("[data-name]");
  const name = el?.dataset.name;
  if (!name) return;
  clearTimeout(armTimer);
  if (armed !== name) {
    armed = name;
    armTimer = setTimeout(() => { armed = null; if (lastProcs) renderProcs(...lastProcs, true); }, 3000);
    if (shownProcs) renderProcs(...shownProcs, true);
    return;
  }
  armed = null;
  try {
    const res = await fetch("/api/kill", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" },
      body: JSON.stringify({ name }),
    });
    const r = await res.json();
    if (r.ok) toast(r.quit ? "CLOSING MERSYSMON" : `KILLED ${prog(name)}`, `${r.killed} PROCESS${r.killed === 1 ? "" : "ES"}${r.denied ? ` // ${r.denied} DENIED` : ""}`);
    else toast(`COULD NOT KILL ${prog(name)}`, r.error || "");
  } catch {
    toast(`COULD NOT KILL ${prog(name)}`, "NO LINK");
  }
  if (lastProcs) renderProcs(...lastProcs, true);
}

// -= Per-thread bars and top CPU user =-
function renderCpuExtras(c) {
  const box = $("#cpu-threads"), t = c.threads || [];
  if (box.children.length !== t.length) box.innerHTML = t.map(() => "<i><b></b></i>").join("");
  t.forEach((v, i) => {
    const b = box.children[i].firstChild;
    b.style.height = `${Math.min(100, v)}%`;
    b.className = v >= 90 ? "hot" : v >= 70 ? "warn" : "";
  });
  topUser("#cpu-top", c.users);
}

// -= Top program in a spark label =-
function topUser(sel, users) {
  const u = (users || []).find((x) => x.pct >= 0.5);
  setHTML($(sel), u ? `TOP <b>${short(u.name)}</b> ${fix(u.pct)}% // ` : "");
}

// -= Ping readout =-
function renderPing(list) {
  $("#net-ping").innerHTML = list.map((p) => {
    const cls = p.ms == null ? "down" : p.ms >= 80 ? "bad" : "";
    const lvl = !p.loss ? "" : p.loss >= 10 ? "hot" : "warn";
    const loss = p.loss == null ? "" : `<i class="${lvl}" title="lost in the last minute">${fix(p.loss)}%</i>`;
    return `<span>PING ${esc(p.name)} <b class="${cls}">${p.ms == null ? "LOST" : p.ms < 0.1 ? "<1 ms" : `${fix(p.ms, p.ms < 10 ? 1 : 0)} ms`}</b>${loss}</span>`;
  }).join("");
  const last = list[list.length - 1];
  push(hist.ping, last ? last.ms : null);
}

// -= Breathing border as an opacity-only overlay, so it never repaints the panel =-
function breathGlow(panel, lvl) {
  let g = panel._glow;
  if (!g) {
    if (!lvl) return;
    g = panel._glow = document.createElement("div");
    g.className = "breath-glow";
    $("#screen").appendChild(g);
  }
  if (g._lvl === lvl) return;
  g._lvl = lvl;
  if (lvl) {
    const b = stageBox(panel);
    Object.assign(g.style, { left: `${b.x}px`, top: `${b.y}px`, width: `${b.w}px`, height: `${b.h}px` });
  }
  g.className = `breath-glow ${lvl}`;
}

// -= Move every breathing border back onto its panel after the layout changes =-
function placeGlows() {
  for (const panel of document.querySelectorAll("#screen .panel")) {
    const g = panel._glow;
    if (!g || !g._lvl || typeof stageBox !== "function") continue;
    const b = stageBox(panel);
    Object.assign(g.style, { left: `${b.x}px`, top: `${b.y}px`, width: `${b.w}px`, height: `${b.h}px` });
  }
}

// -= Header tag for programs that stopped responding or got suspended =-
function renderHung(s) {
  const all = [...(cfg.show_frozen === false ? [] : s.hung || []).map((h) => `${prog(h.name)} FROZEN ${h.secs}S`), ...(s.procs?.suspended || []).map((n) => `${prog(n)} SUSPENDED`)];
  setText($("#hung"), all.length ? `[ ! ${all[0]}${all.length > 1 ? ` +${all.length - 1}` : ""} ]` : "");
  $("#hung").title = all.join("\n");
  gotNote(s.note);
  gotSetup(s.setup, s.lhm);
  setText($("#ver"), s.app?.version ? s.app.version.toUpperCase() : "");
  setText($("#update"), s.app?.newer ? `[ UPDATE ${s.app.latest.toUpperCase()} ]` : "");
  const weak = cfg.batteries !== false ? (s.batteries || []).filter((b) => b.pct <= 30 && !b.plugged).sort((x, y) => x.pct - y.pct) : [];
  setText($("#batt"), weak.length ? `[ ${weak[0].name.toUpperCase().slice(0, 18)} ${weak[0].pct}%${weak.length > 1 ? ` +${weak.length - 1}` : ""} ]` : "");
  $("#batt").classList.toggle("low", !!weak.length && weak[0].pct <= 15);
  $("#host").classList.toggle("gone", all.length > 0);
}

// -= Pulse panels past their limits =-
function renderAlerts(s) {
  const a = cfg.alerts || {}, out = [];
  const flag = (sel, on, text) => { $(sel)?.classList.toggle("alerting", !!on); if (on) out.push(text); };
  flag("#cpu", s.cpu?.temp >= (a.cpu_temp ?? 90), `CPU ${fix(s.cpu?.temp)}°C`);
  flag("#gpu", s.gpu?.temp >= (a.gpu_temp ?? 85), `GPU ${fix(s.gpu?.temp)}°C`);
  const over = a.commit && s.ram?.commit_pct >= a.commit;
  flag(".p-ram", s.ram?.load >= (a.ram ?? 90) || over, over ? `COMMIT ${fix(s.ram.commit_pct)}%` : `RAM ${fix(s.ram?.load)}%`);
  const full = (s.disks || []).filter((d) => d.pct >= (a.disk_full ?? 97));
  flag(".p-disk", full.length, `${full.map((d) => d.mount.slice(0, 2)).join(" ")} FULL`);
  const lossy = a.ping_loss ? (s.net?.ping || []).filter((p) => p.loss >= a.ping_loss && (p.sent ?? 10) >= 10) : [];
  flag(".p-net", lossy.length, `PING LOSS ${lossy.map((p) => p.name).join(" ")}`);
  if (leftLvl(s.obs) === "hot") out.push(`RECORDING SPACE ${leftDur(s.obs.rec_left_s)}`);
  setText($("#alert"), out.length ? `[ ALERT: ${out.join(" // ")} ]` : "");
  const on = cfg.breathe;
  const breathe = (sel, lvl) => {
    const el = $(sel);
    if (!el) return;
    el.classList.toggle("breath-warn", on && lvl === "warn");
    el.classList.toggle("breath-hot", on && lvl === "hot");
    breathGlow(el, on && !el.classList.contains("alerting") ? lvl : "");
  };
  const lv = (v, w, h) => (v == null ? "" : v >= h ? "hot" : v >= w ? "warn" : "");
  breathe("#cpu", lv(s.cpu?.temp, cfg.temp_warn.cpu, cfg.temp_hot.cpu));
  breathe("#gpu", lv(s.gpu?.temp, cfg.temp_warn.gpu, cfg.temp_hot.gpu));
  breathe(".p-ram", lv(s.ram?.load, 75, 90));
  breathe(".p-disk", lv(Math.max(0, ...(s.disks || []).map((d) => d.pct || 0)), 90, a.disk_full ?? 97));
}

// -= Packets streaming past the NET arrows =-
const netFlow = { down: 0, up: 0, dots: { down: [], up: [] }, last: 0, acc: { down: 0, up: 0 } };
function drawFlow(t) {
  const off = cfg.packet_flow === false;
  if (off && netFlow.off) return;
  netFlow.off = off;
  const dt = Math.min(0.2, (t - (netFlow.last || t)) / 1000);
  netFlow.last = t;
  document.querySelectorAll(".rate .flow").forEach((cv) => {
    const dir = cv.dataset.dir, ctx = fitCanvas(cv), w = cv.width, h = cv.height;
    const bps = netFlow[dir], mag = bps > 0 ? Math.max(0, Math.log10(bps) - 2) : 0;
    const dots = netFlow.dots[dir];
    if (off) dots.length = 0;
    netFlow.acc[dir] = off ? 0 : netFlow.acc[dir] + mag * mag * 1.6 * dt;
    while (netFlow.acc[dir] >= 1) {
      netFlow.acc[dir] -= 1;
      if (dots.length < 40) dots.push({ x: 8 + Math.random() * (w - 16), y: dir === "down" ? -4 : h + 4, v: 30 + mag * 22 + Math.random() * 20 });
    }
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = color(dir === "down" ? "--ok" : "--up");
    for (let i = dots.length - 1; i >= 0; i--) {
      const d = dots[i];
      d.y += (dir === "down" ? 1 : -1) * d.v * dt;
      if (d.y < -6 || d.y > h + 6) { dots.splice(i, 1); continue; }
      const edge = Math.min(d.y, h - d.y) / (h * 0.3);
      ctx.globalAlpha = Math.max(0, Math.min(0.75, edge));
      ctx.fillRect(Math.round(d.x), Math.round(d.y), 3, 3);
    }
    ctx.globalAlpha = 1;
  });
}

// -= Fill the 10 minutes before launch from saved history =-
async function seedLong(tries = 3) {
  let h;
  try { h = await (await fetch("/api/history?range=10m", { cache: "no-store" })).json(); }
  catch { if (tries > 1) setTimeout(() => seedLong(tries - 1), 10000); return; }
  const gap = LONG - Math.min(longCount, LONG);
  if (!gap) return;
  const first = h.end - h.n * h.step, ms = cfg.refresh_ms || 1000;
  Object.keys(h.series).filter((k) => k.startsWith("fpsapp.") && !long[k]).forEach((k) => { long[k] = Array(Math.min(longCount, LONG)).fill(null); });
  Object.keys(long).forEach((key) => {
    const src = h.series[key];
    if (!src) return;
    const seed = Array.from({ length: gap }, (_, j) => {
      const f = ((longStart - (gap - j) * ms) / 1000 - first) / h.step - 0.5, i = Math.floor(f);
      const a = src[i], b = src[i + 1];
      if (a == null || b == null) return a ?? (f - i > 0.5 ? b : null) ?? null;
      return a + (b - a) * (f - i);
    });
    if (!seed.some((v) => v != null)) return;
    const pad = Array(Math.max(0, Math.min(longCount, LONG) - long[key].length)).fill(null);
    long[key] = seed.concat(pad, long[key]).slice(-LONG);
  });
}

// -= Feed 10 minute history =-
function recordLong(s) {
  if (!longCount++) { longStart = Date.now(); setTimeout(seedLong, 1500); }
  recordProgs(s);
  const c = s.cpu || {}, g = s.gpu || {}, n = s.net || {};
  pushLong("cpu.load", c.load); pushLong("cpu.temp", c.temp); pushLong("cpu.clock", c.clock); pushLong("cpu.power", c.power); pushLong("cpu.cool", c.cool); pushLong("gpu.cool", g.cool);
  pushLong("gpu.load", g.load); pushLong("gpu.temp", g.temp); pushLong("gpu.clock", g.clock); pushLong("gpu.power", g.power);
  pushLong("cpu.rpm", c.fan); pushLong("gpu.rpm", g.fan);
  if (typeof pushFans === "function") pushFans(s);
  pushLong("gpu.hot", g.hotspot); pushLong("gpu.fan", g.fan_pct); pushLong("gpu.mem", g.mem_clock); pushLong("gpu.enc", g.enc); pushLong("gpu.dec", g.dec);
  pushLong("net.down", n.down); pushLong("net.up", n.up);
  pushLong("fps", s.fps?.status === "on" ? s.fps.fps ?? 0 : null);
  const o = s.obs?.status === "on" ? s.obs : {};
  pushLong("obs.render", o.render_ps); pushLong("obs.encode", o.encode_ps); pushLong("obs.drop", o.drop_ps);
  pushLong("obs.kbps", o.kbps); pushLong("obs.cpu", o.cpu); pushLong("obs.frame", o.frame_ms);
  const r = s.ram || {};
  pushLong("ram.load", r.load); pushLong("ram.used", r.used); pushLong("ram.swap", r.swap_used); pushLong("ram.commit", r.commit_used);
  (n.ping || []).forEach((p) => pushLong(`ping.${p.name}`, p.ms));
  const apps = Object.fromEntries(((s.fps || {}).apps || []).filter((a) => a.fps >= 1).slice(0, 8).map((a) => [`fpsapp.${a.name}`, a.fps]));
  for (const k of Object.keys(apps)) if (!long[k]) long[k] = Array(Math.min(longCount - 1, LONG)).fill(null);
  for (const k of Object.keys(long)) if (k.startsWith("fpsapp.")) {
    pushLong(k, apps[k] ?? 0);
    if (!long[k].some((v) => v > 0)) delete long[k];
  }
  (s.disks || []).forEach((d) => {
    const k = d.mount.slice(0, 2);
    pushLong(`disk.${k}.act`, d.active); pushLong(`disk.${k}.read`, d.read); pushLong(`disk.${k}.write`, d.write); pushLong(`disk.${k}.used`, d.used);
  });
}

// -= Each program's own CPU, GPU, memory, network and disk per reading, for SHOW ONLY THIS PROGRAM =-
const progLog = [];
function recordProgs(s) {
  const row = new Map(), at = (n) => row.get(n) || row.set(n, [0, 0, null, 0, 0, 0, 0]).get(n);
  for (const u of s.cpu?.users || []) at(u.name)[0] = u.pct;
  for (const u of s.gpu?.users || []) at(u.name)[1] = u.pct;
  for (const u of s.net?.users || []) { const r = at(u.name); r[3] = u.down; r[4] = u.up; }
  for (const u of s.io_users || []) { const r = at(u.name); r[5] = u.read; r[6] = u.write; }
  if (typeof onlyProg === "string") at(onlyProg);
  for (const x of s.procs?.all || []) if (row.has(x.name)) row.get(x.name)[2] = x.bytes;
  progLog.push(row);
  if (progLog.length > LONG) progLog.shift();
}

// -= MerSysmon's own share of the PC and how long each update takes =-
function renderSelf(m) {
  const cpu = m.cpu == null ? "--" : `${fix(m.cpu, m.cpu < 10 ? 1 : 0)}%`;
  setText($("#self-use"), `${cpu} CPU // ${bytes(m.mem)} // ${fix(m.ms)} MS`);
  $("#self-row").classList.toggle("warn", m.cpu >= 10 || m.ms >= 300);
}

// -= Whole snapshot =-
function render(s) {
  const link = $("#link");
  setText(link, s.lhm ? "[ LHM LINK ]" : "[ NO LHM ]");
  link.classList.toggle("off", !s.lhm);

  setText($("#host"), (s.host?.hostname || "-").toUpperCase());
  setText($("#uptime"), uptime(s.host?.uptime));
  setText($("#board"), (s.host?.board || "-").toUpperCase());
  setText($("#board-temp"), s.host?.board_temp == null ? "--" : `${fix(s.host.board_temp)}°C`);

  const f = s.fps || {};
  if (performance.now() - fpsLive > 1000) renderFps(f);
  setText($("#hz"), `${f.hz ?? "--"} HZ`);
  setText($("#vram"), s.gpu?.vram_used == null ? "-- GB" : gb1(s.gpu.vram_used * 1048576));
  push(hist.fps, f.fps);

  renderHw("cpu", s.cpu, cfg.temp_warn.cpu, cfg.temp_hot.cpu);
  renderCpuExtras(s.cpu || {});
  renderHw("gpu", s.gpu, cfg.temp_warn.gpu, cfg.temp_hot.gpu);
  topUser("#gpu-top", s.gpu?.users);

  const r = s.ram || {};
  setText($("#ram-label"), (r.label || bytes(r.total)).toUpperCase());
  setBar($("#ram-row .bar"), r.load, r.load >= 90 ? "hot" : r.load >= 75 ? "warn" : "");
  roll("ram.load", r.load, (v) => setText($("#ram-pct"), `${fix(v)}%`));
  setText($("#ram-used"), gb1(r.used));
  setText($("#ram-free"), gb1(r.free));
  setText($("#ram-total"), gb1(r.total));
  renderSelf(s.self || {});

  renderProcs(s.procs || {}, r.total);

  const n = s.net || {};
  setText($("#net-name"), (n.name || "-").toUpperCase());
  setText($("#net-ip"), n.ip || "-");
  const [dv, du] = rate(n.down), [uv, uu] = rate(n.up);
  roll("net.down", n.down, (v) => { const [a, b] = rate(v); setText($("#net-down"), a); setText($("#net-down-u"), b); });
  roll("net.up", n.up, (v) => { const [a, b] = rate(v); setText($("#net-up"), a); setText($("#net-up-u"), b); });
  netFlow.down = n.down || 0; netFlow.up = n.up || 0;
  setText($("#net-dt"), `${bytes(n.down_total)} D`);
  setText($("#net-ut"), `${bytes(n.up_total)} U`);
  renderPing(n.ping || []);
  push(hist.down, n.down || 0);
  push(hist.up, n.up || 0);

  const disks = s.disks || [];
  setText($("#disk-count"), `${disks.length} DRIVE${disks.length === 1 ? "" : "S"}`);
  const box = $("#disks");
  if (box.children.length !== disks.length) {
    box.innerHTML = disks.map(() => `<div class="disk"><span class="k"></span><div class="bar"><i></i></div><span class="v"></span><span class="disk-sub"><span class="cap"></span><span class="lbl">ACT</span><b class="act"></b><span class="lbl led r">R</span><b class="rd"></b><span class="lbl led w">W</span><b class="wr"></b></span></div>`).join("");
  }
  disks.forEach((d, i) => {
    const el = box.children[i];
    setText($(".k", el), d.mount.replace(/\\$/, "").toUpperCase());
    setBar($(".bar", el), d.pct, d.pct >= 90 ? "hot" : d.pct >= 75 ? "warn" : "");
    setText($(".v", el), `${fix(d.pct)}%`);
    const cap = $(".cap", el);
    setText(cap, d.full_in != null ? `${bytes(d.total - d.used)} LEFT // ${fullIn(d.full_in)}` : `${bytes(d.used)} / ${bytes(d.total)}`);
    cap.className = `cap ${d.full_in == null ? "" : d.full_in < 86400 ? "hot" : d.full_in < 3 * 86400 ? "warn" : ""}`;
    const act = $(".act", el);
    setText(act, d.active == null ? "--" : `${fix(d.active)}%`);
    const lvl = d.active >= 90 ? "hot" : d.active >= 50 ? "warn" : d.active >= 1 ? "busy" : "";
    act.className = `act ${lvl}`;
    $(".k", el).className = `k ${lvl}`;
    setText($(".rd", el), rate(d.read).join(" ").replace("/s", ""));
    el._rd = d.read; el._wr = d.write;
    el._leds = el._leds || { r: $(".led.r", el), w: $(".led.w", el) };
    setText($(".wr", el), rate(d.write).join(" ").replace("/s", ""));
  });
  const compact = disks.length > 3;
  box.style.gap = compact ? "4px" : "12px";

  lastSample = performance.now();
  sampleNo++;
  scrollPhase = 0;
  if (!(typeof detailOpen === "function" && detailOpen())) drawGraphs(f.hz);
  renderAlerts(s);
  renderHung(s);
  renderObs(s.obs);
  renderParsecTag(s.parsec);
  if (typeof updateSmoke === "function") updateSmoke(s);
  recordLong(s);
  lastStats = s;
  if (typeof renderDetail === "function") renderDetail();
}


// -= FPS number and source =-
function renderFps(f) {
  if (f.apps) fpsApps = f.apps;
  fpsPin = f.pin || null;
  setText($("#fps"), f.fps == null ? "---" : f.fps);
  const appText = { missing: "> PRESENTMON NOT FOUND", error: "> PRESENTMON FAILED", exited: "> PRESENTMON RESTARTING", admin: "> RUN SYSMON AS ADMIN FOR FPS" }[f.status];
  typeText($("#fps-app"), f.app ? `> ${f.app.toUpperCase()}${fpsPin ? " // PINNED" : ""}` : appText || "> NO FRAMES");
  if ($("#fps-pick").classList.contains("open")) renderFpsPick();
}

// -= List of apps the FPS counter can follow =-
function renderFpsPick() {
  const rows = [`<div data-pin="" class="${fpsPin ? "" : "on"}"><span>[ AUTO ]</span><span>FOCUSED APP</span></div>`]
    .concat(fpsApps.map((a) => `<div data-pin="${a.name.replace(/"/g, "")}" class="${fpsPin === a.name.toLowerCase() ? "on" : ""}"><span>${prog(a.name)}</span><span>${a.fps} FPS</span></div>`));
  if (!fpsApps.length) rows.push('<div class="hint">NO OTHER APPS DRAWING FRAMES</div>');
  const el = $("#fps-pick"), html = rows.join("");
  if (el._html !== html) { el.innerHTML = html; el._html = html; }
}

// -= Open or close the app picker, or pick one =-
async function onFpsPick(e) {
  if (onPhone()) return;
  const pick = $("#fps-pick");
  const row = e.target.closest("[data-pin]");
  if (row) {
    pick.classList.remove("open");
    fpsPin = row.dataset.pin.toLowerCase() || null;
    uiLog("event", `FPS PICK ${row.dataset.pin || "AUTO"}`);
    try {
      await fetch("/api/fps-pin", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ name: row.dataset.pin || null }) });
    } catch {}
    return;
  }
  if (e.target.closest("#fps-app")) {
    pick.classList.toggle("open");
    if (pick.classList.contains("open")) renderFpsPick();
  }
}

// --== LOOP ==--

// -= Readings pushed over one socket; a request per reading makes WebView2 keep a copy of each =-
let live = null, liveAt = 0, fpsAt = 0, sampleAt = 0, sampleTick = 0;
const liveOn = () => live?.readyState === 1 && liveAt && performance.now() - liveAt < Math.max(5000, cfg.refresh_ms * 2.5);
function openLive() {
  try {
    live = new WebSocket(`ws://${location.host}/api/live`);
  } catch {
    return setTimeout(openLive, 3000);
  }
  live.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.stats) { liveAt = performance.now(); gotStats(m.stats); }
    if (m.fps) { fpsAt = performance.now(); gotFps(m.fps); }
  };
  live.onclose = () => { liveAt = fpsAt = 0; setTimeout(openLive, 3000); };
}

// -= One fast FPS reading =-
function gotFps(f) {
  if (document.hidden || !f.status) return;
  renderFps(f);
  fpsLive = performance.now();
}

// -= One full reading =-
function gotStats(s) {
  if (s.sampleAt && s.sampleAt === sampleAt) return;
  sampleAt = s.sampleAt;
  sampleTick = performance.now();
  if (s.ok) {
    if (s.layoutProfile !== lastStats?.layoutProfile) applyPanels(s.layoutProfile);
    render(s);
  }
  else $("#link").textContent = "[ COLLECTOR ERROR ]";
}

// -= Fast FPS poll, only while the socket is down =-
async function pollFps() {
  try {
    if ((!live || live.readyState !== 1 || !fpsAt || performance.now() - fpsAt > Math.max(2000, cfg.fps_ms * 3)) && !document.hidden && cfg.fps_ms < cfg.refresh_ms) gotFps(await (await fetch("/api/fps", { cache: "no-store" })).json());
  } catch {}
  setTimeout(pollFps, Math.max(50, cfg.fps_ms));
}

// -= Poll backend, only while the socket is down =-
async function poll() {
  if (liveOn()) return setTimeout(poll, cfg.refresh_ms);
  try {
    const res = await fetch("/api/stats", { cache: "no-store" });
    gotStats(await res.json());
  } catch {
    const link = $("#link");
    link.textContent = "[ NO LINK ]";
    link.classList.add("off");
  }
  setTimeout(poll, cfg.refresh_ms);
}

// --== NEON BLOOM ==--

const bloom = { on: false };

// -= Turn the tip glow on or off =-
function bloomSwitch(on) {
  bloom.on = on;
  document.body.classList.toggle("bloom", on);
  for (const panel of gauges) panel._tipK = -1;
}

// -= Keep the tip glow in step with its setting =-
function animBloom() {
  const on = cfg.neon_bloom !== false && !!cfg.anim_fps;
  if (on !== bloom.on) bloomSwitch(on);
}

// -= 30 fps motion between readings =-
function frame(t) {
  requestAnimationFrame(frame);
  const still = !cfg.anim_fps || document.hidden || cfg.grid_drift === false;
  if (bgGrid.anims && bgGrid.still !== still) {
    bgGrid.still = still;
    for (const a of bgGrid.anims) still ? a.pause() : a.play();
  }
  if (document.hidden || !cfg.anim_fps || t - lastFrame < 1000 / cfg.anim_fps - 4 || !lastStats) return;
  lastFrame = t;
  scrollPhase = Math.min(1, (performance.now() - lastSample) / cfg.refresh_ms);
  animGauges();
  animRolls();
  animTyping();
  driftGrid();
  animBloom();
  if (typeof awayFrame === "function" && awayFrame(t)) return;
  if (typeof settingsOpen === "function" && settingsOpen()) return;
  if (typeof detailOpen === "function" && detailOpen()) {
    drawDetailCards();
    if (typeof holoFrame === "function") holoFrame(t);
  }
  else {
    drawGraphs(lastStats.fps?.hz);
    drawFlow(t);
    blinkLeds();
    if (typeof drawSmoke === "function") drawSmoke(t);
    if (typeof drawLiquid === "function") drawLiquid(t);
    if (typeof drawWarp === "function") drawWarp(t);
    if (typeof drawSnow === "function") drawSnow(t);
    if (typeof animTilt === "function") animTilt(t);
  }
}

// -= Say how to get the newer version =-
function onUpdateClick() {
  const app = lastStats?.app;
  if (!app?.newer) return;
  const how = !app.exe ? "RUN GIT PULL, THEN RESTART" : cfg.auto_update ? "INSTALLS ON ITS OWN WITHIN 6 HOURS" : "SETTINGS > DISPLAY > AUTO UPDATE INSTALLS IT, OR DOWNLOAD THE ZIP FROM GITHUB";
  toast(`${app.latest.toUpperCase()} IS OUT // RUNNING ${app.version.toUpperCase()}`, how);
}

// -= Fetch the settings again and apply them =-
async function reloadCfg() {
  const c = await (await fetch("/api/config")).json();
  cfg = { ...cfg, ...c };
  applyCfg();
  HISTORY = Math.round(120000 / cfg.refresh_ms);
  LONG = Math.round(600000 / cfg.refresh_ms);
}

// -= The backend changed settings on its own (profile hotkey): reload and say so =-
let noteRev = null;
function gotNote(note) {
  const rev = note?.rev || 0;
  if (noteRev !== null && rev !== noteRev) reloadCfg().then(() => toast(note.title, note.sub)).catch(() => {});
  noteRev = rev;
}

// -= Time until a drive fills, short =-
const fullIn = (t) => (t < 3600 ? `${Math.max(1, Math.round(t / 60))} MIN` : t < 2 * 86400 ? `${Math.round(t / 3600)} H` : `${Math.round(t / 86400)} D`);

// -= What is still missing for a full setup, shown as a tag; PawnIO gets a question =-
const SETUP = {
  pawnio: ["[ ! NO SENSOR DRIVER ]", ""],
  "server off": ["[ ! LHM WEB SERVER IS OFF ]", "IN LIBREHARDWAREMONITOR: OPTIONS > REMOTE WEB SERVER > RUN"],
  admin: ["[ ! NOT ADMIN ]", "WITHOUT ADMIN RIGHTS THERE IS NO FPS, NO PER-PROGRAM NETWORK AND NO TEMPERATURES."],
  error: ["[ ! LHM DID NOT START ]", "SEE SYSMON.LOG"],
  "gave up": ["[ ! LHM KEEPS STOPPING ]", "SEE SYSMON.LOG"],
};
let askShown = false;
function gotSetup(setup, linked) {
  let kind = setup && !linked ? setup.lhm : "";
  if (setup && setup.admin === false && !SETUP[kind]) kind = "admin";
  setText($("#setup"), SETUP[kind]?.[0] || "");
  $("#setup").dataset.kind = kind || "";
  if (kind === "pawnio" && !setup.skip && !askShown) openAsk();
  if (kind !== "pawnio" && askMode !== "fans" && !$("#ask").classList.contains("busy")) $("#ask").classList.remove("open");
}

// -= The question before fan control unlocks =-
let askMode = "pawnio";
function askFans() {
  askMode = "fans";
  setText($("#ask-text"), "> UNLOCK FAN CONTROL?");
  setText($("#ask-sub"), "SYSMON WILL BE ABLE TO SET FAN SPEEDS ON THIS PC THROUGH LIBREHARDWAREMONITOR. A FAN SET TOO LOW CAN LET PARTS OVERHEAT, AND WHAT YOU SET IS YOUR RESPONSIBILITY. CASE FANS CAN BE SWITCHED OFF; CPU, PUMP AND GPU FANS NEVER GO UNDER 30%. SYSMON HANDS THE FANS BACK TO THE BOARD WHEN IT CLOSES, WHEN YOU LOCK THIS AGAIN, OR WHEN THE CPU OR GPU REACHES 75°C WITH A FAN OFF OR 85°C. IF SYSMON IS KILLED OR CRASHES, A FAN KEEPS ITS LAST SPEED UNTIL SYSMON STARTS AGAIN OR THE PC RESTARTS. A SAVED FAN CURVE STARTS AGAIN WITH SYSMON.");
  setText($("#ask-yes"), "[ I UNDERSTAND, UNLOCK ]");
  setText($("#ask-no"), "[ KEEP LOCKED ]");
  $("#ask").classList.add("open");
}

// -= Send a fan order: unlock, lock or set =-
async function fanPost(body) {
  let r = { ok: false, error: "NO LINK" };
  try { r = await (await fetch("/api/fans", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json(); } catch {}
  if (!r.ok) toast("FAN ORDER NOT TAKEN", r.error || "");
  return r;
}

// -= The PawnIO question =-
function openAsk() {
  askShown = true;
  askMode = "pawnio";
  setText($("#ask-yes"), "[ INSTALL ]");
  setText($("#ask-no"), "[ NOT NOW ]");
  setText($("#ask-text"), "> TEMPERATURES, FANS, CLOCKS AND POWER NEED THE PAWNIO DRIVER. INSTALL IT NOW?");
  setText($("#ask-sub"), "SYSMON READS THOSE THROUGH THE LIBREHARDWAREMONITOR THAT CAME IN ITS FOLDER, AND THAT NEEDS PAWNIO. INSTALL DOWNLOADS THE OFFICIAL INSTALLER FROM GITHUB.COM/NAMAZSO/PAWNIO.SETUP, CHECKS ITS SIGNATURE AND RUNS IT. EVERYTHING ELSE WORKS WITHOUT IT.");
  $("#ask").classList.add("open");
}

// -= Answer to the PawnIO question =-
async function onAsk(install) {
  const head = { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, box = $("#ask");
  if (box.classList.contains("busy")) return;
  if (askMode === "fans") {
    box.classList.remove("open");
    if (install && (await fanPost({ act: "unlock", agree: "I UNDERSTAND" })).ok) toast("FAN CONTROL UNLOCKED", "LOCK IT AGAIN FROM THE FANS LIST");
    return;
  }
  if (!install) {
    box.classList.remove("open");
    fetch("/api/pawnio", { method: "POST", headers: head, body: JSON.stringify({ skip: true }) }).catch(() => {});
    return toast("OK, NOT NOW", "CLICK THE AMBER TAG AT THE TOP TO INSTALL LATER");
  }
  box.classList.add("busy");
  setText($("#ask-text"), "> INSTALLING PAWNIO...");
  setText($("#ask-sub"), "THIS TAKES UP TO A MINUTE.");
  let r = { ok: false, error: "NO LINK" };
  try { r = await (await fetch("/api/pawnio", { method: "POST", headers: head, body: "{}" })).json(); } catch {}
  box.classList.remove("busy", "open");
  toast(r.ok ? "PAWNIO INSTALLED" : "PAWNIO WAS NOT INSTALLED", r.ok ? "TEMPERATURES APPEAR IN A FEW SECONDS" : r.error || "");
}

// -= Relaunch with admin rights; the new copy closes this one =-
async function askAdmin() {
  toast("ASKING WINDOWS FOR ADMIN RIGHTS", "ANSWER YES AND SYSMON RELAUNCHES");
  let r = { ok: false };
  try { r = await (await fetch("/api/elevate", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: "{}" })).json(); } catch {}
  if (!r.ok) toast("STILL NOT ADMIN", SETUP.admin[1]);
}

// -= Click on the setup tag =-
function onSetupClick() {
  const kind = $("#setup").dataset.kind;
  if (kind === "pawnio") return openAsk();
  if (kind === "admin") return askAdmin();
  if (SETUP[kind]) toast(SETUP[kind][0].replace(/[\[\]!]/g, "").trim(), SETUP[kind][1]);
}

// -= Apply settings that are not read on every frame =-
function applyCfg() {
  document.body.classList.toggle("no-kinds", cfg.kind_symbols === false);
  document.body.classList.toggle("no-pop", cfg.pop_open === false || !cfg.anim_fps);
  if (bloom.on && (cfg.neon_bloom === false || !cfg.anim_fps)) bloomSwitch(false);
  setTheme(new URLSearchParams(location.search).get("theme") || cfg.theme, cfg.theme_main, cfg.theme_accent);
  document.body.classList.toggle("phone", !!cfg.phone);
  const look = `${cfg.fill_window} ${cfg.small_screen} ${!!cfg.phone}`;
  if (look !== applyCfg.look) { applyCfg.look = look; fit(); }
  applyPanels();
  if (cfg.detail_range && cfg.detail_range !== applyCfg.range) detailRange = applyCfg.range = cfg.detail_range;
  if (typeof applyFun === "function") applyFun();
}

// -= Hex to hue, saturation, lightness and back =-
function hexHsl(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const hi = Math.max(r, g, b), lo = Math.min(r, g, b), l = (hi + lo) / 2, d = hi - lo;
  if (!d) return [0, 0, l];
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = hi === r ? ((g - b) / d + 6) % 6 : hi === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}
function hslHex(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return "#" + [r, g, b].map((v) => Math.round((v + m) * 255).toString(16).padStart(2, "0")).join("");
}
const hexRgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(", ");

// -= Whole palette from one main color and one accent, shaped like the built-in themes =-
function customPalette(main, accent) {
  const isHex = (v) => /^#[0-9a-f]{6}$/i.test(v || "");
  const [h, sat, l] = hexHsl(isHex(main) ? main.toLowerCase() : "#b0e0ff");
  const [ah, as, al] = hexHsl(isHex(accent) ? accent.toLowerCase() : "#b0ffe0");
  const tone = (s, lt) => hslHex(h, Math.min(1, sat * s), lt);
  const textL = Math.min(0.88, Math.max(0.62, l));
  const near = (deg) => Math.min(Math.abs(h - deg), 360 - Math.abs(h - deg)) < 30 && sat > 0.15;
  const pal = {
    "--text": hslHex(h, sat, textL), "--bright": hslHex(h, sat, textL + (1 - textL) * 0.6),
    "--muted": tone(0.25, Math.min(0.7, textL * 0.83)), "--dim": tone(0.12, 0.44), "--frame": tone(0.1, 0.22), "--frame-hi": tone(0.14, 0.33),
    "--track": tone(0.24, 0.13), "--line": tone(0.18, 0.13), "--panel": tone(0.5, 0.06), "--field": tone(0.5, 0.04),
    "--ok": hslHex(ah, as, Math.min(0.9, Math.max(0.62, al))),
    "--warn": near(36) ? "#ff9a4d" : "#ffe0b0", "--hot": near(350) ? "#ffffff" : "#ffb0c0", "--up": near(270) ? "#ffb0f0" : "#d0b0ff",
  };
  pal["--glow-rgb"] = hexRgb(pal["--text"]);
  pal["--accent-rgb"] = hexRgb(pal["--ok"]);
  pal["--panel-rgb"] = hexRgb(pal["--panel"]);
  return pal;
}

// -= Switch palette and redraw anything that cached a color =-
let themeKey = null, themeVars = [];
function setTheme(name, main, accent) {
  const theme = THEMES.includes(name) ? name : "blue";
  const key = theme === "custom" ? `custom ${main} ${accent}` : theme;
  if (themeKey === key) return;
  const fade = themeKey !== null && themeKey.split(" ")[0] !== theme && cfg.theme_fade !== false && cfg.anim_fps && typeof document.startViewTransition === "function";
  themeKey = key;
  if (fade) return void document.startViewTransition(() => paintTheme(theme, main, accent));
  paintTheme(theme, main, accent);
}

// -= Write a palette onto the page =-
function paintTheme(theme, main, accent) {
  const root = document.documentElement;
  for (const v of themeVars) root.style.removeProperty(v);
  themeVars = [];
  if (theme === "custom") for (const [v, val] of Object.entries(customPalette(main, accent))) { root.style.setProperty(v, val); themeVars.push(v); }
  root.dataset.theme = theme;
  for (const k in colorCache) delete colorCache[k];
  document.querySelectorAll(".gauge line").forEach((l) => l.setAttribute("stroke", color("--track")));
  for (const panel of gauges) panel._gLit = -1;
}

// -= Stage size and scale for a window: 1920x1080, stretched up to 32:9 wide or 4:3 tall when filling; two panels a row that scroll on small windows, one a row on a phone =-
const SCROLL_STAGE = { w: 1560, h: 1518 }, PHONE_STAGE = { w: 800, h: 2850 };
function stageSize(iw, ih, fill, mode) {
  const k = Math.min(iw / 1920, ih / 1080);
  if (mode === "phone" && iw >= 1000) mode = "scroll";
  if (mode === "phone") { const kp = iw / PHONE_STAGE.w; return { w: PHONE_STAGE.w, h: Math.max(PHONE_STAGE.h, Math.round(ih / kp)), k: kp, lay: "phone" }; }
  const ks = Math.min(1, iw / SCROLL_STAGE.w);
  if (mode === "scroll" && k < 0.75 && ks > k * 1.1) return { w: SCROLL_STAGE.w, h: Math.max(SCROLL_STAGE.h, Math.round(ih / ks)), k: ks, lay: "scroll" };
  if (!fill) return { w: 1920, h: 1080, k };
  return { w: Math.round(Math.min(3840, Math.max(1920, iw / k))), h: Math.round(Math.min(1440, Math.max(1080, ih / k))), k };
}

// -= Grid for the panels that are shown: the rest of a row grows, and an empty row gives up its space =-
const PANELS = { clock: ["c", ".p-clock", 0], fps: ["f", ".p-fps", 0], procs: ["p", ".p-proc", 1], cpu: ["u", "#cpu", 1], gpu: ["g", "#gpu", 1], ram: ["r", ".p-ram", 2], net: ["n", ".p-net", 2], storage: ["d", ".p-disk", 2] };
function panelGrid(shown) {
  const on = Object.keys(PANELS).filter((k) => shown.includes(k)), row = (n) => on.filter((k) => PANELS[k][2] === n);
  const spread = (keys) => keys.map((k) => Array(6 / keys.length).fill(PANELS[k][0]).join(" ")).join(" ");
  const top = row(0), mid = row(1), low = row(2), areas = ["t t t t t t"], rows = ["40px"];
  if (top.length) { areas.push(spread(top)); rows.push(mid.length || low.length ? "196px" : "1fr"); }
  if (mid.length) { areas.push("m m m m m m"); rows.push("1fr"); }
  if (low.length) { areas.push(spread(low)); rows.push(mid.length ? "316px" : "1fr"); }
  return { areas: areas.map((a) => `"${a}"`).join(" "), rows: rows.join(" "), mid: mid.length === 1 ? "1fr" : mid.map((k) => (k === "procs" ? "330px" : "1fr")).join(" "), on };
}

// -= Hide the panels the user turned off; the small-screen and phone layouts always show all =-
function applyPanels(profile = lastStats?.layoutProfile) {
  const screen = $("#screen"), midEl = $(".mid"), free = !screen.dataset.lay;
  const all = Object.keys(PANELS), want = Array.isArray(cfg.panels) && cfg.panels.some((k) => PANELS[k]) ? cfg.panels : all;
  const g = panelGrid(free ? want : all), key = `${free}|${g.on.join()}|${profile}|${JSON.stringify(cfg.panel_layouts)}`;
  if (applyPanels.key === key) return;
  applyPanels.key = key;
  for (const k of all) $(PANELS[k][1]).classList.toggle("panel-off", !g.on.includes(k));
  const whole = g.on.length === all.length;
  screen.style.gridTemplateAreas = free && !whole ? g.areas : "";
  screen.style.gridTemplateRows = free && !whole ? g.rows : "";
  midEl.style.gridTemplateColumns = free && !whole ? g.mid : "";
  midEl.classList.toggle("panel-off", free && !g.on.some((k) => PANELS[k][2] === 1));
  window.applyPanelLayout?.(free && cfg.panel_layouts?.[profile], g.on);
  sizeEpoch++;
  requestAnimationFrame(() => { redrawNow(); placeGlows(); });
}

// -= Main screen layout for this window: phone, scrolling or scaled =-
const layoutMode = () => (document.body.classList.contains("phone") ? "phone" : cfg.small_screen === "shrink" ? "" : "scroll");

// -= Scale the stage to the window =-
function fit() {
  const iw = document.documentElement.clientWidth || innerWidth, ih = innerHeight, fill = cfg.fill_window !== false;
  const main = stageSize(iw, ih, fill, layoutMode()), over = stageSize(iw, ih, fill), lay = main.lay || "";
  document.documentElement.classList.toggle("scrolly", !!lay);
  if (lay) $("#screen").dataset.lay = lay; else delete $("#screen").dataset.lay;
  applyPanels();
  for (const id of ["#screen", "#detail", "#settings", "#keys", "#menu", "#away"]) {
    const { w, h, k } = id === "#screen" ? main : over, el = $(id);
    el.style.width = `${w}px`;
    el.style.height = `${h}px`;
    el.style.transform = `scale(${k})`;
    el.style.left = `${(iw - w * k) / 2}px`;
    el.style.top = `${Math.max(0, (ih - h * k) / 2)}px`;
  }
  const fxc = $("#fx");
  if (fxc.width !== main.w || fxc.height !== main.h) { fxc.width = main.w; fxc.height = main.h; fxc.style.width = `${main.w}px`; fxc.style.height = `${main.h}px`; }
  scrollHint();
  placeGlows();
  sizeEpoch++;
}

// -= Hint at the bottom while there is more of the screen below =-
function scrollHint() {
  const el = $("#scroll-hint"), root = document.documentElement;
  if (el) el.classList.toggle("on", root.classList.contains("scrolly") && root.scrollTop + innerHeight < root.scrollHeight - 40);
}


// --== BOOT ==--

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const boot0 = { skip: false };

// -= Wait for the first reading, up to a limit =-
async function bootStats(limit) {
  for (let t = 0; !lastStats && t < limit && !boot0.skip; t += 50) await sleep(50);
  return lastStats;
}

// -= Lines naming the real parts, each with its state =-
function bootParts(s) {
  const late = (ok) => (ok ? ["OK", "ok"] : ["LATE", "warn"]);
  const rows = [
    ["CPU", s?.cpu?.name || "PROCESSOR", ...late(!!s?.cpu?.name)],
    ["GPU", s?.gpu?.name || "GRAPHICS", ...late(!!s?.gpu?.name)],
    ["RAM", [s?.ram?.label, s?.ram?.total ? `${Math.round(s.ram.total / 1073741824)} GB` : ""].filter(Boolean).join(" ") || "MEMORY", ...late(!!s?.ram?.total)],
    ["DISK", s?.disks?.length ? `${s.disks.length} DRIVE${s.disks.length > 1 ? "S" : ""} // ${s.disks.map((d) => d.mount.replace(/\\$/, "")).join(" ")}` : "DRIVES", ...late(!!s?.disks?.length)],
    ["NET", s?.net?.name || "NETWORK", ...late(!!s?.net?.name)],
    ["LHM", "SENSOR LINK", ...(s?.lhm ? ["OK", "ok"] : ["MISSING", "warn"])],
    ["FPS", "FRAME COUNTER", ...late(s?.fps?.status === "on")],
  ];
  if (s?.obs) rows.push(["OBS", "WEBSOCKET", ...late(s.obs.status === "on")]);
  return rows.map(([k, name, st, cls]) => ({ k, name: String(name).toUpperCase(), st, cls }));
}

// -= Boot screen: SYSMON logo, memory test, real parts typed out, then the tube switches on =-
async function boot() {
  const pre = $("#boot-text"), bar = $("#boot-bar span"), mem = $("#boot-mem");
  const skip = () => { boot0.skip = true; };
  addEventListener("keydown", skip, { once: true });
  addEventListener("mousedown", skip, { once: true });
  const s = await bootStats(1500);
  setText($("#boot-sub"), `${(s?.app?.version || "").toUpperCase()} // POWER ON SELF TEST`.replace(/^ \/\/ /, ""));
  const total = Math.round((s?.ram?.total || 0) / 1048576);
  for (let i = 1; i <= 24 && !boot0.skip; i++) {
    mem.innerHTML = `MEMORY TEST <b>${String(Math.round((total * i) / 24)).padStart(String(total).length, " ")} / ${total || "----"} MB</b>`;
    bar.style.width = `${(i / 24) * 25}%`;
    await sleep(30);
  }
  mem.innerHTML = `MEMORY TEST <b>${total || "----"} MB</b> <i class="ok">OK</i>`;
  const rows = bootParts(s), lines = [];
  const line = (r, n) => `${r.k.padEnd(5, " ")} ${`${r.name} `.padEnd(44 - r.st.length, ".").slice(0, n)}`;
  for (let i = 0; i < rows.length && !boot0.skip; i++) {
    const r = rows[i], full = 44 - r.st.length;
    for (let n = 0; n <= full && !boot0.skip; n += 4) {
      pre.innerHTML = [...lines, `${line(r, n)}<u>_</u>`].join("\n");
      await sleep(16);
    }
    lines.push(`${line(r, full)} <i class="${r.cls}">${r.st}</i>`);
    pre.innerHTML = lines.join("\n");
    bar.style.width = `${25 + ((i + 1) / rows.length) * 75}%`;
    await sleep(60);
  }
  const late = rows.filter((r) => r.cls !== "ok").length;
  if (!boot0.skip) {
    pre.innerHTML = [...lines, "", late ? `&gt; READY // <i class="warn">${late} LATE</i>` : "&gt; ALL SYSTEMS NOMINAL"].join("\n");
    await sleep(450);
  }
  removeEventListener("keydown", skip);
  removeEventListener("mousedown", skip);
  if (!boot0.skip && cfg.power_on !== false && cfg.anim_fps) return tubeOn();
  $("#boot").classList.add("done");
  powerOn();
}

// -= The boot screen folds into a bright line that opens onto the panels as they power on =-
async function tubeOn() {
  boot0.tube = true;
  document.body.classList.add("tube");
  $("#boot").classList.add("fold");
  await sleep(240);
  $("#boot").classList.add("done");
  document.body.classList.add("tube-open");
  powerOn();
  await sleep(520);
  document.body.classList.remove("tube", "tube-open");
}

// -= Panels flicker on one after another, then the dials sweep =-
const POWER_STEP = 70, POWER_WAIT = 250;
function powerOn() {
  const panels = [...document.querySelectorAll("#screen .panel")];
  if (cfg.power_on !== false && cfg.anim_fps) {
    panels.forEach((p, i) => {
      p.style.setProperty("--pd", `${POWER_WAIT + i * POWER_STEP}ms`);
      p.classList.add("power-on");
      setTimeout(() => p.classList.remove("power-on"), POWER_WAIT + i * POWER_STEP + 700);
    });
  }
  const at = cfg.power_on !== false && cfg.anim_fps ? POWER_WAIT + Math.max(0, panels.indexOf($("#cpu"))) * POWER_STEP + 200 : 0;
  sweepGauges(at);
}

// -= Flash a header label so a key press shows where it went =-
function pressFlash(el) {
  if (!el || cfg.key_flash === false || !cfg.anim_fps) return;
  el.classList.remove("pressed");
  void el.offsetWidth;
  el.classList.add("pressed");
}

// -= Close an overlay, folding it to a line when pop-outs animate =-
function shut(el) {
  if (!el.classList.contains("open")) return;
  el.classList.remove("open");
  clearTimeout(el._shutT);
  if (document.body.classList.contains("no-pop")) return;
  el.classList.add("closing");
  el._shutT = setTimeout(() => el.classList.remove("closing"), 220);
}

// -= Open an overlay, cancelling a close still on screen =-
function unshut(el) {
  clearTimeout(el._shutT);
  el.classList.remove("closing");
  el.classList.add("open");
}


// --== INPUT ==--

let idleTimer;

// -= Hide cursor when idle =-
function wake() {
  document.body.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => document.body.classList.add("idle"), 2500);
}

let toastTimer;

// -= Show a centered message =-
function toast(text, sub = "") {
  const el = $("#toast");
  el.innerHTML = `&gt; ${esc(text)}${sub ? `<small>${esc(sub)}</small>` : ""}`;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2500);
}

// -= Every key Sysmon answers to, by where it works =-
const KEY_LIST = [
  ["ANYWHERE", [["hotkey", "MOVE SYSMON TO THE NEXT MONITOR"], ["profile_hotkey", "NEXT PROFILE"]]],
  ["MAIN SCREEN", [["S", "SETTINGS"], ["A", "ALERTS"], ["P", "PARSEC"], ["V", "VERSIONS"], ["T", "ALL READINGS: LOW, AVERAGE, HIGH"], ["G", "GAMES: TIME PLAYED AND FPS"], ["J", "INCIDENT RECORDER AND LAYOUT"], ["K", "RANKINGS: YOUR PARTS AGAINST OTHERS"], ["H", "HEALTH: TRENDS OVER 12 WEEKS"], ["F", "FANS: SPEEDS AND CONTROL"], ["B", "WINDOWS 11: SWITCHES AND APPS"], ["M", "NEXT MONITOR"], ["TAB", "MENU: EVERY SCREEN, FIND A SETTING"], ["W", "MINI WINDOW"], ["I", "WHICH DISPLAY THIS IS"], ["?", "THIS LIST"], ["ESC", "CLOSE SYSMON"]]],
  ["IN A POP-OUT", [["R", "NEXT GRAPH RANGE"], ["/", "FIND A PROGRAM"], ["I", "SPECS"], ["X", "RESET (IN ALL READINGS)"], ["C", "COPY ALL SPECS (IN SPECS)"], ["ESC", "BACK"]]],
  ["IN SETTINGS", [["/", "FIND A SETTING"], ["UP / DOWN", "SWITCH TABS"], ["ENTER", "SAVE"], ["ESC", "CLEAR THE FIND, THEN CLOSE"]]],
];

// -= Key list as HTML, hotkeys from the config =-
function keysHtml() {
  return KEY_LIST.map(([title, rows]) => `<section><h4>${title}</h4>${rows.map(([k, what]) => `<div class="k-row"><kbd>${String(cfg[k] || k).toUpperCase()}</kbd><span>${what}</span></div>`).join("")}</section>`).join("");
}

// -= Is the key list open =-
const keysOpen = () => $("#keys").classList.contains("open");

// -= Show or hide the key list =-
function toggleKeys(on = !keysOpen()) {
  if (!on) return shut($("#keys"));
  setHTML($("#keys-body"), keysHtml());
  unshut($("#keys"));
  pressFlash($("#keys-btn"));
  if (typeof uiLog === "function") uiLog("event", "KEYS");
}


// --== MENU ==--

const MENU = [
  ["WATCH", [["J", "RECORDER", "INCIDENTS, HISTORY, PERFORMANCE AND LAYOUT", "recorder"], ["T", "ALL READINGS", "LOW, AVERAGE AND HIGH OF EVERY SENSOR", "readings"], ["G", "GAMES", "TIME PLAYED AND FPS PER GAME", "games"], ["H", "HEALTH", "TRENDS OVER 12 WEEKS", "health"], ["K", "RANKINGS", "YOUR PARTS AGAINST OTHERS", "ranks"], ["", "SPECS", "EVERY PART IN THIS PC", "specs"]]],
  ["CONTROL", [["F", "FANS", "SPEEDS AND FAN CONTROL", "fans"], ["B", "WINDOWS 11", "SWITCHES AND APPS TO REMOVE", "win11"], ["", "BYE BYE BLOAT", "END BLOAT AND KEEP IT AWAY", "bloat"], ["", "STARTUP", "WHAT STARTS WITH WINDOWS", "startup"], ["", "SERVICES", "STOP EXTRA WINDOWS SERVICES", "svc"]]],
  ["SYSMON", [["S", "SETTINGS", "LOOK, SPEED, ALERTS, LABELS", "settings"], ["A", "ALERTS", "WHAT HAPPENED AND WHEN", "alerts"], ["V", "VERSIONS", "WHAT CHANGED, GO BACK A VERSION", "versions"], ["W", "MINI WINDOW", "SHRINK TO A THIN STRIP", "mini"], ["P", "PARSEC", "WHO IS CONNECTED", "parsec"], ["?", "KEYS", "EVERY SHORTCUT", "keys"]]],
];
const MENU_SIDE = { bloat: '[data-bloat-open=""]', startup: "[data-startup-open]", svc: '[data-bloat-open="svc"]' };
let menuHits = [], menuAt = 0;

// -= Is the menu open =-
const menuOpen = () => $("#menu").classList.contains("open");

// -= Screens and settings that match the find text =-
function menuFind(q) {
  const hits = [];
  for (const [, rows] of MENU) for (const [, name, what, go] of rows) if (name.includes(q) || what.includes(q)) hits.push([name, `SCREEN // ${what}`, go]);
  if (typeof SETTINGS !== "undefined") for (const [tab, rows] of SETTINGS) for (const [, label] of rows) if (label.toUpperCase().includes(q)) hits.push([label.toUpperCase(), `SETTING // ${tab}`, "set", label]);
  return hits.slice(0, 14);
}

// -= Draw the tiles, or the matches while finding =-
function renderMenu() {
  const q = $("#m-find").value.trim().toUpperCase();
  menuHits = q ? menuFind(q) : [];
  menuAt = Math.min(menuAt, Math.max(menuHits.length - 1, 0));
  if (!q) return setHTML($("#menu-body"), MENU.map(([title, rows]) => `<section><h4>&gt; ${title}</h4><div class="m-tiles">${rows.map(([k, name, what, go]) => `<div class="m-tile" data-go="${go}"><b>${name}<kbd>${k ? `[ ${k} ]` : ""}</kbd></b><small>${what}</small></div>`).join("")}</div></section>`).join(""));
  setHTML($("#menu-body"), menuHits.length ? menuHits.map(([name, what], i) => `<div class="m-hit${i === menuAt ? " on" : ""}" data-hit="${i}"><span>${esc(name)}</span><small>${esc(what)}</small></div>`).join("") + `<div class="m-foot">UP / DOWN // ENTER TO OPEN</div>` : `<div class="m-foot">NOTHING FOUND</div>`);
}

// -= Show or hide the menu =-
function toggleMenu(on = !menuOpen()) {
  if (onPhone()) return;
  if (!on) { $("#m-find").blur(); return shut($("#menu")); }
  $("#m-find").value = "";
  menuAt = 0;
  renderMenu();
  unshut($("#menu"));
  $("#m-find").focus();
  pressFlash($("#menu-btn"));
  if (typeof uiLog === "function") uiLog("event", "MENU");
}

// -= Open what was picked in the menu =-
async function menuGo(go, label) {
  toggleMenu(false);
  if (go === "recorder") return openRecorder();
  if (go === "settings") return openSettings();
  if (go === "keys") return toggleKeys(true);
  if (go === "mini") return openMini();
  if (go === "set") {
    await openSettings();
    if (typeof settingsOpen === "function" && settingsOpen()) findSettings(label);
    return;
  }
  if (typeof openDetail !== "function") return;
  if (go === "specs") { openDetail("cpu"); return openSpecs(); }
  if (!MENU_SIDE[go]) return openDetail(go);
  openDetail("ram");
  setTimeout(() => $(`#d-procs ${MENU_SIDE[go]}:not(.on)`)?.click(), 0);
}

// -= Keys while the menu is open =-
function menuKey(e) {
  if (e.key === "Escape" || e.key === "Tab") {
    e.preventDefault();
    if (e.key === "Escape" && $("#m-find").value) { $("#m-find").value = ""; return renderMenu(); }
    return toggleMenu(false);
  }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (menuHits.length) menuAt = (menuAt + (e.key === "ArrowDown" ? 1 : menuHits.length - 1)) % menuHits.length;
    return renderMenu();
  }
  if (e.key === "Enter" && menuHits[menuAt]) return menuGo(menuHits[menuAt][2], menuHits[menuAt][3]);
}

// -= Shrink Sysmon down to the thin strip =-
async function openMini() {
  if (onPhone()) return;
  let r = null;
  try { r = await (await fetch("/api/mini", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ on: true }) })).json(); } catch {}
  if (!r?.ok) toast("NO MINI WINDOW HERE", r?.error || "ONLY IN THE SYSMON APP");
}

// -= Esc closes, M moves to the next monitor =-
async function onKey(e) {
  if (onPhone() || document.querySelector("#recorder[open]")) return;
  if (menuOpen()) return menuKey(e);
  if (e.target.id === "d-find") {
    if (e.key === "Escape") { if (e.target.value) setFind(""); else e.target.blur(); }
    return;
  }
  if (e.key === "/" && typeof detailOpen === "function" && detailOpen() && $("#d-find")) {
    e.preventDefault();
    return $("#d-find").focus();
  }
  if (e.target.closest?.("#d-grid input")) {
    if (e.key === "Enter") parsecAct("login");
    if (e.key === "Escape") closeDetail();
    return;
  }
  if (keysOpen()) {
    if (e.key === "Escape" || e.key === "?") { e.preventDefault(); toggleKeys(false); }
    return;
  }
  if (typeof settingsOpen === "function" && settingsOpen()) {
    if (e.target.id === "s-find") {
      if (e.key === "Escape") { if (e.target.value) findSettings(""); else e.target.blur(); }
      return;
    }
    if (e.key === "/" && !/INPUT|SELECT/.test(e.target.tagName)) { e.preventDefault(); return $("#s-find")?.focus(); }
    if (e.key === "Escape" && $("#s-find")?.value) return findSettings("");
    if (e.key === "Escape") closeSettings();
    if (e.key === "Enter" && e.target.tagName === "INPUT") saveSettings(false);
    return;
  }
  if (e.ctrlKey || e.altKey || e.metaKey) return;
  if (e.key === "Tab") { e.preventDefault(); return toggleMenu(true); }
  const label = { s: "#set-btn", a: "#alert-btn", p: "#parsec-btn", v: "#ver", i: "#d-info" }[e.key.toLowerCase()];
  if (label) pressFlash($(label));
  if (e.key === "?") return toggleKeys(true);
  if (e.key === "s" || e.key === "S") return openSettings();
  if (typeof detailKind !== "undefined" && detailKind?.[0] === "games") {
    if (e.key === "r" || e.key === "R") return gamesGo(GAME_RANGES[(GAME_RANGES.findIndex(([n]) => n === gamesDays) + 1) % GAME_RANGES.length][0]);
    if (e.key === "Backspace" && gamesName) return gamesGo(null, null);
  }
  if ((e.key === "r" || e.key === "R") && typeof detailOpen === "function" && detailOpen()) return cycleRange();
  if (e.key === "a" || e.key === "A") return openDetail("alerts");
  if (e.key === "p" || e.key === "P") return openDetail("parsec");
  if (e.key === "v" || e.key === "V") return openDetail("versions");
  if (e.key === "t" || e.key === "T") return openDetail("readings");
  if (e.key.toLowerCase() === "j" && !detailOpen()) return openRecorder();
  if (e.key === "g" || e.key === "G") return openDetail("games");
  if (e.key === "k" || e.key === "K") return openDetail("ranks");
  if (e.key === "h" || e.key === "H") return openDetail("health");
  if (e.key === "f" || e.key === "F") return openDetail("fans");
  if (e.key === "b" || e.key === "B") return openDetail("win11");
  if ((e.key === "x" || e.key === "X") && typeof detailKind !== "undefined" && detailKind?.[0] === "readings") return resetTally();
  if ((e.key === "i" || e.key === "I") && typeof detailOpen === "function" && detailOpen()) return specsOpen() ? closeSpecs() : openSpecs();
  if ((e.key === "c" || e.key === "C") && typeof specsOpen === "function" && specsOpen()) return copySpecs();
  if (e.key === "Escape" && typeof specsOpen === "function" && specsOpen()) return closeSpecs();
  if (e.key === "Escape" && typeof detailOpen === "function" && detailOpen()) return closeDetail();
  if (e.key === "w" || e.key === "W") return openMini();
  const api = window.pywebview?.api;
  if (!api) return;
  if (e.key === "Escape") api.close();
  if (e.key === "m" || e.key === "M") {
    const where = await api.next_monitor();
    if (where) toast(where, "PRESS M AGAIN FOR THE NEXT ONE");
  }
  if (e.key === "i" || e.key === "I") {
    const where = await api.where();
    if (where) toast(where, "M = NEXT MONITOR // ESC = CLOSE");
  }
}


// --== START ==--

addEventListener("mousemove", wake);
addEventListener("keydown", onKey);
$(".p-proc").addEventListener("click", onProcClick);
for (const el of document.querySelectorAll(".picon")) {
  el.addEventListener("load", () => { if (el.dataset.name) el.classList.add("on"); });
  el.addEventListener("error", () => el.classList.remove("on"));
}
$(".p-fps").addEventListener("click", onFpsPick);
$("#keys-btn").addEventListener("click", () => toggleKeys(true));
$("#menu-btn").addEventListener("click", () => toggleMenu(true));
$("#m-find").addEventListener("input", () => { menuAt = 0; renderMenu(); });
$("#menu").addEventListener("click", (e) => {
  const tile = e.target.closest("[data-go]"), hit = e.target.closest("[data-hit]");
  if (tile) return menuGo(tile.dataset.go);
  if (hit) return menuGo(menuHits[hit.dataset.hit][2], menuHits[hit.dataset.hit][3]);
  if (e.target.closest("#menu-close") || !e.target.closest(".m-panel")) toggleMenu(false);
});
$("#keys").addEventListener("click", (e) => { if (e.target.closest("#keys-close") || !e.target.closest(".k-panel")) toggleKeys(false); });
for (const id of ["#set-btn", "#alert-btn", "#parsec-btn", "#ver"]) $(id).addEventListener("click", (e) => pressFlash(e.currentTarget));
$("#update").addEventListener("click", onUpdateClick);
$("#setup").addEventListener("click", onSetupClick);
$("#ask-yes").addEventListener("click", () => onAsk(true));
$("#ask-no").addEventListener("click", () => onAsk(false));
document.addEventListener("click", (e) => { if (!e.target.closest(".p-fps")) $("#fps-pick").classList.remove("open"); });
document.addEventListener("mouseover", onRowHover);
$(".p-proc").addEventListener("mouseenter", () => { procHover = true; });
$(".p-proc").addEventListener("mouseleave", () => { procHover = false; if (lastProcs) renderProcs(...lastProcs); });
wake();

document.querySelectorAll(".gauge svg").forEach(buildGauge);
addEventListener("resize", fit);
addEventListener("scroll", scrollHint, { passive: true });
fit();
tickClock();
setInterval(tickClock, 1000);
requestAnimationFrame(frame);
if (new URLSearchParams(location.search).has("noboot")) $("#boot").classList.add("done");
else boot();
fetch("/api/config").then((r) => r.json()).then((c) => (cfg = { ...cfg, ...c })).catch(() => {}).finally(() => {
  applyCfg();
  HISTORY = Math.round(120000 / cfg.refresh_ms);
  LONG = Math.round(600000 / cfg.refresh_ms);
  if (!new URLSearchParams(location.search).has("nolive")) openLive();
  setTimeout(poll, 400);
  pollFps();
});
