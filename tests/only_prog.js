// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const read = (f) => fs.readFileSync(path.join(__dirname, "..", "ui", f), "utf8").replace(/\r\n/g, "\n");
const app = read("app.js"), detail = read("detail.js");
const pick = (src, re) => { const m = src.match(re); if (!m) throw new Error(`missing ${re}`); return m[0]; };
const body = [pick(app, /const progLog = \[\];\n/), pick(app, /function recordProgs\([\s\S]*?\n}\n/), pick(detail, /const ONLY_COLS[^\n]*\n/),
  pick(detail, /function onlyCol\([\s\S]*?\n}\n/), pick(detail, /function onlySrc\([\s\S]*?\n}\n/)].join("");
const env = new Function("LONG", "cfg", "state", `let onlyProg = null, detailRange = "10m", histData = null; ${body};
  return { recordProgs, onlyCol, onlySrc, progLog, set: (p, r, h) => { onlyProg = p; detailRange = r; histData = h; } };`)(600, { refresh_ms: 500 });


// --== CHECKS ==--

const snap = (cpu) => ({ cpu: { users: [{ name: "game.exe", pct: cpu }] }, gpu: { users: [{ name: "game.exe", pct: 80 }] }, procs: { all: [{ name: "game.exe", bytes: 4e9 }, { name: "other.exe", bytes: 1e9 }] },
  net: { users: [{ name: "chrome.exe", down: 5, up: 1 }] }, io_users: [{ name: "game.exe", read: 7, write: 2 }] });
for (let i = 0; i < 4; i++) env.recordProgs(snap(10 + i));
if (env.onlyCol("cpu.load") !== 0 || env.onlyCol("disk.C:.write") !== 6 || env.onlyCol("cpu.temp") !== -1) throw new Error("columns");
env.set("game.exe", "10m", null);
const [cpu, span] = env.onlySrc("cpu.load");
if (cpu.join() !== "10,11,12,13" || span !== 600) throw new Error(`cpu series ${cpu}`);
if (env.onlySrc("ram.used")[0][0] !== 4e9) throw new Error("memory only for listed programs");
if (env.onlySrc("net.down")[0][0] !== 0) throw new Error("no traffic reads as zero");
if (env.onlySrc("cpu.temp") !== null) throw new Error("whole PC only graphs have no program line");
env.set("game.exe", "1h", { range: "1h", step: 1, n: 3600 });
const [avg, n] = env.onlySrc("disk.C:.read");
if (n !== 3600 || avg.length !== 2 || avg[0] !== 7) throw new Error(`hour buckets ${avg}`);
env.set("game.exe", "6h", { range: "1h", step: 1, n: 3600 });
if (env.onlySrc("cpu.load")[0].length !== 0) throw new Error("waits for its own history");
console.log("ONLY THIS PROGRAM OK");
