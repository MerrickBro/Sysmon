// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const read = (f) => fs.readFileSync(path.join(__dirname, "..", "ui", f), "utf8").replace(/\r\n/g, "\n");
const app = read("app.js"), detail = read("detail.js");
const fn = (src, name) => src.match(new RegExp(`function ${name}\\([\\s\\S]*?\\n}\\n`))[0];
const esc = detail.match(/^const esc = .*$/m)[0];
const bad = '<img src=x onerror="hit()">';
const el = () => ({ innerHTML: "", dataset: {}, classList: { add() {}, remove() {} } });
const clean = (html, why) => { if (/<img/i.test(html) || !/&lt;img/i.test(html)) throw new Error(`${why}: ${html}`); };

// --== NAMES FROM OUTSIDE NEVER BECOME PAGE CODE ==--

const box = el();
const renderParsec = new Function("$", `${esc}\n${fn(detail, "renderParsec")}; return renderParsec;`)(() => box);
const host = { user: "Friend", host: "PC", players: 1, max: 4, online: true };
const event = { t: 1, user: "Friend", up: true };
for (const [why, p] of Object.entries({
  user: { hosts: [{ ...host, user: bad }] }, host: { hosts: [{ ...host, host: bad }] }, players: { hosts: [{ ...host, players: bad }] },
  max: { hosts: [{ ...host, max: bad }] }, event: { events: [{ ...event, user: bad }] }, watch: { watch: [bad] },
})) {
  renderParsec({ status: "on", ...p });
  clean(box.innerHTML, `parsec ${why}`);
}
renderParsec({ status: "on", hosts: [{ ...host, watch: true }], events: [event], watch: ["Friend"] });
for (const want of ["<span>FRIEND *</span><span>PC</span><span>1/4</span>", "CAME ON", "WATCHING: FRIEND"]) if (!box.innerHTML.includes(want)) throw new Error(`parsec lost ${want}`);

const note = el();
const toast = new Function("$", "setTimeout", "clearTimeout", `let toastTimer; ${esc}\n${fn(app, "toast")}; return toast;`)(() => note, () => 0, () => {});
toast(bad, "SUB"); clean(note.innerHTML, "toast");
toast("TEXT", bad); clean(note.innerHTML, "toast small line");
toast("SAVED", "A // B");
if (note.innerHTML !== "&gt; SAVED<small>A // B</small>") throw new Error(`plain toast changed: ${note.innerHTML}`);

const ping = el();
new Function("$", "fix", "push", "hist", `${esc}\n${fn(app, "renderPing")}; return renderPing;`)(() => ping, String, () => {}, {})([{ name: bad, ms: 5 }]);
clean(ping.innerHTML, "ping target");
console.log("ESCAPE OK");
