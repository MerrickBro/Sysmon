// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8").replace(/\r\n/g, "\n");
const body = src.match(/const PANELS = [^\n]*\n/)[0] + src.match(/function panelGrid\([\s\S]*?\n}\n/)[0];
const panelGrid = new Function(`${body}; return panelGrid;`)();
const ALL = ["clock", "fps", "procs", "cpu", "gpu", "ram", "net", "storage"];

// -= Compare one layout =-
function check(shown, areas, rows, mid) {
  const g = panelGrid(shown);
  if (g.areas !== areas || g.rows !== rows || g.mid !== mid) throw new Error(`${shown}: got ${g.areas} | ${g.rows} | ${g.mid}`);
  for (const line of g.areas.match(/"[^"]+"/g)) if (line.split(" ").length !== 6) throw new Error(`${shown}: row is not 6 columns: ${line}`);
}

// --== LAYOUTS ==--

check(ALL, '"t t t t t t" "c c c f f f" "m m m m m m" "r r n n d d"', "40px 196px 1fr 316px", "330px 1fr 1fr");
check(["fps", "cpu", "gpu", "ram", "net"], '"t t t t t t" "f f f f f f" "m m m m m m" "r r r n n n"', "40px 196px 1fr 316px", "1fr 1fr");
check(["cpu", "gpu", "ram"], '"t t t t t t" "m m m m m m" "r r r r r r"', "40px 1fr 316px", "1fr 1fr");
check(["clock", "fps", "ram", "net", "storage"], '"t t t t t t" "c c c f f f" "r r n n d d"', "40px 196px 1fr", "");
check(["clock"], '"t t t t t t" "c c c c c c"', "40px 1fr", "");
check(["procs"], '"t t t t t t" "m m m m m m"', "40px 1fr", "1fr");
check(["storage", "gpu", "made-up"], '"t t t t t t" "m m m m m m" "d d d d d d"', "40px 1fr 316px", "1fr");
if (panelGrid(["net", "clock"]).on.join() !== "clock,net") throw new Error("panels keep their fixed order");
console.log("PANEL LAYOUT OK");
