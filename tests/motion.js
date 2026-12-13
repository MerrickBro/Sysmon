// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const read = (f) => fs.readFileSync(path.join(__dirname, "..", "ui", f), "utf8").replace(/\r\n/g, "\n");
const app = read("app.js"), detail = read("detail.js");
const sweepSrc = app.match(/const SWEEP_UP = [^\n]*\n/)[0] + app.match(/function sweepValue\([\s\S]*?\n}\n/)[0] + app.match(/const SWEEP_MS = [^\n]*\n/)[0];
const { sweepValue, SWEEP_UP, SWEEP_HOLD, SWEEP_MS } = new Function(`${sweepSrc}; return { sweepValue, SWEEP_UP, SWEEP_HOLD, SWEEP_MS };`)();
const drawSrc = detail.match(/const DRAW_IN_MS = [^\n]*\n/)[0] + detail.match(/function drawInAmount\([\s\S]*?\n}\n/)[0];
const drawIn = (ms, cfg) => new Function("cfg", `${drawSrc}; return drawInAmount;`)(cfg)(ms);
const DRAW_IN_MS = Number(detail.match(/const DRAW_IN_MS = (\d+);/)[1]);

// -= Fail with a reason =-
function check(ok, why) {
  if (!ok) throw new Error(why);
}


// --== CASES ==--

check(sweepValue(-50, 40) === 0, "sweep waits at zero before it starts");
check(sweepValue(0, 40) === 0, "sweep starts at zero");
check(sweepValue(SWEEP_UP / 2, 40) > 50, "sweep climbs fast at first");
check(sweepValue(SWEEP_UP + SWEEP_HOLD / 2, 40) === 100, "sweep holds at full");
check(Math.abs(sweepValue(SWEEP_MS, 40) - 40) < 1e-9, "sweep lands on the reading");
check(Math.abs(sweepValue(SWEEP_MS, 0) - 0) < 1e-9, "sweep lands on zero when idle");
check(Math.abs(sweepValue(SWEEP_MS, 100) - 100) < 1e-9, "sweep stays at full when full");
let last = 0;
for (let e = 0; e <= SWEEP_UP; e += 10) { const v = sweepValue(e, 40); check(v >= last, `sweep climbs without dipping at ${e} ms`); last = v; }
for (let e = SWEEP_UP + SWEEP_HOLD; e <= SWEEP_MS; e += 10) { const v = sweepValue(e, 40); check(v <= last + 1e-9 && v >= 40 - 1e-9, `sweep falls without overshoot at ${e} ms`); last = v; }
check(drawIn(0, { anim_fps: 25 }) === 0, "graphs start empty");
check(drawIn(DRAW_IN_MS / 2, { anim_fps: 25 }) > 0.5, "graphs draw fast at first");
check(drawIn(DRAW_IN_MS, { anim_fps: 25 }) === 1, "graphs end whole");
check(drawIn(-20, { anim_fps: 25 }) === 0, "a clock step back draws nothing yet");
check(drawIn(0, { anim_fps: 25, draw_in: false }) === 1, "switched off draws whole at once");
check(drawIn(0, { anim_fps: 0 }) === 1, "no animation draws whole at once");
console.log("MOTION OK");
