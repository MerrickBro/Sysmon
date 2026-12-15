// --== QR CODE ==--

// -= Data codewords, blocks and error bytes per block, versions 1 to 6 at level M =-
const QR_M = [null, [16, 1, 10], [28, 1, 16], [44, 1, 26], [64, 2, 18], [86, 2, 24], [108, 4, 16]];

// -= Multiply in GF(256) =-
function qrMul(x, y) {
  let z = 0;
  for (let i = 7; i >= 0; i--) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d);
    z ^= ((y >>> i) & 1) * x;
  }
  return z;
}

// -= Error-correction bytes for one block =-
function qrEcc(data, degree) {
  const div = Array(degree).fill(0);
  div[degree - 1] = 1;
  let root = 1;
  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < degree; j++) {
      div[j] = qrMul(div[j], root);
      if (j + 1 < degree) div[j] ^= div[j + 1];
    }
    root = qrMul(root, 2);
  }
  const out = Array(degree).fill(0);
  for (const b of data) {
    const f = b ^ out.shift();
    out.push(0);
    div.forEach((d, i) => { out[i] ^= qrMul(d, f); });
  }
  return out;
}

// -= Bytes, padded, split into blocks and interleaved with their error bytes =-
function qrCodewords(bytes, ver) {
  const [cap, blocks, ec] = QR_M[ver], bits = [];
  const put = (val, n) => { for (let i = n - 1; i >= 0; i--) bits.push((val >>> i) & 1); };
  put(4, 4);
  put(bytes.length, 8);
  for (const b of bytes) put(b, 8);
  put(0, Math.min(4, cap * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0));
  for (let p = 0; data.length < cap; p++) data.push(p % 2 ? 0x11 : 0xec);
  const per = cap / blocks, parts = [], eccs = [];
  for (let i = 0; i < blocks; i++) {
    parts.push(data.slice(i * per, (i + 1) * per));
    eccs.push(qrEcc(parts[i], ec));
  }
  const out = [];
  for (let i = 0; i < per; i++) for (const p of parts) out.push(p[i]);
  for (let i = 0; i < ec; i++) for (const e of eccs) out.push(e[i]);
  return out;
}

const QR_MASKS = [
  (x, y) => (x + y) % 2 === 0, (x, y) => y % 2 === 0, (x) => x % 3 === 0, (x, y) => (x + y) % 3 === 0,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0, (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0, (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0,
];

// -= Grid with finders, timing, alignment and the codewords laid in, before any mask =-
function qrBase(words, ver) {
  const n = 17 + ver * 4, mods = [...Array(n)].map(() => Array(n).fill(false)), fixed = [...Array(n)].map(() => Array(n).fill(false));
  const set = (x, y, dark) => { mods[y][x] = dark; fixed[y][x] = true; };
  for (let i = 0; i < n; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  for (const [cx, cy] of [[3, 3], [n - 4, 3], [3, n - 4]]) {
    for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
      const x = cx + dx, y = cy + dy, d = Math.max(Math.abs(dx), Math.abs(dy));
      if (x >= 0 && x < n && y >= 0 && y < n) set(x, y, d !== 2 && d !== 4);
    }
  }
  if (ver > 1) {
    const a = n - 7;
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(a + dx, a + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
  }
  for (let i = 0; i < 9; i++) { fixed[8][i] = fixed[i][8] = true; }
  for (let i = 0; i < 8; i++) { fixed[8][n - 1 - i] = fixed[n - 1 - i][8] = true; }
  let i = 0;
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let v = 0; v < n; v++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = ((right + 1) & 2) === 0 ? n - 1 - v : v;
      if (!fixed[y][x] && i < words.length * 8) { mods[y][x] = ((words[i >>> 3] >>> (7 - (i & 7))) & 1) === 1; i++; }
    }
  }
  return { n, mods, fixed };
}

// -= Format bits for level M and one mask =-
function qrFormat(mods, n, mask) {
  let rem = mask;
  for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
  const bits = ((mask << 10) | rem) ^ 0x5412, bit = (i) => ((bits >>> i) & 1) === 1;
  const at = (x, y, v) => { mods[y][x] = v; };
  for (let i = 0; i <= 5; i++) at(8, i, bit(i));
  at(8, 7, bit(6)); at(8, 8, bit(7)); at(7, 8, bit(8));
  for (let i = 9; i < 15; i++) at(14 - i, 8, bit(i));
  for (let i = 0; i < 8; i++) at(n - 1 - i, 8, bit(i));
  for (let i = 8; i < 15; i++) at(8, n - 15 + i, bit(i));
  at(8, n - 8, true);
}

// -= How hard a grid is to scan; lower is better =-
function qrPenalty(m, n) {
  let score = 0, dark = 0;
  const lines = [];
  for (let i = 0; i < n; i++) { lines.push(m[i]); lines.push(m.map((r) => r[i])); }
  for (const line of lines) {
    let run = 1;
    for (let i = 1; i <= n; i++) {
      if (i < n && line[i] === line[i - 1]) run++;
      else { if (run >= 5) score += run - 2; run = 1; }
    }
    const s = line.map((v) => (v ? 1 : 0)).join("");
    for (const pat of ["10111010000", "00001011101"]) for (let k = s.indexOf(pat); k >= 0; k = s.indexOf(pat, k + 1)) score += 40;
  }
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if (m[y][x]) dark++;
    if (x < n - 1 && y < n - 1 && m[y][x] === m[y][x + 1] && m[y][x] === m[y + 1][x] && m[y][x] === m[y + 1][x + 1]) score += 3;
  }
  return score + 10 * Math.floor(Math.abs((dark * 100) / (n * n) - 50) / 5);
}

// -= Text to a grid of dark modules, or null if it is too long =-
function qrMatrix(text) {
  const bytes = [...new TextEncoder().encode(text)];
  const ver = QR_M.findIndex((v) => v && v[0] - 2 >= bytes.length);
  if (ver < 1) return null;
  const base = qrBase(qrCodewords(bytes, ver), ver);
  let best = null, bestScore = Infinity;
  QR_MASKS.forEach((fn, mask) => {
    const m = base.mods.map((row, y) => row.map((v, x) => (base.fixed[y][x] ? v : v !== fn(x, y))));
    qrFormat(m, base.n, mask);
    const s = qrPenalty(m, base.n);
    if (s < bestScore) { best = m; bestScore = s; }
  });
  return best;
}

// -= Grid as an SVG, dark on light with a 4-module quiet zone =-
function qrSvg(text, px = 4) {
  const m = qrMatrix(text);
  if (!m) return "";
  const n = m.length, w = (n + 8) * px;
  let d = "";
  m.forEach((row, y) => row.forEach((v, x) => { if (v) d += `M${x + 4} ${y + 4}h1v1h-1z`; }));
  return `<svg class="qr" width="${w}" height="${w}" viewBox="0 0 ${n + 8} ${n + 8}" shape-rendering="crispEdges"><rect width="${n + 8}" height="${n + 8}" fill="#fff"/><path d="${d}" fill="#000"/></svg>`;
}

if (typeof module !== "undefined") module.exports = { qrMatrix, qrSvg, qrEcc, qrCodewords };
