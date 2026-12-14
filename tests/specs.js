// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const detail = fs.readFileSync(path.join(__dirname, "..", "ui", "detail.js"), "utf8").replace(/\r\n/g, "\n");
const pick = (re) => detail.match(re)[0];
const src = pick(/const SPEC_KINDS = [^\n]*\n/) + pick(/const SPEC_NAMES = [^\n]*\n/) + pick(/function specPage\([\s\S]*?\n}\n/) + pick(/function specSection\([\s\S]*?\n}\n/);
const esc = (t) => String(t ?? "").replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;" })[c]);
const [specPage, specSection] = new Function("specCache", "fix", "esc", `${src}; return [specPage, specSection];`)(null, (v, d = 0) => Number(v).toFixed(d), esc);
const ALL = (t, rows) => ({ title: t, head: ["NAME", "X"], table: rows });
const SP = { ready: true, pages: {
  cpu: [{ title: "PROCESSOR", rows: [["NAME", "RYZEN"], ["CORES", "12"]] }],
  gpu: [{ title: "CARD", rows: [["NAME", "RX 6900 XT"], ["MAKER", "AMD"]] }, ALL("ALL GRAPHICS ADAPTERS", [["RX 6900 XT", "1"]])],
  ram: [{ title: "SUMMARY", rows: [["INSTALLED", "32 GB"]] }, { title: "STICKS", head: ["SLOT", "SIZE"], table: [["DIMM A2", "16 GB"]] }],
  fps: [{ title: "DISPLAY", rows: [["MAIN DISPLAY", "2560 x 1440"]] }],
  disk: { "C:": [{ title: "DRIVE", rows: [["MODEL", "SAMSUNG"]] }, ALL("ALL DRIVES", [["C:", "SAMSUNG"], ["D:", "WD <HDD>"]])] },
  net: { Ethernet: [{ title: "ADAPTER", rows: [["LINK SPEED", "2.5 Gbps"]] }, ALL("ALL ADAPTERS", [["ETHERNET", "REALTEK"], ["WI-FI", "INTEL"]])] },
} };
const S = { gpu: { vram_total: 16368 }, net: { name: "Ethernet" } };

// -= Fail with a reason =-
function check(ok, why) {
  if (!ok) throw new Error(why);
}


// --== CASES ==--

const titles = (secs) => secs.map((x) => x.title).join(",");
const keys = (sec) => sec.rows.map((r) => r[0]).join(",");
check(titles(specPage("cpu", null, S, SP)) === "PROCESSOR", "cpu page has its sections");
const gpu = specPage("gpu", null, S, SP);
check(keys(gpu[0]) === "NAME,VRAM,MAKER" && gpu[0].rows[1][1] === "16 GB", "vram goes after the card name, as a sold size");
check(keys(SP.pages.gpu[0]) === "NAME,MAKER", "adding vram leaves the cached page alone");
check(titles(specPage("ram", null, S, SP)) === "SUMMARY,STICKS", "ram page has sticks table");
check(specPage("disk", "C:", S, SP)[1].mark === "C:", "drive table marks the open drive");
check(specPage("disk", "Z:", S, SP).at(-1).rows[0][1] === "WINDOWS REPORTED NOTHING FOR THIS PART", "unknown drive says so");
check(specPage("net", null, S, SP)[1].mark === "ETHERNET", "adapter table marks the live adapter");
check(titles(specPage("fps", null, S, SP)) === "DISPLAY", "fps page shows the display");
check(specPage("alerts", null, S, SP).length === 0, "log pages have no specs");
check(specPage("cpu", null, S, { ready: false }).at(-1).rows[0][1] === "READING FROM WINDOWS...", "says when Windows is still answering");
check(specPage("cpu", null, S, { ready: false, error: "SPECS NEED WINDOWS" }).at(-1).rows[0][1] === "SPECS NEED WINDOWS", "says why there are none");
check(titles(specPage("gpu", null, S, { ready: false })) === "CARD,SPECS", "vram shows before Windows answers");
const html = specPage("disk", "C:", S, SP).map(specSection).join("");
check(html.includes('<tr class="on"><td title="C:">C:</td>'), "marked row gets its class");
check(html.includes("WD &lt;HDD&gt;") && !html.includes("<HDD>"), "table text is escaped");
check((html.match(/<th>/g) || []).length === 2, "table has a header row");

console.log("SPECS UI OK");
