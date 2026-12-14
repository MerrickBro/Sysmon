// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const read = (f) => fs.readFileSync(path.join(__dirname, "..", "ui", f), "utf8").replace(/\r\n/g, "\n");
const app = read("app.js"), fun = read("fun.js");
const grab = (src, re) => src.match(re)[0];
const partsSrc = grab(app, /function bootParts\([\s\S]*?\n}\n/);
const heatSrc = grab(fun, /function snowHeat\([\s\S]*?\n}\n/);
const seasonSrc = grab(fun, /const snowSeason = [^\n]*\n/);
const gameSrc = grab(fun, /function awayGame\([\s\S]*?\n}\n/);
const load = (names, src) => (cfg, lastStats) => new Function("cfg", "lastStats", `${src}; return { ${names} };`)(cfg, lastStats);
const boot = load("bootParts", partsSrc), snow = load("snowHeat, snowSeason", heatSrc + seasonSrc), away = load("awayGame", gameSrc);

// -= Fail with a reason =-
function check(ok, why) {
  if (!ok) throw new Error(why);
}


// --== CASES ==--

const s = { cpu: { name: "Ryzen 9 5900X", temp: 70 }, gpu: { name: "RX 6900 XT", temp: 40 }, ram: { label: "DDR4-3800", total: 34359738368 },
  disks: [{ mount: "C:\\" }, { mount: "D:\\" }], net: { name: "Ethernet" }, lhm: true, fps: { status: "on" }, obs: { status: "off" }, kinds: { "game.exe": "game" } };
const rows = boot().bootParts(s);
check(rows[0].name === "RYZEN 9 5900X" && rows[0].st === "OK", "boot names the real CPU");
check(rows[2].name === "DDR4-3800 32 GB", "boot names the RAM and its size");
check(rows[3].name === "2 DRIVES // C: D:", "boot lists the drives");
check(rows.at(-1).k === "OBS" && rows.at(-1).st === "LATE" && rows.at(-1).cls === "warn", "a source that is not on shows LATE in amber");
const empty = boot().bootParts(null);
check(empty.every((r) => r.st !== "OK") && !empty.some((r) => r.k === "OBS"), "no reading shows every part late and leaves OBS out");
check(boot().bootParts({ ...s, lhm: false }).find((r) => r.k === "LHM").st === "MISSING", "no sensor link shows MISSING");
const hot = { temp_hot: { cpu: 90, gpu: 85 } };
check(snow(hot, s).snowHeat("cpu") === 0.5, "a 70 C CPU melts at half speed");
check(snow(hot, s).snowHeat("gpu") === 0, "a cool GPU keeps its snow");
check(snow(hot, s).snowHeat("") === 0, "panels with no part keep their snow");
check(snow({ ...hot, snow_when: "always" }, s).snowSeason() === true, "snow all year when set");
check(snow({ ...hot, snow_when: "december" }, s).snowSeason() === (new Date().getMonth() === 11), "snow only in December by default");
check(away({}, s).awayGame() === true && away({}, { kinds: { "chrome.exe": "app" } }).awayGame() === false, "a running game keeps away mode off");
console.log("FUN OK");
