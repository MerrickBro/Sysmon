// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8").replace(/\r\n/g, "\n");
const body = src.match(/function peakTick\([\s\S]*?\n}\n/)[0];
const TICKS = Number(src.match(/const TICKS = (\d+);/)[1]);
const peakTick = (list, refresh) => new Function("cfg", "TICKS", `${body}; return peakTick;`)({ refresh_ms: refresh }, TICKS)(list);

// -= Check one history =-
function check(list, refresh, want, why) {
  const got = peakTick(list, refresh);
  if (got !== want) throw new Error(`${why}: got ${got}, want ${want}`);
}


// --== CASES ==--

check([], 500, -1, "no readings");
check([0, 0, null], 500, -1, "idle");
check([10, 100, 20], 500, TICKS - 1, "full load is the last tick");
check([50], 500, Math.round(TICKS / 2) - 1, "half load");
check([90, ...Array(120).fill(10)], 500, Math.round(0.1 * TICKS) - 1, "a spike older than a minute is dropped");
check([...Array(100).fill(10), 90, ...Array(19).fill(10)], 500, Math.round(0.9 * TICKS) - 1, "a spike 10 s ago stays");
check([90, ...Array(29).fill(10)], 2000, Math.round(0.9 * TICKS) - 1, "slow readings still cover a minute");
check([90, ...Array(30).fill(10)], 2000, Math.round(0.1 * TICKS) - 1, "slow readings drop what is past a minute");
console.log("PEAK TICK OK");
