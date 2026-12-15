const assert = require("assert");
const { qrMatrix, qrSvg, qrEcc } = require("../ui/qr.js");

// --== ERROR BYTES ==--

assert.deepStrictEqual(qrEcc([32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17], 10), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23], "known 1-M block");

// --== READ BACK ==--

const BLOCKS = [null, [16, 1, 10], [28, 1, 16], [44, 1, 26], [64, 2, 18], [86, 2, 24], [108, 4, 16]];
const MASKS = [
  (x, y) => (x + y) % 2 === 0, (x, y) => y % 2 === 0, (x) => x % 3 === 0, (x, y) => (x + y) % 3 === 0,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0, (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0, (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0,
];

// -= GF(256) helpers for the syndrome check =-
const EXP = [], LOG = [];
for (let i = 0, v = 1; i < 255; i++) { EXP[i] = v; LOG[v] = i; v = (v << 1) ^ (v & 0x80 ? 0x11d : 0); }
const mul = (a, b) => (a && b ? EXP[(LOG[a] + LOG[b]) % 255] : 0);

// -= Decode a grid the way a scanner would, from the spec's layout =-
function decode(m) {
  const n = m.length, ver = (n - 17) / 4;
  let f = 0;
  for (let i = 0; i <= 5; i++) f |= m[i][8] << i;
  f |= m[7][8] << 6; f |= m[8][8] << 7; f |= m[8][7] << 8;
  for (let i = 9; i < 15; i++) f |= m[8][14 - i] << i;
  let f2 = 0;
  for (let i = 0; i < 8; i++) f2 |= m[8][n - 1 - i] << i;
  for (let i = 8; i < 15; i++) f2 |= m[n - 15 + i][8] << i;
  assert.strictEqual(f, f2, "both format copies agree");
  const raw = f ^ 0x5412;
  assert.strictEqual(raw >> 13, 0, "level M");
  const mask = (raw >> 10) & 7;
  let rem = raw >> 10;
  for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
  assert.strictEqual(rem & 0x3ff, raw & 0x3ff, "format check bits");
  assert.ok(m[n - 8][8], "dark module");
  const fixed = (x, y) => x === 6 || y === 6 || (x < 9 && y < 9) || (x > n - 9 && y < 9) || (x < 9 && y > n - 9) || (ver > 1 && Math.abs(x - (n - 7)) <= 2 && Math.abs(y - (n - 7)) <= 2);
  const bits = [];
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let v = 0; v < n; v++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = ((right + 1) & 2) === 0 ? n - 1 - v : v;
      if (!fixed(x, y)) bits.push(m[y][x] ^ (MASKS[mask](x, y) ? 1 : 0));
    }
  }
  const [cap, blocks, ec] = BLOCKS[ver], per = cap / blocks, words = [];
  for (let i = 0; i + 8 <= bits.length && words.length < cap + ec * blocks; i += 8) words.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0));
  const parts = [...Array(blocks)].map(() => []);
  words.forEach((w, i) => { if (i < cap) parts[i % blocks].push(w); else parts[(i - cap) % blocks].push(w); });
  for (const p of parts) {
    for (let k = 0; k < ec; k++) {
      let s = 0;
      for (const w of p) s = mul(s, EXP[k]) ^ w;
      assert.strictEqual(s, 0, `syndrome ${k} is zero`);
    }
  }
  const data = parts.flatMap((p) => p.slice(0, per)), dbits = data.flatMap((w) => [7, 6, 5, 4, 3, 2, 1, 0].map((i) => (w >> i) & 1));
  const take = (k) => dbits.splice(0, k).reduce((a, b) => (a << 1) | b, 0);
  assert.strictEqual(take(4), 4, "byte mode");
  const len = take(8);
  return Buffer.from([...Array(len)].map(() => take(8))).toString("utf8");
}

for (const text of ["http://192.168.1.20:8791/", "http://192.168.178.179:8791/", "http://10.0.0.5:8791/", "HI", "http://192.168.100.200:65535/" + "x".repeat(60)]) {
  const m = qrMatrix(text);
  assert.ok(m, text);
  assert.strictEqual(decode(m.map((r) => r.map((v) => (v ? 1 : 0)))), text);
}
assert.strictEqual(qrMatrix("x".repeat(107)), null, "too long for version 6");
assert.ok(qrSvg("http://10.0.0.5:8791/").startsWith("<svg class=\"qr\""));
console.log("QR OK");
