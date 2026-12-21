// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "detail.js"), "utf8").replace(/\r\n/g, "\n");
const sessionGain = new Function(`${src.match(/function sessionGain\([\s\S]*?\n}\n/)[0]}; return sessionGain;`)();
const run = (avg, low1, fps_secs = 600) => ({ avg, low1, fps_secs });
const same = (got, want, why) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${why}: ${JSON.stringify(got)}`); };

// --== LATEST SESSION AGAINST THE ONES BEFORE ==--

same(sessionGain([run(110, 90), run(100, 100), run(100, 100)]), { n: 2, avg: 10, low1: -10 }, "gain");
same(sessionGain([run(120, 60), ...Array(8).fill(run(100, 50))]), { n: 5, avg: 20, low1: 20 }, "five before at most");
same(sessionGain([run(110, 90)]), null, "one session");
same(sessionGain([run(110, 90, 20), run(100, 90), run(100, 90)]), null, "too short to compare");
same(sessionGain([run(null, null, 0), run(100, 90), run(100, 90)]), null, "no frames seen");
same(sessionGain([run(110, null), run(100, 90)]), { n: 1, avg: 10, low1: null }, "no 1% low");
same(sessionGain([]), null, "nothing played");
console.log("SESSIONS OK");
