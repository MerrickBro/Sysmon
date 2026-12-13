// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8").replace(/\r\n/g, "\n");
const grab = (name) => src.match(new RegExp(`(?:function ${name}\\(|const ${name} = )[\\s\\S]*?\\n}\\n|const ${name} = [^\\n]*\\n`))[0];
const body = ["hexHsl", "hslHex", "hexRgb", "customPalette"].map(grab).join("\n");
const { hexHsl, hslHex, customPalette } = new Function(`${body}; return { hexHsl, hslHex, customPalette };`)();
const NEEDED = ["--panel", "--frame", "--track", "--text", "--bright", "--muted", "--dim", "--ok", "--warn", "--hot", "--up",
  "--glow-rgb", "--accent-rgb", "--panel-rgb", "--field", "--frame-hi", "--line"];
const fail = (msg) => { console.error(`CUSTOM THEME FAIL ${msg}`); process.exit(1); };

// -= Check one palette =-
function check(main, accent, label) {
  const pal = customPalette(main, accent);
  for (const k of NEEDED) if (!(k in pal)) fail(`${label}: no ${k}`);
  for (const [k, v] of Object.entries(pal)) {
    const ok = k.endsWith("-rgb") ? /^\d{1,3}, \d{1,3}, \d{1,3}$/.test(v) : /^#[0-9a-f]{6}$/.test(v);
    if (!ok) fail(`${label}: ${k} = ${v}`);
  }
  const L = (k) => hexHsl(pal[k])[2];
  if (L("--text") < 0.6) fail(`${label}: text too dark ${pal["--text"]}`);
  if (L("--ok") < 0.6) fail(`${label}: accent too dark ${pal["--ok"]}`);
  if (L("--panel") > 0.08) fail(`${label}: panel too light ${pal["--panel"]}`);
  if (!(L("--bright") > L("--text") && L("--text") > L("--muted") && L("--muted") > L("--dim") && L("--dim") > L("--frame") && L("--frame") > L("--panel"))) fail(`${label}: shades out of order`);
  return pal;
}

// --== CHECKS ==--

for (const hex of ["#b0e0ff", "#ff8800", "#123456", "#00ff00", "#ffffff", "#000000", "#7f3fbf"]) {
  const back = hslHex(...hexHsl(hex));
  if (back !== hex) fail(`round trip ${hex} -> ${back}`);
}
const blue = check("#b0e0ff", "#b0ffe0", "blue");
if (blue["--text"] !== "#b0e0ff") fail(`blue text ${blue["--text"]}`);
check("#300000", "#002000", "very dark picks");
check("#ffffff", "#ffffff", "white");
check("#ff2a2a", "#ffcc00", "red");
const bad = check("nope", "", "bad input");
if (bad["--text"] !== "#b0e0ff") fail("bad input should fall back to blue");
if (check("#ff3040", "#ffffff", "red main")["--hot"] === check("#3080ff", "#ffffff", "blue main")["--hot"]) fail("hot should move away from a red main color");
console.log("CUSTOM THEME OK");
