// --== VARIABLES ==--

const HOLO_GROUPS = 8;
const holo = { cv: null, gl: null, prog: null, buf: null, loc: {}, count: 0, key: "", kind: null, arg: null, info: {}, spin: new Float32Array(HOLO_GROUPS), axis: new Float32Array(HOLO_GROUPS), center: new Float32Array(HOLO_GROUPS * 3), rate: new Float32Array(HOLO_GROUPS), last: 0, turn: 0, scan: 0, frames: 0, temp: 0, tint: null, on: false, failed: false };

const HOLO_VS = `
attribute vec3 aPos;
attribute vec3 aMeta;
uniform float uTime, uTurn, uTilt, uAspect, uScale, uPx, uScan;
uniform float uSpin[${HOLO_GROUPS}], uAxis[${HOLO_GROUPS}];
uniform vec3 uCenter[${HOLO_GROUPS}];
varying float vAlpha, vBand, vHot;
mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
void main() {
  vec3 p = aPos;
  int g = int(aMeta.x + 0.5);
  float alpha = aMeta.y;
  for (int i = 1; i < ${HOLO_GROUPS}; i++) {
    if (i != g) continue;
    vec3 c = uCenter[i], d = p - c;
    float mode = uAxis[i];
    if (mode < 0.5) d.yz = rot(uSpin[i]) * d.yz;
    else if (mode < 1.5) d.xz = rot(uSpin[i]) * d.xz;
    else if (mode < 2.5) d.xy = rot(uSpin[i]) * d.xy;
    else if (mode < 3.5) { float f = fract(uSpin[i] + aMeta.z); d *= 0.15 + f; alpha *= 1.0 - f; }
    else alpha *= 0.25 + 0.75 * step(0.5, fract(uSpin[i] + aMeta.z));
    p = c + d;
  }
  vec3 w = p;
  w.xz = rot(uTurn) * w.xz;
  w.yz = rot(uTilt) * w.yz;
  float z = w.z + 4.2;
  gl_Position = vec4(w.x * uScale * 4.2 / z / uAspect, w.y * uScale * 4.2 / z, 0.0, 1.0);
  float seed = fract(sin(dot(aPos, vec3(12.9898, 78.233, 37.719))) * 43758.5453);
  vBand = exp(-pow((p.y - uScan) * 7.0, 2.0));
  vAlpha = alpha * 0.8 * (0.7 + 0.3 * sin(uTime * 2.6 + seed * 6.2832)) * (4.6 / z);
  vHot = aMeta.z;
  gl_PointSize = uPx * (4.6 / z) * (1.0 + vBand * 0.6);
}`;

const HOLO_FS = `
precision mediump float;
uniform vec3 uColor, uHotColor;
uniform float uHeat;
varying float vAlpha, vBand, vHot;
void main() {
  vec2 q = gl_PointCoord - 0.5;
  float r = dot(q, q);
  if (r > 0.25) discard;
  float soft = 1.0 - r * 4.0;
  vec3 col = mix(uColor, uHotColor, clamp(uHeat * (0.35 + vHot), 0.0, 1.0));
  col = mix(col, vec3(1.0), vBand * 0.55);
  float a = clamp(vAlpha * soft * (1.0 + vBand * 1.4), 0.0, 1.0);
  gl_FragColor = vec4(col * a, a);
}`;


// --== SHAPE BUILDER ==--

// -= Point list with group, brightness and heat share per point =-
function holoCloud() {
  const pts = [];
  const add = (x, y, z, g = 0, a = 0.55, h = 0) => pts.push(x, y, z, g, a, h);
  return { pts, add };
}

// -= Points over the six faces of a box, by area =-
function holoBox(c, cx, cy, cz, w, h, d, n, a = 0.4, g = 0, heat = 0) {
  const faces = [[w * h, 2], [w * h, -2], [w * d, 1], [w * d, -1], [h * d, 0], [h * d, -3]];
  const total = faces.reduce((s, f) => s + f[0], 0);
  for (const [area, f] of faces) {
    const m = Math.round(n * area / total);
    for (let i = 0; i < m; i++) {
      let x = (Math.random() - 0.5) * w, y = (Math.random() - 0.5) * h, z = (Math.random() - 0.5) * d;
      if (f === 2) z = d / 2; else if (f === -2) z = -d / 2;
      else if (f === 1) y = h / 2; else if (f === -1) y = -h / 2;
      else if (f === 0) x = w / 2; else x = -w / 2;
      c.add(cx + x, cy + y, cz + z, g, a, typeof heat === "function" ? heat(x, y, z) : heat);
    }
  }
}

// -= Brighter points along the twelve edges of a box =-
function holoEdges(c, cx, cy, cz, w, h, d, step = 0.035, a = 0.9, g = 0) {
  const xs = [-w / 2, w / 2], ys = [-h / 2, h / 2], zs = [-d / 2, d / 2];
  const line = (x0, y0, z0, x1, y1, z1) => {
    const n = Math.max(2, Math.round(Math.hypot(x1 - x0, y1 - y0, z1 - z0) / step));
    for (let i = 0; i <= n; i++) { const t = i / n; c.add(cx + x0 + (x1 - x0) * t, cy + y0 + (y1 - y0) * t, cz + z0 + (z1 - z0) * t, g, a); }
  };
  for (const y of ys) for (const z of zs) line(xs[0], y, z, xs[1], y, z);
  for (const x of xs) for (const z of zs) line(x, ys[0], z, x, ys[1], z);
  for (const x of xs) for (const y of ys) line(x, y, zs[0], x, y, zs[1]);
}

// -= Fan in the xy plane: ring, hub and curved blades, spinning as group g =-
function holoFan(c, cx, cy, cz, r, g, blades = 9, n = 520) {
  for (let i = 0; i < 90; i++) { const t = i / 90 * Math.PI * 2; c.add(cx + Math.cos(t) * r, cy + Math.sin(t) * r, cz, 0, 0.85); }
  for (let i = 0; i < 40; i++) { const t = i / 40 * Math.PI * 2; c.add(cx + Math.cos(t) * r * 0.28, cy + Math.sin(t) * r * 0.28, cz + 0.01, g, 0.9); }
  for (let i = 0; i < n; i++) {
    const b = i % blades, s = Math.random(), rr = r * (0.3 + 0.62 * s), t = b / blades * Math.PI * 2 + s * 0.9 + (Math.random() - 0.5) * 0.18;
    c.add(cx + Math.cos(t) * rr, cy + Math.sin(t) * rr, cz + 0.01 + s * 0.03, g, 0.55 + 0.35 * (1 - s));
  }
}

// -= Flat grid of dots, for pins and contacts =-
function holoGrid(c, cx, cy, cz, w, d, nx, nz, a = 0.6, drop = 0) {
  for (let i = 0; i < nx; i++) for (let j = 0; j < nz; j++) {
    const x = cx + (i / (nx - 1) - 0.5) * w, z = cz + (j / (nz - 1) - 0.5) * d;
    c.add(x, cy, z, 0, a);
    if (drop) c.add(x, cy - drop, z, 0, a * 0.7);
  }
}

// -= Rings that grow out from a point, group g, mode set to pulse =-
function holoRings(c, cx, cy, cz, g, rings = 4, n = 120, flat = false) {
  for (let k = 0; k < rings; k++) for (let i = 0; i < n; i++) {
    const t = i / n * Math.PI * 2, r = 1.2;
    if (flat) c.add(cx + Math.cos(t) * r, cy, cz + Math.sin(t) * r, g, 0.75, k / rings);
    else c.add(cx + Math.cos(t) * r, cy + Math.abs(Math.sin(t)) * r * 0.8, cz, g, 0.75, k / rings);
  }
}


// --== PARTS ==--

const HOLO_PARTS = {
  // -= Graphics card: shroud, backplate, bracket, gold fingers and fans =-
  gpu(c, info) {
    const fans = info.fans || 3, len = fans === 2 ? 2.2 : 2.7;
    holoBox(c, 0, 0, 0, len, 0.95, 0.42, 2600, 0.32);
    holoEdges(c, 0, 0, 0, len, 0.95, 0.42);
    holoBox(c, 0, 0, -0.27, len, 0.95, 0.03, 500, 0.25);
    holoBox(c, -len / 2 - 0.03, 0.02, -0.05, 0.04, 1.15, 0.55, 300, 0.5);
    holoEdges(c, -len / 2 - 0.03, 0.02, -0.05, 0.04, 1.15, 0.55, 0.04, 0.7);
    for (let i = 0; i < 70; i++) c.add(-0.55 + i / 70 * 1.4, -0.5, -0.12 + (i % 2) * 0.02, 0, 0.9, 0);
    for (let i = 0; i < 3; i++) holoBox(c, 0, 0.12 - i * 0.12, -0.17, len * 0.86, 0.015, 0.12, 120, 0.3, 0, 1);
    const gap = len / fans;
    for (let f = 0; f < fans; f++) {
      const x = -len / 2 + gap * (f + 0.5);
      holoFan(c, x, 0, 0.215, Math.min(0.42, gap * 0.45), f + 1);
      holo.setGroup(f + 1, x, 0, 0.215, 2);
    }
  },
  // -= Processor: substrate, heat spreader, dies under it and pins or pads below =-
  cpu(c, info) {
    holoBox(c, 0, 0, 0, 1.6, 0.07, 1.6, 900, 0.35);
    holoEdges(c, 0, 0, 0, 1.6, 0.07, 1.6, 0.03);
    holoBox(c, 0, 0.11, 0, 1.25, 0.12, 1.25, 1300, 0.4, 0, 0.4);
    holoEdges(c, 0, 0.11, 0, 1.25, 0.12, 1.25, 0.03, 0.95);
    for (const [x, z, w] of info.dies || [[-0.25, -0.2, 0.32], [0.25, -0.2, 0.32], [0, 0.28, 0.5]]) holoBox(c, x, 0.055, z, w, 0.03, w * 0.65, 160, 0.8, 0, 1);
    holoGrid(c, 0, -0.06, 0, 1.45, 1.45, 28, 28, 0.45, info.pins ? 0.14 : 0);
    for (let i = 0; i < 12; i++) holoBox(c, -0.7 + i * 0.12, 0.04, 0.74, 0.05, 0.03, 0.03, 10, 0.8);
  },
  // -= Memory sticks side by side: board, chips both sides, notch and contacts =-
  ram(c, info) {
    const n = Math.max(1, Math.min(4, info.sticks || 2));
    for (let k = 0; k < n; k++) {
      const z = (k - (n - 1) / 2) * 0.34;
      for (let i = 0; i < 900; i++) {
        const x = (Math.random() - 0.5) * 2.7, y = (Math.random() - 0.5) * 0.7;
        if (y < -0.25 && Math.abs(x + 0.25) < 0.04) continue;
        c.add(x, y, z, 0, 0.3);
      }
      holoEdges(c, 0, 0, z, 2.7, 0.7, 0.02, 0.04, 0.8);
      for (const side of [-1, 1]) for (let j = 0; j < 8; j++) holoBox(c, -1.15 + j * 0.33, 0.05, z + side * 0.025, 0.24, 0.3, 0.02, 60, 0.75, 0, 1);
      for (let i = 0; i < 72; i++) { const x = -1.3 + i / 71 * 2.6; if (Math.abs(x + 0.25) > 0.05) c.add(x, -0.33, z, 0, 0.95); }
      holoBox(c, 0, 0.42, z, 2.72, 0.12, 0.07, 260, 0.6, k + 1, (x) => (x + 1.36) / 2.72 + k * 0.25);
      holo.setGroup(k + 1, 0, 0.42, z, 4);
    }
  },
  // -= Drive: an M.2 stick, a 2.5 inch SSD or a hard drive with a spinning platter =-
  disk(c, info) {
    if (info.form === "hdd") {
      holoBox(c, 0, 0, 0, 1.9, 0.3, 2.6, 2200, 0.3);
      holoEdges(c, 0, 0, 0, 1.9, 0.3, 2.6);
      for (let i = 0; i < 1100; i++) {
        const t = Math.random() * Math.PI * 2, r = 0.15 + Math.sqrt(Math.random()) * 0.7;
        c.add(Math.cos(t) * r, 0.16, -0.25 + Math.sin(t) * r, 1, 0.35 + 0.4 * (Math.floor(r * 18) % 2));
      }
      holo.setGroup(1, 0, 0.16, -0.25, 1);
      for (let i = 0; i < 60; i++) c.add(0.7 - i * 0.012, 0.2, 0.9 - i * 0.014, 0, 0.95);
      holoBox(c, 0.7, 0.2, 0.92, 0.12, 0.05, 0.12, 40, 0.9, 2, 1);
      holo.setGroup(2, 0.7, 0.2, 0.92, 4);
    } else if (info.form === "nvme") {
      holoBox(c, 0, 0, 0, 2.6, 0.04, 0.7, 1200, 0.3);
      holoEdges(c, 0, 0, 0, 2.6, 0.04, 0.7, 0.035);
      holoBox(c, -0.75, 0.05, 0, 0.42, 0.05, 0.42, 220, 0.85, 1, 1);
      holo.setGroup(1, -0.75, 0.05, 0, 4);
      for (let j = 0; j < 2; j++) holoBox(c, 0.05 + j * 0.62, 0.05, 0, 0.5, 0.05, 0.5, 260, 0.6, 0, 0.6);
      for (let i = 0; i < 40; i++) c.add(-1.3, 0.025, -0.3 + i / 39 * 0.6, 0, 0.95);
      for (let i = 0; i < 20; i++) { const t = i / 20 * Math.PI * 2; c.add(1.2 + Math.cos(t) * 0.06, 0.03, Math.sin(t) * 0.06, 0, 0.9); }
    } else {
      holoBox(c, 0, 0, 0, 1.4, 0.14, 2.0, 2000, 0.32);
      holoEdges(c, 0, 0, 0, 1.4, 0.14, 2.0);
      holoBox(c, -0.3, 0.075, -0.4, 0.4, 0.02, 0.4, 160, 0.8, 1, 1);
      holo.setGroup(1, -0.3, 0.075, -0.4, 4);
      for (let i = 0; i < 30; i++) c.add(-0.5 + i / 29 * 0.9, -0.01, 1.0, 0, 0.95);
    }
  },
  // -= Network: an ethernet jack with blinking lights, or a Wi-Fi antenna with waves =-
  net(c, info) {
    if (info.wifi) {
      holoBox(c, 0, -0.55, 0, 1.6, 0.18, 1.0, 1100, 0.3);
      holoEdges(c, 0, -0.55, 0, 1.6, 0.18, 1.0);
      for (const x of [-0.55, 0.55]) {
        holoBox(c, x, -0.05, -0.35, 0.07, 0.85, 0.07, 160, 0.7);
        holoRings(c, x, 0.38, -0.35, x < 0 ? 1 : 2, 4, 90);
        holo.setGroup(x < 0 ? 1 : 2, x, 0.38, -0.35, 3);
      }
    } else {
      holoBox(c, 0, 0, 0, 1.2, 0.95, 1.4, 1500, 0.3);
      holoEdges(c, 0, 0, 0, 1.2, 0.95, 1.4);
      holoEdges(c, 0, -0.05, 0.71, 0.7, 0.55, 0.02, 0.025, 0.9);
      for (let i = 0; i < 8; i++) holoBox(c, -0.26 + i * 0.075, 0.12, 0.6, 0.02, 0.02, 0.2, 18, 0.95, 0, 1);
      holoBox(c, -0.42, 0.36, 0.71, 0.14, 0.09, 0.02, 50, 1, 1, 1);
      holoBox(c, 0.42, 0.36, 0.71, 0.14, 0.09, 0.02, 50, 1, 2, 1);
      holo.setGroup(1, -0.42, 0.36, 0.71, 4);
      holo.setGroup(2, 0.42, 0.36, 0.71, 4);
      for (let i = 0; i < 900; i++) {
        const t = i / 900, ang = Math.random() * Math.PI * 2, r = 0.09;
        c.add(Math.cos(ang) * r, -0.05 - t * 0.2 + Math.sin(ang) * r, 0.9 + t * 1.3 - t * t * 0.4, 3, 0.35, (t * 5) % 1);
      }
      holo.setGroup(3, 0, -0.1, 1.4, 4);
    }
  },
  // -= Display: thin screen on a stand =-
  fps(c) {
    holoBox(c, 0, 0.25, 0, 2.6, 1.5, 0.06, 2600, 0.3, 1, (x, y) => ((y + 0.75) * 2.5) % 1);
    holoEdges(c, 0, 0.25, 0, 2.6, 1.5, 0.06);
    holo.setGroup(1, 0, 0.25, 0, 4);
    holoBox(c, 0, -0.75, -0.1, 0.12, 0.6, 0.06, 140, 0.55);
    holoBox(c, 0, -1.05, -0.1, 0.9, 0.04, 0.5, 300, 0.45);
    holoEdges(c, 0, -1.05, -0.1, 0.9, 0.04, 0.5);
  },
};

// -= Remember a group's center and how it moves (0-2 spin on x/y/z, 3 rings, 4 blink) =-
holo.setGroup = (g, x, y, z, mode) => {
  holo.center.set([x, y, z], g * 3);
  holo.axis[g] = mode;
};


// --== LIVE DATA ==--

// -= Heat 0..1 between warn and hot =-
const holoHeat = (v, warn, hot) => (v == null ? 0 : Math.max(0, Math.min(1, (v - warn) / Math.max(1, hot - warn))));

// -= Ice to pale to orange to red, by a 0..1 warmth =-
const HOLO_RAMP = [[0, [0.42, 0.74, 1]], [0.45, [0.8, 0.9, 1]], [0.75, [1, 0.62, 0.25]], [1, [1, 0.32, 0.25]]];
function holoRamp(t) {
  t = Math.max(0, Math.min(1, t));
  for (let i = 1; i < HOLO_RAMP.length; i++) {
    const [b, cb] = HOLO_RAMP[i], [a, ca] = HOLO_RAMP[i - 1];
    if (t > b) continue;
    let f = (t - a) / (b - a);
    f = f * f * (3 - 2 * f);
    return ca.map((v, j) => v + (cb[j] - v) * f);
  }
  return HOLO_RAMP[HOLO_RAMP.length - 1][1];
}

// -= How warm the part runs, 0 at idle to 1 at its hot mark =-
function holoWarmth(s) {
  if (!s) return 0;
  const th = cfg.temp_hot || {}, span = (v, lo, hi) => (v == null ? 0 : Math.max(0, Math.min(1, (v - lo) / Math.max(1, hi - lo))));
  const k = holo.kind;
  if (k === "gpu" || k === "fps") return span(s.gpu?.temp, 35, th.gpu ?? 85);
  if (k === "cpu") return span(s.cpu?.temp, 35, th.cpu ?? 85);
  if (k === "ram") return span(s.ram?.load, 0, 100);
  if (k === "disk") { const d = (s.disks || []).find((x) => x.mount?.startsWith(holo.arg || "C:")) || s.disks?.[0]; return span(d?.active, 0, 100); }
  if (k === "net") return span(Math.log10(1 + ((s.net?.down || 0) + (s.net?.up || 0)) / 125000), 0, 3);
  return 0;
}

// -= Turns per second for each group, and the heat, from the newest reading =-
function holoLive(s) {
  const r = holo.rate, k = holo.kind, tw = cfg.temp_warn || {}, th = cfg.temp_hot || {};
  r.fill(0);
  if (!s) return 0;
  if (k === "gpu") {
    const pct = s.gpu?.fan_pct ?? (s.gpu?.fan ? Math.min(100, s.gpu.fan / 30) : 0);
    for (let g = 1; g < HOLO_GROUPS; g++) r[g] = pct / 100 * 2.4;
    return holoHeat(s.gpu?.temp, tw.gpu ?? 75, th.gpu ?? 85);
  }
  if (k === "cpu") return holoHeat(s.cpu?.temp, tw.cpu ?? 70, th.cpu ?? 85);
  if (k === "ram") {
    for (let g = 1; g < HOLO_GROUPS; g++) r[g] = 0.4 + (s.ram?.load || 0) / 40;
    return holoHeat(s.ram?.load, 75, 95);
  }
  if (k === "disk") {
    const d = (s.disks || []).find((x) => x.mount?.startsWith(holo.arg || "C:")) || s.disks?.[0];
    const act = d?.active || 0;
    r[1] = holo.info.form === "hdd" ? 1.6 : 0.5 + act / 12;
    r[2] = 0.5 + act / 12;
    return holoHeat(act, 60, 100);
  }
  if (k === "net") {
    const mbps = ((s.net?.down || 0) + (s.net?.up || 0)) / 125000;
    const pace = 0.25 + Math.min(3, Math.log10(1 + mbps));
    for (let g = 1; g < HOLO_GROUPS; g++) r[g] = pace;
    return 0;
  }
  if (k === "fps") {
    r[1] = (s.fps?.fps || 0) / 120;
    return 0;
  }
  return 0;
}


// --== GL ==--

// -= Compile both shaders and find their inputs =-
function holoInit(cv) {
  const gl = cv.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: "low-power" });
  if (!gl) return false;
  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
  const p = gl.createProgram();
  gl.attachShader(p, sh(gl.VERTEX_SHADER, HOLO_VS));
  gl.attachShader(p, sh(gl.FRAGMENT_SHADER, HOLO_FS));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  holo.gl = gl;
  holo.prog = p;
  holo.buf = gl.createBuffer();
  for (const n of ["aPos", "aMeta"]) holo.loc[n] = gl.getAttribLocation(p, n);
  for (const n of ["uTime", "uTurn", "uTilt", "uAspect", "uScale", "uPx", "uScan", "uSpin", "uAxis", "uCenter", "uColor", "uHotColor", "uHeat"]) holo.loc[n] = gl.getUniformLocation(p, n);
  if (!cv._holoBound) {
    cv._holoBound = true;
    cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); holo.gl = null; holo.key = ""; });
    cv.addEventListener("webglcontextrestored", () => holoInit(cv));
  }
  return true;
}

// -= Build the cloud for a part and send it to the card =-
function holoBuild(kind, info) {
  const c = holoCloud();
  holo.axis.fill(0);
  holo.center.fill(0);
  holo.spin.fill(0);
  (HOLO_PARTS[kind] || HOLO_PARTS.cpu)(c, info);
  const gl = holo.gl;
  gl.bindBuffer(gl.ARRAY_BUFFER, holo.buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(c.pts), gl.STATIC_DRAW);
  holo.count = c.pts.length / 6;
  holo.fit = holoReach(c.pts);
}

// -= Widest the cloud reaches on screen over a full turn =-
function holoReach(pts) {
  const ct = Math.cos(-0.42), st = Math.sin(-0.42);
  let m = 1;
  for (let a = 0; a < 24; a++) {
    const cs = Math.cos(a * Math.PI / 12), sn = Math.sin(a * Math.PI / 12);
    for (let i = 0; i < pts.length; i += 6) {
      const x = cs * pts[i] - sn * pts[i + 2], z = sn * pts[i] + cs * pts[i + 2];
      for (const t of [st, -st]) {
        const y = ct * pts[i + 1] - t * z, zz = Math.max(0.5, t * pts[i + 1] + ct * z + 4.2);
        m = Math.max(m, Math.abs(x) * 4.2 / zz, Math.abs(y) * 4.2 / zz);
      }
    }
  }
  return m;
}

// -= Theme color as 0..1 rgb =-
const holoRgbs = {};
function holoRgb(name) {
  const v = color(name);
  if (holoRgbs[v]) return holoRgbs[v];
  const m = v.match(/^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i);
  return (holoRgbs[v] = m ? [1, 2, 3].map((i) => parseInt(m[i], 16) / 255) : [0.7, 0.88, 1]);
}


// --== PUBLIC ==--

// -= What shape to draw, from the specs page of the part =-
function holoInfo(kind, arg, sections) {
  const val = (label) => { for (const s of sections || []) for (const r of s.rows || []) if (r[0] === label) return String(r[1]).toUpperCase(); return ""; };
  if (kind === "disk") { const t = val("TYPE"); return { form: t.includes("NVME") ? "nvme" : t.includes("HDD") ? "hdd" : "ssd" }; }
  if (kind === "net") return { wifi: /WI-?FI|WIRELESS|WLAN/i.test(`${arg || ""} ${val("TYPE")} ${val("ADAPTER")}`) };
  if (kind === "ram") { const m = val("SLOTS").match(/^(\d+)/); const t = (sections || []).find((s) => s.title === "STICKS"); return { sticks: m ? +m[1] : t?.table?.length || t?.rows?.length || 2 }; }
  if (kind === "cpu") { const sock = val("SOCKET"); return { pins: /AM[1-4]\b|FM|PGA/.test(sock) }; }
  if (kind === "gpu") { const v = parseFloat(val("VRAM") || val("MEMORY")); return { fans: v && v <= 8 ? 2 : 3 }; }
  return {};
}

// -= Show a part in a canvas; null stops it =-
function holoShow(cv, kind, arg, info) {
  if (!cv || !kind || cfg.hologram === false) { holo.on = false; if (holo.cv) holo.cv.hidden = true; return; }
  if (holo.failed) { cv.hidden = true; return; }
  try {
    if (holo.cv !== cv || !holo.gl) { holo.cv = cv; holo.key = ""; if (!holoInit(cv)) throw new Error("NO WEBGL"); }
    const key = `${kind}|${arg}|${JSON.stringify(info)}`;
    if (key !== holo.key) { holo.kind = kind; holo.arg = arg; holo.info = info || {}; holoBuild(kind, holo.info); holo.key = key; holo.turn = 0.6; }
    const fresh = cv.hidden || !holo.on;
    cv.hidden = false;
    holo.on = true;
    if (fresh) { holo.snap = true; requestAnimationFrame((t) => holoFrame(t)); }
  } catch (err) {
    holo.failed = true;
    cv.hidden = true;
    if (typeof uiLog === "function") uiLog("error", `HOLOGRAM OFF: ${err.message}`);
  }
}

// -= Draw one frame, called from the shared animation loop =-
function holoFrame(t) {
  const cv = holo.cv, gl = holo.gl;
  if (!holo.on || !gl || !cv || cv.hidden || !cv.isConnected) return;
  const dt = holo.last ? Math.min(0.1, (t - holo.last) / 1000) : 0;
  holo.last = t;
  const w = Math.round(cv.clientWidth), h = Math.round(cv.clientHeight);
  if (!w || !h) return;
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const heat = holoLive(lastStats);
  for (let g = 1; g < HOLO_GROUPS; g++) holo.spin[g] = (holo.spin[g] + holo.rate[g] * dt * (holo.axis[g] < 2.5 ? Math.PI * 2 : 1)) % (Math.PI * 200);
  holo.turn += dt * 0.35;
  holo.scan = ((holo.scan + dt * 0.7 + 1.6) % 3.2) - 1.6;
  const L = holo.loc;
  gl.viewport(0, 0, w, h);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE);
  gl.useProgram(holo.prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, holo.buf);
  gl.enableVertexAttribArray(L.aPos);
  gl.vertexAttribPointer(L.aPos, 3, gl.FLOAT, false, 24, 0);
  gl.enableVertexAttribArray(L.aMeta);
  gl.vertexAttribPointer(L.aMeta, 3, gl.FLOAT, false, 24, 12);
  gl.uniform1f(L.uTime, t / 1000);
  gl.uniform1f(L.uTurn, holo.turn);
  gl.uniform1f(L.uTilt, -0.42);
  gl.uniform1f(L.uAspect, w / h);
  const zoom = holo.arg === "away" ? 1.55 : 1;
  gl.uniform1f(L.uScale, zoom * 0.92 * Math.min(1, w / h) / (holo.fit || 2));
  gl.uniform1f(L.uPx, Math.max(1.5, h / 300) * zoom);
  gl.uniform1f(L.uScan, holo.scan);
  gl.uniform1fv(L.uSpin, holo.spin);
  gl.uniform1fv(L.uAxis, holo.axis);
  gl.uniform3fv(L.uCenter, holo.center);
  if (cfg.holo_heat !== false) {
    const warm = holoWarmth(lastStats);
    holo.temp = holo.snap ? warm : holo.temp + (warm - holo.temp) * (1 - Math.exp(-dt / 0.8));
    holo.snap = false;
    holo.tint = holoRamp(holo.temp);
    gl.uniform3fv(L.uColor, holo.tint);
    gl.uniform3fv(L.uHotColor, holoRamp(holo.temp + 0.25));
    gl.uniform1f(L.uHeat, 1);
  } else {
    holo.tint = null;
    gl.uniform3fv(L.uColor, holoRgb("--text"));
    gl.uniform3fv(L.uHotColor, holoRgb("--hot"));
    gl.uniform1f(L.uHeat, heat);
  }
  gl.drawArrays(gl.POINTS, 0, holo.count);
  holo.frames++;
}

// -= Numbers for the screenshot check =-
const holoStats = () => ({ on: holo.on, failed: holo.failed, points: holo.count, frames: holo.frames, kind: holo.kind, warmth: holo.temp, tint: holo.tint });
