// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const detail = fs.readFileSync(path.join(__dirname, "..", "ui", "detail.js"), "utf8").replace(/\r\n/g, "\n");
const src = detail.match(/const SPEC_KINDS = [^\n]*\n/)[0] + detail.match(/function specRows\([\s\S]*?\n}\n/)[0];
const specRows = new Function("specCache", "fix", `${src}; return specRows;`)(null, (v, d = 0) => Number(v).toFixed(d));
const SP = { ready: true, cpu: [["CORES", "12 CORES // 24 THREADS"]], board: [["BOARD", "ASUS"]], gpu: [["MAKER", "AMD"]], display: [["MAIN DISPLAY", "2560 x 1440 @ 240 Hz"]],
  ram: [["INSTALLED", "32 GB"]], sticks: [["DIMM A2", "16 GB"]], disk: { "C:": [["MODEL", "SAMSUNG"]] }, net: { Ethernet: [["LINK SPEED", "2.5 Gbps"]] } };
const S = { gpu: { vram_total: 16368 }, net: { name: "Ethernet" } };

// -= Fail with a reason =-
function check(ok, why) {
  if (!ok) throw new Error(why);
}


// --== CASES ==--

const keys = (rows) => rows.map((r) => r[0]).join(",");
check(keys(specRows("cpu", null, S, SP)) === "CORES,BOARD", "cpu page shows cpu and board rows");
check(keys(specRows("gpu", null, S, SP)) === "VRAM,MAKER,MAIN DISPLAY", "gpu page leads with vram");
check(specRows("gpu", null, S, SP)[0][1] === "16 GB", "vram rounds to a sold size");
check(keys(specRows("ram", null, S, SP)) === "INSTALLED,DIMM A2", "ram page lists sticks after totals");
check(keys(specRows("disk", "C:", S, SP)) === "MODEL", "drive page picks its own letter");
check(specRows("disk", "Z:", S, SP).length === 0, "unknown drive shows nothing");
check(keys(specRows("net", null, S, SP)) === "LINK SPEED", "network page picks the live adapter");
check(keys(specRows("fps", null, S, SP)) === "MAIN DISPLAY", "fps page shows the display");
check(specRows("alerts", null, S, SP).length === 0, "log pages show no specs");
check(specRows("cpu", null, S, { ready: false }).at(-1)[1] === "READING FROM WINDOWS...", "says when Windows is still answering");
check(specRows("cpu", null, S, { ready: false, error: "SPECS NEED WINDOWS" }).at(-1)[1] === "SPECS NEED WINDOWS", "says why there are none");
check(keys(specRows("gpu", null, S, { ready: false })) === "VRAM,SPECS", "vram shows before Windows answers");

console.log("SPECS UI OK");
