// --== VARIABLES ==--

let detailKind = null;
let sensorCache = {};
let sensorTime = 0;
let detailArmed = null, detailArmTimer, detailHover = null, procsIn = false, procsOrder = [], detailSpec = null, mapState = null;
let detailRange = "1m", histData = null, histAt = 0, alertCache = [], alertAt = 0;
let onlyProg = null;
const RANGES = { "1m": "LAST 1 MIN", "10m": "LAST 10 MIN", "30m": "LAST 30 MIN", "1h": "LAST 1 H", "6h": "LAST 6 H", "12h": "LAST 12 H", "24h": "LAST 24 H", "7d": "LAST 7 DAYS" };

const MB = 1048576;
const GB = 1073741824;
const MAP_COLORS = ["#b0ffe0", "#b0e0ff", "#d0b0ff", "#ffe0b0", "#ffb0c0", "#80c8ff", "#80ffc8", "#ffc8e8"];
const gb = (v) => `${fix(v / GB, 1)} GB`;
// -= Cooling figure: degrees over a 25 C room per watt, lower is better =-
const coolFmt = (v) => `${fix(v, 2)}°C/W`;
const coolNote = (c) => (c ? `TODAY ${c.today != null ? fix(c.today, 2) : "--"} // 7 DAYS ${c.week != null ? fix(c.week, 2) : "--"} // 30 DAYS ${c.month != null ? fix(c.month, 2) : "--"} // LOWER IS BETTER` : "LOWER IS BETTER");

// -= The speed buttons of one fan: down, up, automatic, and off for a case fan =-
function fanButtons(f) {
  const btn = (pct, text, on) => `<button class="fb${on ? " on" : ""}" data-fan="${esc(f.ctl)}" data-pct="${pct}">${text}</button>`, at = f.manual ?? f.pct ?? 50;
  return btn(Math.max(30, at - 10), "-") + btn(Math.min(100, Math.max(30, at + 10)), "+") + btn("", "AUTO", f.manual == null) + (f.stop ? btn(0, "OFF", f.manual === 0) : "");
}

// -= Speed of every fan over the last two minutes =-
const fanHist = {};
function pushFans(s) {
  for (const f of s.fans || []) {
    const list = fanHist[f.name] || (fanHist[f.name] = []);
    list.push(f.rpm || 0);
    while (list.length > HISTORY) list.shift();
  }
}

const FAN_PRESETS = { quiet: [[30, 30], [50, 30], [65, 45], [75, 70], [85, 100]], balanced: [[30, 30], [50, 40], [65, 55], [75, 80], [85, 100]], cool: [[30, 40], [45, 55], [60, 75], [70, 90], [80, 100]] };
const FAN_SRC = [["cpu", "CPU"], ["gpu", "GPU"], ["max", "HOTTER OF THE TWO"]];
const FC = { x: (t) => 70 + ((t - 20) / 80) * 1110, y: (p) => 20 + ((100 - p) / 100) * 450, t: (x) => 20 + ((x - 70) / 1110) * 80, p: (y) => 100 - ((y - 20) / 450) * 100 };
let fanSel = null, fanDraft = null, fanDrag = -1;

// -= The curve being edited for the picked fan: its own, or BALANCED until one is saved =-
function draftOf(f) {
  if (fanDraft?.id === f.ctl && fanDraft.dirty) return fanDraft;
  const c = f.curve || { src: /gpu/i.test(f.name) ? "gpu" : "cpu", points: FAN_PRESETS.balanced };
  return (fanDraft = { id: f.ctl, src: c.src, points: c.points.map((p) => [...p]), use: new Set([f.ctl]), dirty: false });
}

// -= Percent a curve asks for at a temperature =-
function curveAt(points, temp) {
  if (temp <= points[0][0]) return points[0][1];
  for (let i = 1; i < points.length; i++) {
    const [a, p] = points[i - 1], [b, q] = points[i];
    if (temp <= b) return Math.round(p + ((q - p) * (temp - a)) / (b - a));
  }
  return points.at(-1)[1];
}

// -= Move one point, kept between its neighbours and over the 30% floor =-
function movePoint(points, i, t, p) {
  const prev = points[i - 1], next = points[i + 1], clamp = (v, lo, hi) => Math.round(Math.max(lo, Math.min(hi, v)));
  points[i] = [clamp(t, prev ? prev[0] + 2 : 20, next ? next[0] - 2 : 100), clamp(p, prev ? prev[1] : 30, next ? next[1] : 100)];
}

// -= One fan as a card with its speed graph =-
function fanCard(f, open) {
  const list = fanHist[f.name] || [], top = Math.max(1, ...list) * 1.15, n = Math.max(2, HISTORY);
  const pts = list.map((v, i) => `${(((n - list.length + i) / (n - 1)) * 300).toFixed(1)},${(96 - (v / top) * 92).toFixed(1)}`);
  const line = pts.length > 1 ? `<polygon points="${pts[0].split(",")[0]},96 ${pts.join(" ")} 300,96"/><polyline points="${pts.join(" ")}"/>` : "";
  const mode = f.curve && open ? (f.manual == null ? "BOARD UNTIL COOLER" : "CURVE") : f.manual != null ? "SET HERE" : f.ctl ? "BOARD" : "READ ONLY";
  return `<div class="fc-card${f.ctl && f.ctl === fanSel ? " on" : ""}${f.ctl ? " pick" : ""}${f.rpm || f.manual === 0 ? "" : " warn"}"${f.ctl ? ` data-fan-pick="${esc(f.ctl)}"` : ""}><div><span>${esc(f.name.toUpperCase())}</span><b>${f.manual === 0 ? "OFF" : f.rpm ? `${fix(f.rpm)} RPM` : "STOPPED"}</b></div><svg viewBox="0 0 300 96" preserveAspectRatio="none">${line}</svg><div class="dim"><span>${f.pct != null ? `${fix(f.pct)}%` : "-"}</span><span>${mode}</span></div></div>`;
}

// -= The curve with its points, the 30% floor and where the PC is now =-
function curveSvg(d) {
  const { x, y } = FC, s = lastStats || {}, line = [[20, d.points[0][1]], ...d.points, [100, d.points.at(-1)[1]]].map(([t, p]) => `${x(t)},${y(p)}`).join(" ");
  let g = "";
  for (let t = 20; t <= 100; t += 10) g += `<line class="gl" x1="${x(t)}" x2="${x(t)}" y1="20" y2="470"/><text x="${x(t)}" y="498" text-anchor="middle">${t}°C</text>`;
  for (let p = 0; p <= 100; p += 20) g += `<line class="gl" x1="70" x2="1180" y1="${y(p)}" y2="${y(p)}"/><text x="58" y="${y(p) + 6}" text-anchor="end">${p}%</text>`;
  g += `<rect class="floor" x="70" y="${y(30)}" width="1110" height="${470 - y(30)}"/><text x="1170" y="${y(30) + 26}" text-anchor="end">30% MINIMUM</text><polygon class="fill" points="70,470 ${line} 1180,470"/><polyline class="line" points="${line}"/>`;
  const temps = (d.src === "max" ? ["cpu", "gpu"] : [d.src]).map((k) => s[k]?.temp).filter((v) => v != null), now = temps.length ? Math.max(...temps) : null;
  if (now != null) {
    const at = Math.max(20, Math.min(100, now)), pct = curveAt(d.points, now), left = at > 45;
    g += `<line class="now" x1="${x(at)}" x2="${x(at)}" y1="20" y2="470"/><circle class="now" cx="${x(at)}" cy="${y(pct)}" r="8"/><text class="now" x="${x(at) + (left ? -14 : 14)}" y="${y(pct) - 18}" text-anchor="${left ? "end" : "start"}">NOW ${fix(now)}°C // ${pct}%</text>`;
  }
  return g + d.points.map(([t, p], i) => `<rect class="pt${i === fanDrag ? " on" : ""}" x="${x(t) - 9}" y="${y(p) - 9}" width="18" height="18"/>` + (i === fanDrag ? `<text class="pt" x="${Math.min(1080, x(t) + 18)}" y="${y(p) + 30}">${t}°C // ${p}%</text>` : "")).join("");
}

// -= Buttons beside the curve =-
function curveSide(d, f, fans, open) {
  if (!open) return `<button class="fb" data-fan-unlock>[ UNLOCK FAN CONTROL ]</button>`;
  const btn = (attr, text, on, cls = "") => `<button class="fc-b${on ? " on" : ""}${cls}" ${attr}>${text}</button>`, row = (label, html) => `<div class="fc-l">${label}</div><div class="fc-r">${html}</div>`;
  const same = (p) => JSON.stringify(p) === JSON.stringify(d.points), at = f.manual ?? f.pct ?? 50;
  const set = (pct, text, on) => `<button class="fb${on ? " on" : ""}" data-fan="${esc(f.ctl)}" data-pct="${pct}">${text}</button>`;
  return row("FOLLOWS", FAN_SRC.map(([k, t]) => btn(`data-fc-src="${k}"`, t, d.src === k)).join(""))
    + row("START FROM", Object.entries(FAN_PRESETS).map(([k, p]) => btn(`data-fc-preset="${k}"`, k.toUpperCase(), same(p))).join(""))
    + row("USE FOR", fans.filter((x) => x.ctl).map((x) => btn(`data-fc-use="${esc(x.ctl)}"`, esc(x.name.toUpperCase()), d.use.has(x.ctl))).join(""))
    + row("CURVE", btn("data-fc-save", f.curve && !d.dirty ? "SAVED" : "SAVE", d.dirty || !f.curve) + set("", "BACK TO BOARD", f.manual == null && !f.curve))
    + row("FIXED SPEED", set(Math.max(30, at - 10), "-") + set(Math.min(100, Math.max(30, at + 10)), "+") + (f.stop ? set(0, "OFF", f.manual === 0) : ""))
    + `<div class="fc-l">ALL FANS RETURN TO THE BOARD AT 85°C, OR 75°C WITH ONE OFF</div><div class="fc-r"><button class="fb" data-fan-lock>LOCK FAN CONTROL</button></div>`;
}

// -= The fans screen: a card per fan, and the curve of the picked one =-
function renderFans() {
  const s = lastStats || {}, fans = s.fans || [], open = !!s.fan_control, box = $("#d-grid"), can = fans.filter((f) => f.ctl);
  if (!can.some((f) => f.ctl === fanSel)) fanSel = can[0]?.ctl ?? null;
  const f = can.find((x) => x.ctl === fanSel);
  box.dataset.layout = "fans";
  if (box._html !== "fans") {
    box.innerHTML = `<div class="fc-cards"></div><div class="fc-box"><div class="fc-chart"><div class="fc-t"></div><svg viewBox="0 0 1225 510"></svg></div><div class="fc-side"></div></div><div class="fc-none"></div>`;
    box._html = "fans";
  }
  const [cards, panel, none] = box.children, [chart, side] = panel.children;
  cards.style.gridTemplateColumns = `repeat(${Math.max(3, Math.min(6, fans.length))}, minmax(0, 1fr))`;
  cards.classList.toggle("many", fans.length > 6);
  setHTML(cards, fans.map((x) => fanCard(x, open)).join(""));
  panel.hidden = !f;
  setHTML(none, f ? "" : fans.length ? "NO FAN ON THIS PC TAKES ORDERS" : "NO FANS FOUND<small>FANS COME FROM LIBREHARDWAREMONITOR</small>");
  if (!f) return;
  const d = draftOf(f);
  panel.classList.toggle("locked", !open);
  setText(chart.children[0], `> CURVE :: ${f.name.toUpperCase()}${!open ? "" : d.dirty ? " // NOT SAVED" : f.curve ? "" : " // NOT IN USE"}`);
  setHTML(chart.children[1], curveSvg(d));
  setHTML(side, curveSide(d, f, fans, open));
}

// -= Picks, presets and SAVE on the fans screen =-
async function curveClick(e) {
  const b = e.target.closest("[data-fan-pick], [data-fc-src], [data-fc-preset], [data-fc-use], [data-fc-save]");
  if (!b) return;
  const d = fanDraft, k = b.dataset;
  if (k.fanPick) { fanSel = k.fanPick; if (d?.id !== fanSel) fanDraft = null; }
  else if (!d) return;
  else if (k.fcSrc) { d.src = k.fcSrc; d.dirty = true; }
  else if (k.fcPreset) { d.points = FAN_PRESETS[k.fcPreset].map((p) => [...p]); d.dirty = true; }
  else if (k.fcUse) { if (k.fcUse !== d.id) d.use.has(k.fcUse) ? d.use.delete(k.fcUse) : d.use.add(k.fcUse); d.dirty = true; }
  else {
    const r = await fanPost({ act: "curve", ids: [...d.use], src: d.src, points: d.points });
    if (!r.ok) return;
    for (const x of lastStats?.fans || []) if (d.use.has(x.ctl)) x.curve = r.curve;
    d.dirty = false;
    toast("FAN CURVE SAVED", `${d.use.size} FAN${d.use.size === 1 ? "" : "S"}`);
  }
  if (detailKind?.[0] === "fans") renderFans();
}

// -= Drag a point of the curve =-
function curveDrag(e) {
  const svg = $("#d-grid .fc-chart svg"), d = fanDraft;
  if (detailKind?.[0] !== "fans" || !svg || !d || !lastStats?.fan_control) return;
  const at = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  if (e.type === "pointerdown") {
    const far = d.points.map(([t, p]) => Math.hypot(FC.x(t) - at.x, FC.y(p) - at.y)), near = Math.min(...far);
    if (!e.target.closest(".fc-chart") || near > 34) return;
    fanDrag = far.indexOf(near);
    e.preventDefault();
  } else if (fanDrag < 0) return;
  else if (e.type === "pointermove") { movePoint(d.points, fanDrag, FC.t(at.x), FC.p(at.y)); d.dirty = true; }
  else fanDrag = -1;
  renderFans();
}

// -= Every fan LHM reports, as a block above the program list, with speed buttons once the user has unlocked fan control =-
function fansBlock(s) {
  const fans = s.fans || [];
  if (!fans.length) return {};
  const open = !!s.fan_control, can = fans.some((f) => f.ctl);
  const rows = fans.map((f) => {
    const now = f.rpm ? `${fix(f.rpm)} RPM${f.pct != null ? ` // ${fix(f.pct)}%` : ""}` : "STOPPED";
    return [esc(f.name.toUpperCase()), now + (open && f.ctl ? ` ${fanButtons(f)}` : ""), f.rpm ? (f.manual != null ? "ok" : "") : f.manual === 0 ? "" : "warn"];
  });
  if (can) rows.push(["FAN CONTROL", open ? '<button class="fb" data-fan-lock>LOCK</button>' : '<button class="fb" data-fan-unlock>UNLOCK</button>', ""]);
  return { small: true, title: "FANS", info: rows };
}

// -= Clicks on the fan buttons =-
function fanClick(e) {
  const b = e.target.closest(".fb");
  if (!b) return false;
  if (b.dataset.fanUnlock != null) askFans();
  else if (b.dataset.fanLock != null) fanPost({ act: "lock" });
  else fanPost({ act: "set", id: b.dataset.fan, pct: b.dataset.pct === "" ? null : +b.dataset.pct });
  return true;
}

const DETAIL = {
  cpu: (s) => ({
    title: `> CPU :: ${(s.cpu?.name || "-").toUpperCase()}${s.cpu?.throttle && cfg.show_throttle !== false ? "  // THROTTLING" : ""}`,
    sensors: "cpu",
    layout: "six",
    procs: { list: cpuList(s).map((x) => ({ ...x, cols: [[`${fix(x.pct, 1)}%`, "on"], [memOf(s)[x.name] ? bytes(memOf(s)[x.name]) : "-"]] })), head: ["CPU", "MEMORY"], counts: countOf(s), ...fansBlock(s) },
    cards: [
      { k: "LOAD", key: "cpu.load", max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "TEMPERATURE", key: "cpu.temp", max: 100, fmt: (v) => `${fix(v)}°C`, c: "--warn" },
      { k: "CLOCK", key: "cpu.clock", fmt: (v) => `${fix(v)} MHz`, c: "--ok" },
      { k: "POWER", key: "cpu.power", fmt: (v) => `${fix(v, 1)} W`, c: "--up" },
      { k: "COOLING", key: "cpu.cool", fmt: coolFmt, c: "--hot", span: 2, idle: false, now: s.cpu?.cool != null ? coolFmt(s.cpu.cool) : "IDLE", mm: coolNote(s.cooling?.cpu) },
      ...coresCard(s.cpu || {}),
    ],
  }),
  gpu: (s) => ({
    title: `> GPU :: ${(s.gpu?.name || "-").toUpperCase()}${s.gpu?.limits?.length ? `  // LIMIT: ${s.gpu.limits.join(" + ")}` : ""}`,
    sensors: "gpu",
    layout: s.gpu?.enc != null ? "eight" : "six",
    procs: { list: (s.gpu?.users || []).map((x) => ({ ...x, cols: [[`${fix(x.pct, 1)}%`, "on"], [bytes(x.vram)], [s.gpu?.vram_total ? `${fix((x.vram / (s.gpu.vram_total * MB)) * 100)}%` : "-"]] })), head: ["GPU", "VRAM", "OF VRAM"], counts: countOf(s), small: true, title: "COOLING // °C OVER ROOM PER WATT // LOWER IS BETTER",
      info: s.cooling?.gpu ? [["NOW", s.gpu?.cool != null ? coolFmt(s.gpu.cool) : "IDLE", ""], ["TODAY // 7 DAYS // 30 DAYS", ["today", "week", "month"].map((k) => (s.cooling.gpu[k] != null ? fix(s.cooling.gpu[k], 2) : "--")).join(" // "), ""]] : null },
    cards: [
      { k: "LOAD", key: "gpu.load", max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "TEMPERATURE", key: "gpu.temp", max: 110, fmt: (v) => `${fix(v)}°C`, c: "--warn" },
      { k: "HOT SPOT", key: "gpu.hot", max: 110, fmt: (v) => `${fix(v)}°C`, c: "--hot" },
      { k: "CLOCK", mm: s.gpu?.mem_clock ? `MEMORY ${fix(s.gpu.mem_clock)} MHz` : undefined, key: "gpu.clock", fmt: (v) => `${fix(v)} MHz`, c: "--ok" },
      { k: "POWER", key: "gpu.power", fmt: (v) => `${fix(v, 1)} W`, c: "--up" },
      { k: "FAN", key: "gpu.fan", max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      ...(s.gpu?.enc != null ? [
        { k: "ENCODER", key: "gpu.enc", max: 100, fmt: (v) => `${fix(v)}%`, c: "--hot" },
        { k: "DECODER", key: "gpu.dec", max: 100, fmt: (v) => `${fix(v)}%`, c: "--bright" },
      ] : []),
    ],
  }),
  net: (s) => ({
    title: `> NET :: ${(s.net?.name || "-").toUpperCase()}  ${s.net?.ip || ""}`,
    sensors: null,
    procs: netProcs(s.net || {}, s),
    cards: [
      { k: "DOWNLOAD", key: "net.down", fmt: (v) => rate(v).join(" "), c: "--ok" },
      { k: "UPLOAD", key: "net.up", fmt: (v) => rate(v).join(" "), c: "--up" },
      ...(s.net?.ping || []).map((p) => ({ k: `PING ${p.name}`, key: `ping.${p.name}`, fmt: (v) => (v == null ? "LOST" : v < 0.1 ? "<1 ms" : `${fix(v, v < 10 ? 1 : 0)} ms`), c: "--warn" })),
    ],
  }),
  disk: (s, arg) => ({
    title: `> DRIVE :: ${arg}${healthOf(s, arg)?.model ? `  ${healthOf(s, arg).model.toUpperCase()}` : ""}`,
    sensors: null,
    procs: { ...diskHealth(healthOf(s, arg), arg), none: diskHealth(healthOf(s, arg), arg).empty, ...ioProcs(s), ...driveExtra(arg) },
    cards: [
      { k: "ACTIVE TIME", key: `disk.${arg}.act`, max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "READ", key: `disk.${arg}.read`, fmt: (v) => rate(v).join(" "), c: "--ok" },
      { k: "WRITE", key: `disk.${arg}.write`, fmt: (v) => rate(v).join(" "), c: "--up" },
      diskSpace(s, arg),
    ],
  }),
  ram: (s) => ramSpec(s),
  obs: (s) => obsSpec(s.obs || {}),
  fps: (s) => fpsSpec(s),
  alerts: () => ({ title: "> ALERT LOG", sensors: null, log: true, cards: [] }),
  games: () => ({ title: "> GAMES", sensors: null, log: true, custom: renderGames, cards: [] }),
  readings: () => ({ title: "> ALL READINGS :: LOWEST, AVERAGE, HIGHEST", sensors: null, log: true, custom: renderTally, cards: [] }),
  ranks: () => ({ title: "> RANKINGS", sensors: null, log: true, custom: renderRanks, cards: [] }),
  health: () => ({ title: "> HEALTH", sensors: null, log: true, custom: renderHealth, cards: [] }),
  fans: () => ({ title: "> FANS", sensors: null, log: true, custom: renderFans, cards: [] }),
  win11: () => ({ title: "> WINDOWS 11", sensors: null, log: true, custom: renderWin11, cards: [] }),
  versions: () => ({ title: "> VERSIONS", sensors: null, log: true, custom: renderVersions, cards: [] }),
  parsec: (s) => ({ title: `> PARSEC${s.parsec?.up?.length ? ` :: ${s.parsec.up.map((u) => u.user.toUpperCase()).join(", ")} ON` : ""}`, sensors: null, log: true, custom: () => renderParsec(s.parsec || {}), cards: [] }),
};

// -= CPU users, then every other running program at 0% so the find box reaches all of them =-
function cpuList(s) {
  const users = s.cpu?.users || [], seen = new Set(users.map((x) => x.name));
  return users.concat((s.procs?.all || []).filter((x) => !seen.has(x.name)).map((x) => ({ name: x.name, pct: 0 })));
}

// -= Program name -> memory and process count from the RAM list =-
const memOf = (s) => (s._mem || (s._mem = Object.fromEntries((s.procs?.all || []).map((x) => [x.name, x.bytes]))));
const countOf = (s) => (s._count || (s._count = Object.fromEntries((s.procs?.all || []).map((x) => [x.name, x.count]))));

// -= Programs by bandwidth =-
function netProcs(n, s) {
  const list = n.users || [];
  const top = Math.max(1, ...list.map((x) => x.down + x.up));
  const all = Math.max(1, list.reduce((a, x) => a + x.down + x.up, 0));
  const empty = { admin: "RUN SYSMON AS ADMIN FOR PER-PROGRAM TRAFFIC", error: "NETWORK TRACE FAILED // SEE SYSMON.LOG", off: "NETWORK TRACE OFF" }[n.users_status] || "NO TRAFFIC";
  const batts = cfg.batteries !== false ? s.batteries || [] : [];
  return {
    ...(batts.length ? { small: true, title: "BATTERIES", info: batts.map((b) => [esc(b.name.toUpperCase()), `${b.pct}%${b.plugged ? " // CHARGING" : ""}`, b.plugged ? "ok" : b.pct <= 15 ? "hot" : b.pct <= 30 ? "warn" : "ok"]) } : {}),
    head: ["DOWN", "UP", "SHARE"], empty, counts: countOf(s),
    list: list.map((x) => ({ name: x.name, pct: ((x.down + x.up) / top) * 100, cols: [[rate(x.down).join(" ").replace("/s", ""), "on"], [rate(x.up).join(" ").replace("/s", ""), "on"], [`${fix(((x.down + x.up) / all) * 100)}%`]] })),
  };
}

// -= Programs reading and writing right now, across every drive =-
function ioProcs(s) {
  const list = s.io_users || [];
  const all = Math.max(1, list.reduce((a, x) => a + x.read + x.write, 0));
  const short = (v) => (v >= 1 ? rate(v).join(" ").replace("/s", "") : "--");
  return {
    head: ["READ", "WRITE", "SHARE"], label: "PROGRAM // ALL DRIVES", empty: "NOTHING IS READING OR WRITING", counts: countOf(s),
    list: list.map((x) => ({ name: x.name, cols: [[short(x.read), x.read >= 1 ? "on" : ""], [short(x.write), x.write >= 1 ? "on" : ""], [`${fix(((x.read + x.write) / all) * 100)}%`]] })),
  };
}

// -= FPS view: the followed app, then one graph per app drawing frames =-
const FPS_COLORS = ["--ok", "--text", "--up", "--warn", "--hot", "--bright"];
let fpsSlots = [], fpsTint = {};

// -= Up to six apps in fixed slots: a new app takes the first free slot, the busiest first =-
function fpsOrder(names) {
  fpsSlots = fpsSlots.filter((n) => names.has(n));
  const work = (n) => (srcOf(`fpsapp.${n}`)[0] || []).reduce((a, v) => a + (v || 0), 0);
  const fresh = [...names].filter((n) => !fpsSlots.includes(n)).sort((a, b) => work(b) - work(a));
  fpsSlots = fpsSlots.concat(fresh).slice(0, 6);
  const used = new Set(fpsSlots.map((n) => fpsTint[n]));
  fpsTint = Object.fromEntries(fpsSlots.map((n) => [n, fpsTint[n] ?? FPS_COLORS.find((c) => !used.has(c) && used.add(c))]));
  return fpsSlots;
}

// -= Load per thread, with a temperature per core where the CPU reports one =-
function coresCard(c) {
  const t = c.threads || [], temps = c.core_temps || [];
  if (cfg.cores_card === false || t.length < 2) return [];
  const per = temps.length ? Math.max(1, Math.round(t.length / temps.length)) : 0;
  const busy = t.indexOf(Math.max(...t)), hot = temps.indexOf(Math.max(...temps));
  return [{ k: "CORES", wide: true, cls: "cores", draw: (ctx, cv) => drawCores(ctx, cv, t, temps, per),
    now: temps.length ? `HOTTEST ${fix(temps[hot])}°C // CORE ${hot + 1}` : `BUSIEST ${fix(t[busy])}% // THREAD ${busy + 1}`,
    mm: temps.length ? "LOAD PER THREAD // TEMPERATURE PER CORE" : "LOAD PER THREAD // THIS CPU REPORTS ONE TEMPERATURE, NOT ONE PER CORE" }];
}

// -= One cell per thread: a bar for load, its number and its core's temperature =-
function drawCores(ctx, cv, t, temps, per) {
  const w = cv.width, h = cv.height, rows = t.length > 16 ? 2 : 1, cols = Math.ceil(t.length / rows), gap = 8;
  const cw = (w - gap * (cols - 1)) / cols, ch = (h - gap * (rows - 1)) / rows, px = Math.max(12, Math.min(18, Math.floor(cw / 5.2)));
  ctx.font = canvasFont(px);
  ctx.textBaseline = "top";
  t.forEach((v, i) => {
    const x = (i % cols) * (cw + gap), y = Math.floor(i / cols) * (ch + gap), temp = per ? temps[Math.floor(i / per)] : null;
    const top = y + px + 10, bh = Math.max(4, ch - px - 14), fill = Math.max(2, (Math.min(100, v) / 100) * bh);
    ctx.fillStyle = color("--field");
    ctx.fillRect(x, top, cw, bh);
    ctx.fillStyle = color(v >= 90 ? "--hot" : v >= 70 ? "--warn" : "--text");
    ctx.globalAlpha = 0.8;
    ctx.fillRect(x, top + bh - fill, cw, fill);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = color("--frame");
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 0.5, top + 0.5, cw - 1, bh - 1);
    ctx.textAlign = "left";
    ctx.fillStyle = color("--muted");
    ctx.fillText(`${fix(v)}%`, x + 2, y + 2);
    if (temp != null) {
      ctx.textAlign = "right";
      ctx.fillStyle = color(temp >= (cfg.temp_hot?.cpu ?? 85) ? "--hot" : temp >= (cfg.temp_warn?.cpu ?? 70) ? "--warn" : "--bright");
      ctx.fillText(`${fix(temp)}°`, x + cw - 2, y + 2);
    }
  });
}

// --== RANKINGS ==--
let ranksData = null, ranksAt = 0, ranksBusy = false, ranksPoll = 0;

// -= Bars of the spread with this part's bar lit =-
const ranksHist = (hist, at) => `<div class="rk-hist">${hist.map((v, i) => `<i${i === at ? ` class="me"` : ""} style="height:${Math.max(3, Math.round(v * 100))}%"></i>`).join("")}</div>`;

// -= One CPU or GPU card =-
function ranksCard(kind, p, sites) {
  const head = `<div class="rk-top"><span class="k">&gt; ${kind.toUpperCase()}</span><span class="n">${esc((p.name || "-").toUpperCase())}</span>${p.found ? `<span class="r">#${p.rank.toLocaleString("en-US")} OF ${p.of.toLocaleString("en-US")}</span>` : ""}</div>`;
  const links = `<div class="rk-links">${sites.map(([k, t]) => `<button data-rank-site="${k}" data-rank-kind="${kind}">${t}</button>`).join("")}</div>`;
  if (!p.found) return `<div class="rk-card rk-half">${head}<div class="rk-none">NOT IN THE LIST</div>${links}</div>`;
  return `<div class="rk-card rk-half">${head}<div class="rk-big">${p.slower}%<em>OF ${kind.toUpperCase()}S ARE SLOWER</em></div>${ranksHist(p.hist, p.at)}`
    + `<div class="rk-ax"><span>SLOWEST</span><span>MEDIAN SCORE ${p.score.toLocaleString("en-US")} // ${p.runs.toLocaleString("en-US")} RUNS</span><span>FASTEST</span></div>`
    + `<div class="rk-near">${p.near.map((n) => `<div${n.me ? ` class="me"` : ""}><span>#${n.rank} ${esc(n.name.toUpperCase())}</span><b>${n.score.toLocaleString("en-US")}</b></div>`).join("")}</div>${links}</div>`;
}

// -= A track with a marker, for the RAM and build cards =-
const ranksBar = (label, at, lo, hi) => `<div class="rk-bar"><span>${label}</span><div><i style="left:${Math.round(at * 100)}%"></i></div><small><span>${lo}</span><span>${hi}</span></small></div>`;

// -= The rankings screen: CPU and GPU against the list, RAM on fixed scales, and the build =-
async function renderRanks() {
  const want = detailKind, box = $("#d-grid");
  if (!ranksData || Date.now() - ranksAt > 5000) {
    ranksAt = Date.now();
    try { ranksData = await (await fetch("/api/ranks", { cache: "no-store" })).json(); } catch {}
    if (detailKind !== want) return;
  }
  const d = ranksData || {};
  let html = `<div class="rk-msg dim">READING...</div>`;
  if (d.off) html = `<div class="rk-msg">RANKINGS ARE OFF<small>TURN THEM ON IN SETTINGS &gt; PROGRAMS &gt; HARDWARE RANKINGS</small></div>`;
  else if (ranksData) {
    const m = d.ram || {}, sites = d.sites || [];
    const ram = !m.found ? `<div class="rk-card"><div class="rk-top"><span class="k">&gt; RAM</span></div><div class="rk-none">NOT READ YET</div></div>`
      : `<div class="rk-card"><div class="rk-top"><span class="k">&gt; RAM</span><span class="n">${m.gb} GB${m.kind ? ` ${m.kind}` : ""}${m.speed ? `-${m.speed}` : ""}</span></div>`
        + `<div class="rk-big">${m.tier}</div>${ranksBar("SIZE", m.size_at, "4 GB", "128 GB")}${m.speed_at == null ? "" : ranksBar(`SPEED FOR ${m.kind}`, m.speed_at, m.lo, m.hi)}</div>`;
    const v = d.drive || {}, t = d.test || {}, last = t.last, num = (x) => Number(x).toLocaleString("en-US");
    const drive = !v.found ? `<div class="rk-card"><div class="rk-top"><span class="k">&gt; DRIVE</span></div><div class="rk-none">NOT READ YET</div></div>`
      : `<div class="rk-card"><div class="rk-top"><span class="k">&gt; DRIVE</span><span class="n">${esc(v.name || v.kind)}</span></div>`
        + `<div class="rk-big">${v.tier}</div>${ranksBar(esc([v.kind, v.size, v.write ? `WRITES ${num(v.write)} MB/S` : ""].filter(Boolean).join(" // ")), v.at, v.write ? `${v.lo} MB/S` : "HDD", v.write ? `${num(v.hi)} MB/S` : "NVME")}</div>`;
    const parts = `<div class="rk-near">${(d.parts || []).map((p) => `<div${p[0] === d.weakest ? ` class="low"` : ""}><span>${p[0]} // WEIGHT ${p[2]}%</span><b>${p[1]}</b></div>`).join("")}</div>`;
    const build = `<div class="rk-card"><div class="rk-top"><span class="k">&gt; BUILD</span><span class="r">${d.build == null ? "" : d.weakest ? `HELD BACK BY THE ${d.weakest}` : "EVENLY MATCHED"}</span></div>`
      + (d.build == null ? `<div class="rk-none">NEEDS BOTH THE CPU AND THE GPU IN THE LIST</div>` : `<div class="rk-big">${d.build}<em>OUT OF 100</em></div>${ranksBar("", d.build / 100, "0", "100")}${parts}`) + `</div>`;
    const test = t.running ? "TESTING..." : !last ? "" : `TESTED ${new Date(last.at * 1000).toLocaleDateString("sv")} // CPU ${num(last.cpu1)} MB/S ON 1 THREAD, ${num(last.cpu_all)} ON ${last.threads} // RAM ${num(last.ram)} GB/S${last.drive ? ` // DRIVE ${num(last.drive)} MB/S` : ""}`;
    html = (d.missing ? `<div class="rk-card rk-half"><div class="rk-none">NO LIST YET // PRESS UPDATE LIST</div></div><div class="rk-card rk-half"></div>` : ranksCard("cpu", d.cpu, sites) + ranksCard("gpu", d.gpu, sites)) + ram + drive + build
      + `<div class="rk-foot"><button data-rank-update${ranksBusy ? " disabled" : ""}>[ UPDATE LIST ]</button><span>${d.date ? `${d.source || ""} // LIST FROM ${d.date}` : ""}</span></div>`
      + `<div class="rk-foot"><button data-rank-test${t.running ? " disabled" : ""}>[ QUICK TEST ]</button><span>${test}</span></div>`;
    if (t.running && !ranksPoll) ranksPoll = setTimeout(() => { ranksPoll = 0; ranksAt = 0; if (detailKind?.[0] === "ranks") renderRanks(); }, 1000);
  }
  box.dataset.layout = "ranks";
  if (box._html !== html) { box.innerHTML = html; box._html = html; }
}

// -= Update the list or open a part on another site =-
async function ranksClick(e) {
  const up = e.target.closest("[data-rank-update]"), site = e.target.closest("[data-rank-site]"), test = e.target.closest("[data-rank-test]");
  if (test) {
    const r = await sysPost("/api/ranks", { act: "test" });
    if (!r.ok) toast("COULD NOT START THE TEST", r.error || "");
    ranksAt = 0;
    return renderRanks();
  }
  if (up && !ranksBusy) {
    ranksBusy = true;
    renderRanks();
    const r = await sysPost("/api/ranks", { act: "update" });
    ranksBusy = false;
    ranksAt = 0;
    toast(r.ok ? (r.changed ? "LIST UPDATED" : "LIST IS UP TO DATE") : "COULD NOT UPDATE THE LIST", r.ok ? `FROM ${r.date}` : r.error || "");
    renderRanks();
  } else if (site) {
    const r = await sysPost("/api/ranks", { act: "open", site: site.dataset.rankSite, kind: site.dataset.rankKind });
    toast(r.ok ? "OPENED" : "COULD NOT OPEN THE PAGE", r.ok ? "IN YOUR BROWSER" : r.error || "");
  }
}

// --== HEALTH ==--

let healthData = null, healthAt = 0;
// -= Twelve weekly points as a line; gaps where a week has no record =-
function healthLine(series, warn) {
  const have = series.filter((v) => v != null);
  if (have.length < 2) return `<div class="hl-wait">${have.length ? "ONE WEEK SO FAR" : "NO RECORD YET"}</div>`;
  const lo = Math.min(...have), hi = Math.max(...have), w = 560, h = 90;
  const runs = [[]];
  series.forEach((v, i) => (v == null ? runs.push([]) : runs[runs.length - 1].push(`${fix(i / (series.length - 1) * w, 1)},${fix(h - 8 - (v - lo) / ((hi - lo) || 1) * (h - 16), 1)}`)));
  return `<svg class="hl-line${warn ? " warn" : ""}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${runs.filter((r) => r.length > 1).map((r) => `<polyline points="${r.join(" ")}"/>`).join("")}</svg>`
    + `<div class="rk-ax"><span>${series.length} WEEKS AGO</span><span>NOW</span></div>`;
}
const healthRow = (a, b, low) => `<div${low ? ` class="low"` : ""}><span>${a}</span><b>${b}</b></div>`;
const healthSign = (v, unit) => `${v > 0 ? "+" : ""}${v}${unit}`;
// -= One trend card: name, state word, newest figure, change, line and rows =-
function healthCard(name, sub, state, big, em, line, rows) {
  return `<div class="rk-card rk-half"><div class="rk-top"><span class="k">&gt; ${name}</span><span class="n">${esc(sub || "")}</span><span class="r">${state}</span></div>`
    + `<div class="rk-big">${big}<em>${em}</em></div>${line}<div class="rk-near">${rows.join("")}</div></div>`;
}
// -= The health screen: idle temperature, drives, boot time and memory at rest over twelve weeks =-
async function renderHealth() {
  const want = detailKind, box = $("#d-grid");
  if (!healthData || Date.now() - healthAt > 60000) {
    healthAt = Date.now();
    try { healthData = await (await fetch("/api/health", { cache: "no-store" })).json(); } catch {}
    if (detailKind !== want) return;
  }
  const d = healthData || {};
  let html = `<div class="rk-msg dim">READING...</div>`;
  if (d.off) html = `<div class="rk-msg">HEALTH RECORDING IS OFF<small>TURN IT ON IN SETTINGS &gt; ALERTS &gt; HEALTH RECORDING</small></div>`;
  else if (healthData) {
    const none = "NO RECORD YET", span = (t) => `IN ${t.weeks} WEEK${t.weeks === 1 ? "" : "S"}`;
    const c = d.cpu || {}, g = d.gpu || {}, b = d.boot || {}, r = d.ram || {}, p = d.procs || {}, dr = d.drives || [], top = dr.find((x) => x.life != null) || dr[0];
    const temp = healthCard("IDLE TEMPERATURE", "CPU", c.now == null ? "" : c.up ? "RISING" : "STEADY", c.now == null ? "--" : `${c.now}°C`, c.now == null ? none : `${healthSign(c.change, "°C")} ${span(c)}`,
      healthLine(c.series || [], c.up), [c.now == null ? "" : healthRow("CPU AT IDLE", `${c.now}°C // WAS ${c.was}°C`, c.up), g.now == null ? "" : healthRow("GPU AT IDLE", `${g.now}°C // WAS ${g.was}°C`, g.up),
        d.hot ? healthRow("HOTTEST DAY AT IDLE", `${d.hot[0]}°C // ${d.hot[1]}`) : ""]);
    const drives = healthCard("DRIVES", top ? String(top.model || "").toUpperCase() : "", !top ? "" : top.life == null ? "" : top.life < 20 ? "WORN" : "HEALTHY", top && top.life != null ? `${top.life}%` : "--", top && top.life != null ? `LIFE LEFT${top.years ? ` // ABOUT ${top.years} YEARS` : ""}` : top ? "NO LIFE FIGURE" : none,
      healthLine(top ? top.series : [], top && top.life != null && top.life < 20), dr.slice(0, 4).map((x) => healthRow(`${x.letter} ${esc(String(x.model || "").toUpperCase())}`,
        [x.life == null ? "" : `${x.life}%`, x.hours ? `${Math.round(x.hours).toLocaleString("en-US")} H` : "", x.wear ? `WEARS ${x.wear}% A MONTH` : ""].filter(Boolean).join(" // ") || "NO FIGURES", x.life != null && x.life < 20)));
    const boot = healthCard("BOOT TIME", "", b.now == null ? "" : b.up ? "SLOWER" : "STEADY", b.now == null ? "--" : `${Math.round(b.now)} S`, b.now == null ? none : `${healthSign(Math.round(b.change), " S")} ${span(b)}`,
      healthLine(b.series || [], b.up), [d.last_boot ? healthRow("LAST START", `${Math.round(d.last_boot[0])} S // ${d.last_boot[1]}`, b.up) : "", b.now == null ? "" : healthRow(`AVERAGE ${b.weeks} WEEK${b.weeks === 1 ? "" : "S"} AGO`, `${Math.round(b.was)} S`),
        d.startups ? healthRow("PROGRAMS AT START", d.startups[0] === d.startups[1] ? `${d.startups[0]}` : `${d.startups[0]} // WAS ${d.startups[1]}`) : ""]);
    const ram = healthCard("MEMORY AT REST", "", r.now == null ? "" : r.up ? "GROWING" : "STEADY", r.now == null ? "--" : `${r.now} GB`, r.now == null ? none : `${healthSign(r.change, " GB")} ${span(r)}`,
      healthLine(r.series || [], r.up), [r.now == null ? "" : healthRow("IN USE WHEN THE PC IS IDLE", `${r.now} GB${d.ram_total ? ` OF ${d.ram_total} GB` : ""}`, r.up),
        p.now == null ? "" : healthRow("PROGRAMS RUNNING AT IDLE", p.now === p.was ? `${p.now}` : `${p.now} // WAS ${p.was}`)]);
    html = temp + drives + boot + ram + `<div class="rk-foot"><span>${d.since ? `RECORDING SINCE ${d.since} // ${d.days} DAY${d.days === 1 ? "" : "S"}` : "RECORDING STARTS TODAY"}</span></div>`;
  }
  box.dataset.layout = "ranks";
  if (box._html !== html) { box.innerHTML = html; box._html = html; }
}

// --== WINDOWS 11 ==--
let w11Data = null, w11At = 0, w11Poll = 0, w11Sure = false, w11Note = "";
const w11Sw = new Set(), w11Apps = new Set();
// -= One tick row: a switch or an app =-
function w11Row(kind, x, on, done, right, small) {
  return `<div class="w11-row${on ? " on" : ""}${done ? " done" : ""}" data-w11="${kind}|${x.key}"><span class="bx"></span><span class="n">${x.label}${small ? `<small>${small}</small>` : ""}</span><span class="c">${right}</span></div>`;
}
// -= The Windows 11 screen: switches on the left, apps to uninstall on the right =-
async function renderWin11() {
  const want = detailKind, box = $("#d-grid");
  if (!w11Data || Date.now() - w11At > 30000) {
    w11At = Date.now();
    try { w11Data = await (await fetch("/api/win11", { cache: "no-store" })).json(); } catch {}
    if (detailKind !== want) return;
  }
  const d = w11Data;
  let html = `<div class="rk-msg dim">READING...</div>`;
  if (d) {
    const sw = d.switches || [], apps = d.apps || [], off = sw.filter((x) => x.off).length, groups = [...new Set(sw.map((x) => x.group))];
    [...w11Sw].forEach((k) => { if (!sw.some((x) => x.key === k && !x.off)) w11Sw.delete(k); });
    [...w11Apps].forEach((k) => { if (!apps.some((x) => x.key === k)) w11Apps.delete(k); });
    const left = groups.map((g) => `<div class="w11-g">${g}</div>` + sw.filter((x) => x.group === g).map((x) => w11Row("sw", x, x.off || w11Sw.has(x.key), x.off, x.off ? "OFF" : "ON", x.what)).join("")).join("");
    const right = apps.map((x) => w11Row("app", x, w11Apps.has(x.key), false, "", x.warn ? `<em>${x.warn}</em>` : "")).join("") || `<div class="dim">NONE OF THE LISTED APPS IS INSTALLED</div>`;
    const n = w11Sw.size, m = w11Apps.size, mine = sw.some((x) => x.mine);
    const go = d.busy ? "[ WORKING... ]" : w11Sure ? `[ SURE? UNINSTALL ${m} APP${m === 1 ? "" : "S"} ]` : `[ APPLY // ${n} SWITCH${n === 1 ? "" : "ES"}, ${m} APP${m === 1 ? "" : "S"} ]`;
    html = `<div class="w11-col"><div class="w11-h">SWITCHES // ${off} OF ${sw.length} OFF</div>${left}</div><div class="w11-col"><div class="w11-h">UNINSTALL // ${apps.length} INSTALLED</div>${right}</div>`
      + `<div class="rk-foot w11-foot"><button class="fb${n + m && !d.busy ? " on" : ""}" data-w11-go${n + m && !d.busy ? "" : " disabled"}>${go}</button>${mine && !d.busy ? `<button class="fb" data-w11-undo>[ UNDO SWITCHES ]</button>` : ""}${d.script ? `<button class="fb" data-w11-script>[ OPEN WIN11DEBLOAT ]</button>` : ""}<span>${esc(w11Note || d.last || "APPS COME BACK FROM THE MICROSOFT STORE")}</span></div>`;
    if (d.busy && !w11Poll) w11Poll = setTimeout(() => { w11Poll = 0; w11At = 0; if (detailKind?.[0] === "win11") renderWin11(); }, 1500);
  }
  box.dataset.layout = "win11";
  if (box._html !== html) { box.innerHTML = html; box._html = html; }
}
// -= Clicks on the Windows 11 screen: tick, apply, undo =-
async function win11Click(e) {
  const row = e.target.closest("[data-w11]"), post = async (body) => {
    let r = { ok: false, error: "NO LINK" };
    try { r = await (await fetch("/api/win11", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json(); } catch {}
    w11Note = r.ok ? "" : r.error || "FAILED";
    w11At = 0; w11Sure = false;
    renderWin11();
  };
  if (row && !row.classList.contains("done")) {
    const [kind, key] = row.dataset.w11.split("|"), set = kind === "app" ? w11Apps : w11Sw;
    set.has(key) ? set.delete(key) : set.add(key);
    w11Sure = false; w11Note = "";
    return setTimeout(renderWin11, 0);
  }
  if (e.target.closest("[data-w11-undo]")) return post({ act: "undo" });
  if (e.target.closest("[data-w11-script]")) return post({ act: "script" });
  if (e.target.closest("[data-w11-go]")) {
    if (w11Apps.size && !w11Sure) { w11Sure = true; return setTimeout(renderWin11, 0); }
    const body = { act: "apply", switches: [...w11Sw], apps: [...w11Apps] };
    w11Sw.clear(); w11Apps.clear();
    return post(body);
  }
}

// -= Game history: totals per game, or one game's sessions =-
let gamesData = null, gamesAt = 0, gamesDays = 30, gamesName = null;
const GAME_RANGES = [[7, "7D"], [30, "30D"], [365, "1Y"]];
const playTime = (s) => (s >= 3600 ? `${fix(s / 3600, 1)} H` : `${Math.max(1, Math.round(s / 60))} MIN`);
const dayAgo = (t) => { const d = Math.floor((Date.now() / 1000 - t) / 86400); return d < 1 ? "TODAY" : d < 2 ? "YESTERDAY" : d < 14 ? `${d} DAYS AGO` : d < 60 ? `${Math.round(d / 7)} WEEKS AGO` : `${Math.round(d / 30)} MONTHS AGO`; };
async function renderGames() {
  const want = detailKind;
  if (Date.now() - gamesAt > 3000) {
    gamesAt = Date.now();
    try { gamesData = await (await fetch(`/api/games?days=${gamesDays}${gamesName ? `&name=${encodeURIComponent(gamesName)}` : ""}`, { cache: "no-store" })).json(); } catch {}
    if (detailKind !== want) return;
  }
  const d = gamesData || { games: [], sessions: [] };
  const tabs = GAME_RANGES.map(([n, t]) => `<b data-games-days="${n}" class="${n === gamesDays ? "on" : ""}">[${t}]</b>`).join(" ");
  const lvl = (v, warn, hot, up) => (v == null ? "dim" : (up ? v >= hot : v <= hot) ? "hot" : (up ? v >= warn : v <= warn) ? "warn" : "");
  const perf = (g) => `<span>${g.avg == null ? "-" : fix(g.avg)}</span><span class="${lvl(g.low1, 45, 30)}">${g.low1 == null ? "-" : fix(g.low1)}</span>`;
  if (d.off) return renderTable("games", `<div class="gm lh"><span>GAME HISTORY IS OFF</span></div>`, [], "TURN IT ON IN SETTINGS > PROGRAMS > GAME HISTORY", "");
  if (gamesName) {
    const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).toUpperCase();
    const rows = (d.sessions || []).map((g) => { const u = g.fps_secs ? (g.under30 * 100) / g.fps_secs : null;
      return `<div class="gm"><span>${when(g.start)}</span><span>${playTime(g.secs)}</span><span>${g.throttleSecs == null ? "-" : g.throttleSecs + " S"}</span>${perf(g)}<span class="${lvl(u, 1, 5, true)}">${u == null ? "-" : `${fix(u, u < 10 ? 1 : 0)}%`}</span><span>${g.gpu == null ? "-" : `${g.gpu}°C`}</span><span></span></div>`; });
    return renderTable("games", `<div class="gm lh"><span>${esc((d.games.find((g) => g.name === gamesName)?.title || title(gamesName)).toUpperCase())} // SESSIONS</span><span>PLAYED</span><span>THROTTLE</span><span>AVG FPS</span><span>1% LOW</span><span>UNDER 30 FPS</span><span>GPU PEAK</span><span>${tabs}</span></div>`, rows, "NO SESSIONS IN THIS RANGE", "CLICK HERE OR PRESS BACKSPACE FOR ALL GAMES // R FOR THE NEXT RANGE");
  }
  const most = Math.max(1, ...d.games.map((g) => g.secs));
  const rows = d.games.map((g) => `<div class="gm pick${g.live ? " live" : ""}" data-game="${esc(g.name)}"><span><i style="width:${Math.max(2, (g.secs / most) * 100)}%"></i>${esc(g.title ? g.title.toUpperCase() : title(g.name))}</span><span>${playTime(g.secs)}</span><span>${g.sessions}</span>${perf(g)}<span class="${lvl(g.under30, 1, 5, true)}">${g.under30 == null ? "-" : `${fix(g.under30, g.under30 < 10 ? 1 : 0)}%`}</span><span class="${lvl(g.gpu, cfg.temp_warn?.gpu ?? 75, cfg.temp_hot?.gpu ?? 85, true)}">${g.gpu == null ? "-" : `${g.gpu}°C`}</span><span class="dim">${g.live ? "PLAYING NOW" : dayAgo(g.last)}</span></div>`);
  const foot = d.games.length ? `${playTime(d.secs)} IN ${d.count} SESSION${d.count === 1 ? "" : "S"} // CLICK A GAME FOR ITS SESSIONS // R FOR THE NEXT RANGE // KEPT ON THIS PC ONLY` : "KEPT ON THIS PC ONLY";
  renderTable("games", `<div class="gm lh"><span>GAME</span><span>PLAYED</span><span>SESSIONS</span><span>AVG FPS</span><span>1% LOW</span><span>UNDER 30 FPS</span><span>GPU PEAK</span><span>${tabs}</span></div>`, rows, "NO GAMES PLAYED IN THIS RANGE YET // SESSIONS UNDER A MINUTE ARE NOT KEPT", foot);
}

// -= Sessions of the followed game, else of the last one played, for the FPS pop-out =-
let sessData = null, sessAt = 0, sessFor = null;
async function loadSessions(app) {
  if (onPhone() || cfg.game_history === false || (sessFor === app && Date.now() - sessAt < 10000)) return;
  sessAt = Date.now();
  sessFor = app;
  const ask = async (name) => (await fetch(`/api/games?days=365${name ? `&name=${encodeURIComponent(name)}` : ""}`, { cache: "no-store" })).json();
  try {
    let d = await ask(app);
    if (!d.sessions.length && d.games.length) d = await ask(d.games.reduce((a, b) => (b.last > a.last ? b : a)).name);
    if (sessFor !== app) return;
    sessData = d;
    if (detailKind?.[0] === "fps") renderDetail();
  } catch {}
}

// -= Newest session against the average of up to five before it, null when there is nothing fair to compare =-
function sessionGain(list) {
  const ok = list.filter((g) => g.avg && g.fps_secs >= 60), now = ok[0], old = ok.slice(1, 6);
  if (!now || now !== list[0] || !old.length) return null;
  const gain = (k) => { const v = old.map((g) => g[k]).filter((x) => x); return v.length && now[k] ? Math.round((now[k] / (v.reduce((a, b) => a + b, 0) / v.length) - 1) * 100) : null; };
  return { n: old.length, avg: gain("avg"), low1: gain("low1") };
}

// -= LAST SESSIONS block under the list of apps drawing frames =-
function sessionsHtml() {
  const d = sessData, list = (d?.sessions || []).slice(0, 6);
  if (onPhone() || cfg.game_history === false || !list.length) return "";
  const name = d.games.find((g) => g.name === d.name)?.title || title(d.name), top = Math.max(1, ...list.map((g) => g.avg || 0)) * 1.1;
  const when = (t) => { const x = new Date(t * 1000), day = new Date(), at = `${pad(x.getHours())}:${pad(x.getMinutes())}`; if (x.toDateString() === day.toDateString()) return `TODAY ${at}`; day.setDate(day.getDate() - 1); return x.toDateString() === day.toDateString() ? `YESTERDAY ${at}` : `${pad(x.getDate())}.${pad(x.getMonth() + 1)} ${at}`; };
  const low = (v) => (v == null ? "dim" : v <= 30 ? "hot" : v <= 45 ? "warn" : ""), num = (v) => (v == null ? "-" : fix(v));
  const g = sessionGain(list), diff = (v) => `<b class="${v == null || !v ? "" : v > 0 ? "ok" : "warn"}">${v == null ? "" : `${v > 0 ? "+" : ""}${v}%`}</b>`;
  return `<div class="ph fs-h"><span class="n">${esc(name.toUpperCase())} // LAST SESSIONS</span><button class="bl-btn" data-fps-all="${esc(d.name)}">ALL</button></div>`
    + (g ? `<div class="fs-row dim"><span>LATEST VS THE ${g.n} BEFORE</span><b></b>${diff(g.avg)}${diff(g.low1)}</div>` : "")
    + `<div class="fs-row dim"><span>STARTED</span><b>PLAYED</b><b>AVG</b><b>1% LOW</b></div>`
    + list.map((x) => `<div class="fs-row"><span>${when(x.start)}</span><b>${playTime(x.secs)}</b><b>${num(x.avg)}</b><b class="${low(x.low1)}">${num(x.low1)}</b></div><div class="fs-bar"><i style="width:${((x.avg || 0) / top) * 100}%"></i><u style="width:${((x.low1 || 0) / top) * 100}%"></u></div>`).join("");
}

// -= Change the range or step in and out of one game =-
function gamesGo(days, name) {
  gamesDays = days ?? gamesDays;
  gamesName = name === undefined ? gamesName : name;
  gamesAt = 0;
  renderGames();
}

// -= Lowest, average and highest of every reading since the last reset =-
let tallyData = null, tallyAt = 0;
const TALLY_UNITS = [[/\.(temp|hot)$/, (v) => `${fix(v)}°C`], [/\.(load|fan|enc|dec|act)$/, (v) => `${fix(v)}%`], [/\.(clock|mem)$/, (v) => `${fix(v)} MHZ`], [/\.power$/, (v) => `${fix(v, 1)} W`],
  [/\.cool$/, (v) => `${fix(v, 2)}°C/W`], [/^net\.|\.(read|write)$/, (v) => rate(v).join(" ").toUpperCase()], [/^ram\.(used|swap|commit)$|\.used$/, (v) => gb(v)], [/^fps/, (v) => `${fix(v)} FPS`], [/^ping\./, (v) => `${fix(v)} MS`],
  [/^obs\.kbps$/, (v) => `${fix(v)} KBPS`], [/^obs\.frame$/, (v) => `${fix(v, 1)} MS`], [/^obs\.cpu$/, (v) => `${fix(v, 1)}%`]];
const TALLY_NAMES = { "gpu.hot": "GPU HOT SPOT", "gpu.mem": "GPU MEMORY CLOCK", "gpu.enc": "GPU ENCODER", "gpu.dec": "GPU DECODER", "cpu.cool": "CPU COOLING", "gpu.cool": "GPU COOLING", "ram.swap": "PAGE FILE", "ram.commit": "COMMITTED", fps: "FPS" };
const tallyName = (k) => TALLY_NAMES[k] || (k.startsWith("fpsapp.") ? `FPS ${prog(k.slice(7))}` : k.replace(/\./g, " ").toUpperCase());
async function renderTally() {
  const want = detailKind;
  if (Date.now() - tallyAt > 900) {
    tallyAt = Date.now();
    try { tallyData = await (await fetch("/api/readings", { cache: "no-store" })).json(); } catch {}
    if (detailKind !== want) return;
  }
  const d = tallyData || { rows: [], since: Date.now() / 1000 };
  const rows = d.rows.map((r) => {
    const f = (TALLY_UNITS.find(([re]) => re.test(r.key)) || [0, (v) => fix(v, 1)])[1];
    return `<div class="tl"><span>${esc(tallyName(r.key))}</span><span>${r.now == null ? "-" : f(r.now)}</span><span>${f(r.min)}</span><span>${f(r.avg)}</span><span>${f(r.max)}</span></div>`;
  });
  const mins = Math.max(0, Math.round((Date.now() / 1000 - d.since) / 60));
  const since = new Date(d.since * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }).toUpperCase();
  const head = `<div class="tl lh"><span>READING</span><span>NOW</span><span>LOWEST</span><span>AVERAGE</span><span>HIGHEST</span></div>`;
  renderTable("readings", head, rows, "NO READINGS YET", `COUNTED SINCE ${since} (${mins < 60 ? `${mins} MIN` : `${Math.floor(mins / 60)} H ${mins % 60} MIN`}) // PRESS X OR CLICK HERE TO START AGAIN`);
}

// -= Start the count again =-
async function resetTally() {
  await sysPost("/api/readings", {});
  tallyAt = 0;
  renderTally();
  toast("READINGS RESET", "COUNTING FROM NOW");
}

// -= Frame times of the followed app, asked for only while the FPS pop-out is open =-
let frameTrace = null, frameAt = 0;
async function loadFrames() {
  if (Date.now() - frameAt < 400) return;
  frameAt = Date.now();
  try { frameTrace = await (await fetch("/api/frames", { cache: "no-store" })).json(); } catch { frameTrace = null; }
}

const FRAME_TAGS = 4;
// -= Frame time line: a tick on the top edge for each hitch, and a label on the few worst =-
function drawFrames(ctx, cv) {
  const tr = frameTrace, w = cv.width, h = cv.height;
  grid(ctx, w, h, 24);
  if (!tr?.cols?.length) return;
  const top = Math.max(20, tr.worst * 1.2), n = tr.cols.length, fmt = (v) => `${fix(v, v < 10 ? 1 : 0)} MS`;
  series(ctx, w, h, tr.cols, top, color("--text"), tint("--glow-rgb", 0.06), n, 2);
  axis(ctx, w, h, top, fmt);
  const hot = color("--hot"), named = [];
  ctx.save();
  ctx.globalAlpha = 0.55;
  ctx.fillStyle = hot;
  for (const s of tr.stutters) ctx.fillRect(Math.round(w - (s.ago / 60) * w) - 1, 0, 2, 10);
  ctx.restore();
  for (const s of [...tr.stutters].sort((a, b) => b.ms - a.ms)) {
    const x = w - (s.ago / 60) * w;
    if (named.length >= FRAME_TAGS || named.some((o) => Math.abs(o - x) < 130)) continue;
    named.push(x);
    tagBox(ctx, w, x, Math.max(26, h - 3 - (s.ms / top) * (h - 8)), fmt(s.ms), hot, 16, false);
  }
}

function fpsSpec(s) {
  loadSessions(s.fps?.app);
  const f = s.fps || {}, live = f.apps || [];
  const traced = cfg.frame_time !== false && !onPhone();
  if (traced) loadFrames();
  const tr = traced && f.app && frameTrace?.app === f.app && frameTrace.secs >= 3 ? frameTrace : null;
  const keys = new Set(live.filter((a) => a.fps >= 1).map((a) => `fpsapp.${a.name}`));
  for (const k of Object.keys(long)) if (k.startsWith("fpsapp.")) keys.add(k);
  if (histData?.range === detailRange) for (const k of Object.keys(histData.series)) if (k.startsWith("fpsapp.") && histData.series[k].some((v) => v != null)) keys.add(k);
  const now = Object.fromEntries(live.map((a) => [a.name, a.fps]));
  const apps = fpsOrder(new Set([...keys].map((k) => k.slice(7))));
  const fmt = (v) => `${fix(v)} FPS`;
  const stats = (k) => {
    const v = (srcOf(k)[0] || []).filter((x) => x != null && x > 0).sort((a, b) => a - b);
    if (!v.length) return "-";
    const avg = v.reduce((a, b) => a + b, 0) / v.length, low = v[Math.floor(v.length * 0.01)];
    return `AVG ${fix(avg)} 1% ${fix(low)}`;
  };
  return {
    title: `> FPS :: ${f.app ? `${f.app.toUpperCase()}${f.pin ? " // PINNED" : " // AUTO"}` : "NO FRAMES"}`,
    sensors: null,
    layout: "six",
    procs: {
      title: "APPS DRAWING FRAMES",
      empty: { missing: "PRESENTMON NOT FOUND", admin: "RUN SYSMON AS ADMIN FOR FPS", error: "PRESENTMON FAILED" }[f.status] || "NO APPS DRAWING FRAMES",
      info: live.map((a) => [prog(a.name), `${fix(a.fps)} FPS`, a.name === f.app ? "ok" : ""]),
      extra: sessionsHtml(),
    },
    cards: traceCards(apps.map((name) => ({ name, k: prog(name), key: `fpsapp.${name}`, fmt, c: fpsTint[name], mm: stats(`fpsapp.${name}`), now: now[name] != null ? fmt(now[name]) : "IDLE", idle: true })), tr),
  };
}

// -= Put the followed app first and wide, with its frame time card under it =-
function traceCards(cards, tr) {
  const mine = tr && cards.find((c) => c.name === tr.app);
  if (!mine) return cards;
  const n = tr.stutters.length, rest = cards.filter((c) => c !== mine);
  mine.span = 2;
  mine.mm = `AVG ${fix(tr.avg)} // 1% LOW ${fix(tr.low1)} // 0.1% LOW ${fix(tr.low01)} // ${n ? `${n} STUTTER${n === 1 ? "" : "S"}` : "NO STUTTERS"} IN THE LAST MINUTE`;
  const ft = { k: "FRAME TIME", span: 2, draw: drawFrames, now: `${fix(tr.now, 1)} MS`, mm: `EACH FRAME, LAST MINUTE // SPIKES ARE THE HITCHES YOU FEEL // WORST ${fix(tr.worst)} MS` };
  return [mine, ...rest.slice(0, 1), ft, ...rest.slice(1, 4)];
}

// -= OBS view: lag graphs and session totals =-
function obsSpec(o) {
  const on = o.status === "on";
  const ps = (v) => `${fix(v, v && v < 10 ? 1 : 0)} /s`;
  const pc = (n, p) => (on ? `${fix(n)} (${fix(p, 2)}%)` : "-");
  const since = o.live ? "SINCE GOING LIVE" : o.rec ? "SINCE RECORDING STARTED" : "SINCE OBS STARTED";
  return {
    title: `> OBS :: ${on || o.status === "auth" ? obsState(o)[0] : "NOT CONNECTED"}`,
    sensors: null,
    layout: "six",
    procs: {
      title: since,
      empty: { auth: "OBS REJECTED THE PASSWORD // SET IT IN SETTINGS > SOURCES" }[o.status] || "OBS IS NOT OPEN OR ITS WEBSOCKET SERVER IS OFF (TOOLS > WEBSOCKET SERVER SETTINGS)",
      info: on ? [
        ["LIVE", o.live ? clockDur(o.live_ms) : "OFF", o.live ? "hot" : ""],
        ["RECORDING", o.rec ? clockDur(o.rec_ms) : "OFF", o.rec ? "hot" : ""],
        ["RENDER LAG", pc(o.render, o.render_pct), lagLvl(o.render_pct)],
        ["ENCODE LAG", pc(o.encode, o.encode_pct), lagLvl(o.encode_pct)],
        ["NETWORK DROPS", o.live ? pc(o.drop, o.drop_pct) : "NOT LIVE", lagLvl(o.drop_pct)],
        ["CONGESTION", o.live ? `${fix(o.congestion)}%` : "-", o.congestion >= 50 ? "hot" : o.congestion >= 10 ? "warn" : ""],
        ["OBS FPS", fix(o.fps, 1), ""],
        ["OBS MEMORY", bytes(o.mem), ""],
        ["DISK FREE", bytes(o.disk_free), ""],
        ["RECORDING GROWS", o.rec && o.rec_bps ? `${bytes(o.rec_bps * 3600)} / H` : "-", ""],
        ["SPACE LASTS", o.rec ? (o.rec_left_s != null ? leftDur(o.rec_left_s) : o.paused ? "PAUSED" : "MEASURING") : "-", leftLvl(o)],
      ] : [],
    },
    cards: [
      { k: "RENDER LAG", key: "obs.render", fmt: ps, mm: "", c: "--warn" },
      { k: "ENCODE LAG", key: "obs.encode", fmt: ps, mm: "", c: "--hot" },
      { k: "NETWORK DROPS", key: "obs.drop", fmt: ps, mm: "", c: "--up" },
      { k: "BITRATE", key: "obs.kbps", fmt: (v) => `${fix(v)} kb/s`, c: "--ok" },
      { k: "OBS CPU", key: "obs.cpu", fmt: (v) => `${fix(v, 1)}%`, c: "--text" },
      { k: "RENDER TIME", key: "obs.frame", fmt: (v) => `${fix(v, 1)} ms`, c: "--text", mm: on ? `${fix(o.fps)} FPS` : "" },
    ],
  };
}

// -= SMART summary for one drive =-
function healthOf(s, arg) {
  return (s.disks || []).find((x) => x.mount.slice(0, 2) === arg)?.health || null;
}

// -= Health rows for the side panel =-
function diskHealth(h, arg) {
  const tb = (v) => (v == null ? "-" : v >= 1e12 ? `${fix(v / 1e12, 1)} TB` : `${fix(v / 1e9)} GB`);
  const lvl = (v, warn, hot, up) => (v == null ? "" : up ? (v >= hot ? "hot" : v >= warn ? "warn" : "") : v <= hot ? "hot" : v <= warn ? "warn" : "");
  const dc = driveCheck?.drive === arg ? driveCheck : null;
  const top = dc ? [["STATUS", `${dc.status}${dc.life != null ? ` // ${fix(dc.life)}%` : ""}`, dc.cls],
    ["ERRORS", dc.read_errors == null ? "-" : `${dc.read_errors} READ // ${dc.write_errors ?? 0} WRITE`, dc.read_errors || dc.write_errors ? "warn" : ""]] : [];
  if (!h) return { title: "HEALTH", info: top, empty: "NO SMART DATA FROM LHM FOR THIS DRIVE" };
  const days = h.hours == null ? "-" : `${fix(h.hours)} H // ${fix(h.hours / 24 / 365, 1)} YR`;
  return {
    title: "HEALTH",
    info: [
      ...top,
      ...(dc?.life != null ? [] : [["LIFE LEFT", h.life == null ? "N/A (HDD)" : `${fix(h.life)}%`, lvl(h.life, 30, 10)]]),
      ["TEMPERATURE", h.temp == null ? "-" : `${fix(h.temp)}°C`, lvl(h.temp, 55, 65, true)],
      ["POWERED ON", days, ""],
      ["POWER CYCLES", h.starts == null ? "-" : fix(h.starts), ""],
      ["DATA WRITTEN", tb(h.written), ""],
      ["DATA READ", tb(h.read), ""],
    ],
  };
}

// --== DRIVE CHECKS ==--

let driveCheck = null, driveFiles = false, driveAsk = 0;

// -= Ask the backend for status, speed test and files of the open drive =-
async function loadDrive(arg, now) {
  if (!now && Date.now() - driveAsk < 2000) return;
  driveAsk = Date.now();
  try {
    const r = await (await fetch(`/api/drive?d=${encodeURIComponent(arg)}&files=${driveFiles ? 1 : 0}`, { cache: "no-store" })).json();
    if (detailKind?.[0] === "disk" && detailKind[1] === arg) { driveCheck = r; if (now) renderDetail(); }
  } catch {}
}

// -= Speed test and the PROGRAMS / FILES switch, under the health rows =-
function driveExtra(arg) {
  const dc = driveCheck?.drive === arg ? driveCheck : null, t = dc?.test || {}, last = t.last;
  const kv = (k, v, c = "") => `<div class="kvr"><span>${k}</span><b class="${c}">${v}</b></div>`;
  const at = last ? new Date(last.at * 1000) : null;
  const when = at ? `${at.toDateString() === new Date().toDateString() ? "TODAY" : `${pad(at.getDate())}.${pad(at.getMonth() + 1)}`} ${pad(at.getHours())}:${pad(at.getMinutes())} // ${last.mb >= 1024 ? `${fix(last.mb / 1024)} GB` : `${last.mb} MB`} FILE` : "-";
  const speed = `<div class="ph dc-h"><span class="n">SPEED TEST</span><button class="bl-btn${t.busy ? " on" : ""}" data-drive-test="${arg}">${t.busy ? "TESTING..." : `RUN ON ${arg}`}</button></div>`
    + (t.error ? kv("LAST TRY", t.error, "warn") : "")
    + kv("READ", last ? `${fix(last.read)} MB/S` : "-", last ? "ok" : "") + kv("WRITE", last ? `${fix(last.write)} MB/S` : "-", last ? "ok" : "") + kv("LAST RUN", when);
  const who = `<div class="ph dc-h"><span class="n">WHO IS USING ${arg}</span><button class="bl-btn${driveFiles ? "" : " on"}" data-drive-files="0">PROGRAMS</button><button class="bl-btn${driveFiles ? " on" : ""}" data-drive-files="1">FILES</button></div>`;
  if (!driveFiles) return { extra: speed + who };
  const f = dc?.files, rows = f?.rows || [];
  const short = (v) => (v >= 1 ? rate(v).join(" ").replace("/s", "") : "--");
  const note = { admin: "NEEDS ADMIN // RESTART SYSMON AS ADMIN", error: "WINDOWS REFUSED THE FILE TRACE", starting: "STARTING...", stopped: "STARTING..." }[f?.status];
  const list = note ? `<div class="dim">${note}</div>` : !rows.length ? `<div class="dim">NOTHING IS READING OR WRITING ${arg}</div>`
    : `<div class="dc-row dim"><span>PROGRAM</span><span>FILE</span><b>READ</b><b>WRITE</b></div>` + rows.map((x) => `<div class="dc-row"><span>${esc(prog(x.name))}</span><span title="${esc(x.file)}">${esc(x.file.toUpperCase())}</span><b class="${x.read >= 1 ? "on" : ""}">${short(x.read)}</b><b class="${x.write >= 1 ? "on" : ""}">${short(x.write)}</b></div>`).join("");
  return { takeover: `<div class="dc">${who}${list}</div>` };
}

// -= Buttons in the drive side panel =-
async function driveClick(el) {
  const arg = detailKind?.[1];
  if (!arg) return;
  if ("driveFiles" in el.dataset) {
    driveFiles = el.dataset.driveFiles === "1";
    renderDetail();
    return loadDrive(arg, true);
  }
  if ("driveTest" in el.dataset && !driveCheck?.test?.busy) {
    const r = await sysPost("/api/drive", { drive: arg });
    if (r && !r.ok) toast(r.error || "TEST FAILED");
    loadDrive(arg, true);
  }
}

// -= Used space card =-
function diskSpace(s, arg) {
  const d = (s.disks || []).find((x) => x.mount.slice(0, 2) === arg);
  return {
    k: "USED SPACE", wrap: true, key: `disk.${arg}.used`, zoom: GB, full: d?.total, fmt: (v) => gb(v), c: "--warn",
    now: d ? `${fix(d.pct)}%  ${bytes(d.used)} / ${bytes(d.total)}` : "-",
    mm: d ? `FREE ${bytes(d.total - d.used)} // CHANGE ${delta(long[`disk.${arg}.used`])}${d.full_in != null ? ` // FULL IN ${fullIn(d.full_in)} AT THIS RATE` : ""}` : "",
    meter: d?.pct,
  };
}

// -= Signed change across a series =-
function delta(list) {
  const vals = (list || []).filter((v) => v != null);
  if (vals.length < 2) return "0 B";
  const d = vals[vals.length - 1] - vals[0];
  return `${d < 0 ? "-" : "+"}${bytes(Math.abs(d))}`;
}

// -= RAM view: programs ranked with a memory map =-
function ramSpec(s) {
  const r = s.ram || {};
  const all = [...(s.procs?.all || [])].sort((a, b) => b.bytes - a.bytes);
  const total = r.total || 1;
  const list = all.map((x, n) => ({
    name: x.name, pct: (x.bytes / total) * 100,
    cols: [[bytes(x.bytes), "on"], [`${fix((x.bytes / total) * 100, 1)}%`, "on"],
      [x.delta >= MB ? `+${bytes(x.delta)}` : x.delta <= -MB ? `-${bytes(-x.delta)}` : "--", x.delta >= MB ? "up" : x.delta <= -MB ? "ok" : ""]],
    sw: n < MAP_COLORS.length ? MAP_COLORS[n] : null,
    susp: (s.procs?.suspended || []).includes(x.name),
  }));
  return {
    title: `> RAM :: ${(r.label || "MEMORY").toUpperCase()}  ${bytes(r.total)}`,
    sensors: "ram",
    layout: "ram",
    procs: { list, head: ["MEMORY", "OF RAM", "3S"], counts: countOf(s), small: true, title: `SLOW GROWERS // LAST ${Math.max(1, Math.min(60, s.procs?.growers_mins || 0))} MIN`,
      none: (s.procs?.growers_mins || 0) < 20 ? `WATCHING // NEEDS 20 MIN, HAS ${s.procs?.growers_mins || 0}` : "NOTHING HAS CLIMBED STEADILY",
      info: (s.procs?.growers || []).slice(0, 4).map((g) => [title(g.name), `+${bytes(g.grew)} // ${bytes(g.per_h)}/H`, g.grew >= 512 * MB ? "hot" : "warn"]),
      bloat: s.procs?.bloat || { running: [], kept: [] } },
    cards: [
      { k: "LOAD", key: "ram.load", max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "IN USE", key: "ram.used", zoom: GB, full: total, fmt: (v) => gb(v), c: "--ok",
        mm: `FREE ${gb(r.free)}` },
      { k: "PAGE FILE", key: "ram.swap", zoom: GB / 4, full: r.swap_total, fmt: (v) => gb(v), c: "--up",
        now: r.swap_total ? `${fix(r.swap_used / GB, 1)}/${gb(r.swap_total)}` : "-",
        meter: r.swap_total ? (r.swap_used / r.swap_total) * 100 : null },
      { k: "COMMIT", key: "ram.commit", zoom: GB, full: r.commit_total, fmt: (v) => gb(v), c: r.commit_pct >= (cfg.alerts?.commit || 90) ? "--hot" : "--warn",
        now: r.commit_total ? `${gb(r.commit_total - r.commit_used)} LEFT` : "-",
        meter: r.commit_total ? r.commit_pct : null },
      { k: `MEMORY MAP // ${r.procs || "-"} PROCS`, map: { list: all, used: r.used, total, cpu: Object.fromEntries((s.cpu?.users || []).map((u) => [u.name, u.pct])), still: s.procs?.suspended || [] }, wide: true },
    ],
  };
}


// --== OPEN / CLOSE ==--

// -= Is the detail view open =-
const detailOpen = () => !!detailKind;

// -= Open detail for a panel =-
function openDetail(kind, arg = null) {
  if (onPhone()) return;
  closeSpecs(true);
  detailKind = [kind, arg];
  if (typeof sysPost === "function") sysPost("/api/look", { kind });
  verAsk = null;
  procsOrder = [];
  procFind = "";
  if (typeof uiLog === "function") uiLog("event", `OPEN ${kind}${arg ? ` ${arg}` : ""} range ${detailRange}`);
  unshut($("#detail"));
  const box = $("#d-grid");
  dropCanvases(box);
  box.innerHTML = "";
  box._html = "";
  sensorTime = 0;
  sizeEpoch++;
  renderDetail();
}

// -= Next graph range =-
function cycleRange(to) {
  const keys = Object.keys(RANGES);
  detailRange = to || keys[(keys.indexOf(detailRange) + 1) % keys.length];
  uiLog("event", `RANGE ${detailRange}`);
  keepRange(detailRange);
  histAt = 0;
  drawInAt = performance.now();
  renderDetail();
}

// -= Save the picked range so pop-outs reopen on it after a restart =-
function keepRange(r) {
  cfg.detail_range = applyCfg.range = r;
  fetch("/api/range", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ range: r }) }).catch(() => {});
}

// -= Close detail =-
function closeDetail() {
  closeSpecs(true);
  if (detailKind && typeof sysPost === "function") sysPost("/api/look", { kind: null });
  detailKind = null;
  graphHover = null;
  bloatOpen = false;
  startupOpen = false;
  driveFiles = false;
  driveCheck = null;
  fanDraft = null;
  fanDrag = -1;
  closeWhat();
  onlyProg = null;
  closeProcMenu();
  shut($("#detail"));
  sizeEpoch++;
  if (lastStats) drawGraphs(lastStats.fps?.hz);
}


// --== RENDER ==--

// -= Fetch LHM sensors every few seconds =-
async function loadSensors() {
  if (Date.now() - sensorTime < 3000) return;
  sensorTime = Date.now();
  try {
    sensorCache = await (await fetch("/api/sensors", { cache: "no-store" })).json();
  } catch {
    sensorCache = {};
  }
}

// -= Day / week history from the backend =-
async function loadHistory() {
  if (detailRange === "10m" || detailRange === "1m") return;
  if (histData?.range === detailRange && Date.now() - histAt < 30000) return;
  histAt = Date.now();
  try {
    histData = { ...(await (await fetch(`/api/history?range=${detailRange}`, { cache: "no-store" })).json()), range: detailRange };
  } catch {}
}

// -= Series and width for the chosen range =-
function srcOf(key) {
  if (detailRange === "10m") return [long[key] || [], LONG];
  if (detailRange === "1m") {
    const n = Math.round(60000 / cfg.refresh_ms);
    return [(long[key] || []).slice(-n), n];
  }
  if (histData?.range !== detailRange) return [[], 2];
  return [histData.series[key] || [], histData.n];
}

// --== SHOW ONLY THIS PROGRAM ==--

const ONLY_KINDS = ["cpu", "gpu", "ram", "net", "disk"];
const ONLY_COLS = { "cpu.load": 0, "gpu.load": 1, "ram.used": 2, "net.down": 3, "net.up": 4 };

// -= Which per-program value a graph has, or -1 for whole PC only =-
function onlyCol(key) {
  if (key in ONLY_COLS) return ONLY_COLS[key];
  const m = /^disk\..+\.(read|write)$/.exec(key || "");
  return m ? (m[1] === "read" ? 5 : 6) : -1;
}

// -= The picked program's series for a graph, in the chosen range =-
function onlySrc(key) {
  const i = onlyCol(key);
  if (!onlyProg || i < 0) return null;
  const data = progLog.map((row) => { const r = row.get(onlyProg); return r ? r[i] : i === 2 ? null : 0; });
  if (detailRange === "10m") return [data, LONG];
  if (detailRange === "1m") { const n = Math.round(60000 / cfg.refresh_ms); return [data.slice(-n), n]; }
  if (histData?.range !== detailRange) return [[], 2];
  const per = Math.max(1, Math.round((histData.step * 1000) / cfg.refresh_ms)), out = [];
  for (let end = data.length; end > 0; end -= per) {
    const part = data.slice(Math.max(0, end - per), end).filter((v) => v != null);
    out.unshift(part.length ? part.reduce((a, b) => a + b, 0) / part.length : null);
  }
  return [out, histData.n];
}

// -= Follow one program in the graphs, or all of them again with null =-
function setOnly(name) {
  onlyProg = name || null;
  uiLog("event", `ONLY ${onlyProg || "ALL"}`);
  closeProcMenu();
  drawInAt = performance.now();
  renderDetail();
}

// -= Picker beside the title: ALL PROGRAMS, or the followed one with an X =-
function renderOnlyPick(kind) {
  const el = $("#d-only");
  el.hidden = !ONLY_KINDS.includes(kind);
  setHTML(el, onlyProg ? `<span class="oc">ONLY ${esc(title(onlyProg))}</span><b data-only-clear>X</b>` : "ALL PROGRAMS <b>v</b>");
  el.classList.toggle("on", !!onlyProg);
}

// -= Program list under the picker =-
function openOnlyMenu() {
  const host = $("#detail"), btn = $("#d-only"), names = (lastProcSpec?.list || []).map((x) => x.name).filter((n) => !n.startsWith("svc:")).slice(0, 12);
  let menu = $("#pmenu");
  if (!menu) { menu = document.createElement("div"); menu.id = "pmenu"; host.appendChild(menu); }
  procMenu = onlyProg || "*";
  menuKill = false;
  menu.innerHTML = `<div class="pm-h">SHOW IN THE GRAPHS</div><button data-only=""${onlyProg ? "" : ' class="on"'}><span class="pm-l">ALL PROGRAMS</span></button>`
    + (names.length ? names.map((n) => `<button data-only="${esc(n)}"${n === onlyProg ? ' class="on"' : ""}><span class="pm-l">${esc(title(n))}</span></button>`).join("") : '<div class="pm-h dim">NO PROGRAMS IN THIS LIST</div>');
  menu.classList.add("on");
  menu.style.left = `${Math.min(btn.offsetLeft, host.offsetWidth - menu.offsetWidth - 10)}px`;
  menu.style.top = `${btn.offsetTop + btn.offsetHeight + 6}px`;
}

// -= Idle FPS reads as 0 after an app's first frame, wherever Sysmon was running =-
function idleZero(data) {
  const alive = srcOf("cpu.load")[0], off = alive.length - data.length;
  let seen = false;
  return data.map((v, i) => {
    if (v != null) { seen = true; return v; }
    return seen && alive[i + off] != null ? 0 : null;
  });
}

// -= Header with the range picker =-
function renderRangeBar(log) {
  const pick = Object.entries(RANGES).map(([k]) => `<b class="rg${k === detailRange ? " on" : ""}" data-range="${k}">[${k.toUpperCase()}]</b>`).join(" ");
  const html = log ? "ESC TO CLOSE" : `${pick} // R // ESC`;
  const el = $("#d-range");
  if (el._html !== html) { el.innerHTML = html; el._html = html; }
}

// -= Scrolling table for the log views: the list keeps its place while rows update =-
function renderTable(kind, head, rows, empty, foot) {
  const box = $("#d-grid");
  box.dataset.layout = "log";
  if (box._html !== kind) {
    box.innerHTML = `<div class="t-head"></div><div class="v-list"></div><div class="p-foot"><span></span></div>`;
    box._html = kind;
  }
  const [headEl, listEl, footEl] = box.children;
  if (headEl._html !== head) { headEl.innerHTML = head; headEl._html = head; }
  patchRows(listEl, rows.length ? rows : [`<div class="dim">${empty}</div>`]);
  setText(footEl.firstElementChild, foot);
}

// -= Alert log table, every alert the backend keeps =-
async function renderLog() {
  const want = detailKind;
  if (Date.now() - alertAt > 2000) {
    alertAt = Date.now();
    try { alertCache = await (await fetch("/api/alerts", { cache: "no-store" })).json(); } catch {}
    if (detailKind !== want) return;
  }
  const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).toUpperCase();
  const dur = (a, b) => { const m = Math.round((b - a) / 60); return m < 1 ? `${Math.max(1, Math.round(b - a))} S` : m < 60 ? `${m} MIN` : `${fix(m / 60, 1)} H`; };
  const rows = alertCache.map((e) => `<div class="lr${e.end ? "" : " live"}"><span>${when(e.start)}</span><span>${esc(e.name)}</span><span>${e.peak == null ? "-" : fix(e.peak) + esc(e.unit)}</span><span>${!e.end ? "NOW" : e.peak == null ? "-" : dur(e.start, e.end)}</span><span>${e.app ? prog(e.app) : "-"}</span></div>`);
  const live = alertCache.filter((e) => !e.end).length;
  const foot = alertCache.length ? `${alertCache.length} ALERT${alertCache.length === 1 ? "" : "S"} // NEWEST FIRST${live ? ` // ${live} STILL ON` : ""} // SCROLL FOR OLDER` : "ALERTS STAY HERE AFTER THEY END";
  renderTable("alerts", `<div class="lr lh"><span>WHEN</span><span>WHAT</span><span>PEAK</span><span>LASTED</span><span>RUNNING</span></div>`, rows, "NO ALERTS YET", foot);
}

// -= Parsec login form or host list =-
function renderParsec(p) {
  const box = $("#d-grid");
  box.dataset.layout = "log";
  let html;
  if (!p.status || p.status === "login" || p.status === "expired") {
    html = `<div class="p-login"><div class="p-sub">${p.status === "expired" ? "SESSION EXPIRED // LOG IN AGAIN" : "LOG IN TO PARSEC TO SEE WHEN FRIENDS ARE ONLINE"}</div>
      <label>EMAIL <input id="pk-email" type="text" spellcheck="false" autocomplete="off"></label>
      <label>PASSWORD <input id="pk-pass" type="password"></label>
      <label>2FA CODE <input id="pk-tfa" type="text" placeholder="IF YOU USE 2FA" autocomplete="off"></label>
      <div class="p-msg" id="pk-msg"></div>
      <button data-act="login">[ LOG IN ]</button>
      <div class="p-sub">THE PASSWORD GOES TO PARSEC ONCE AND IS NOT SAVED. ONLY THE SESSION IS KEPT, IN PARSEC_SESSION.JSON.</div></div>`;
  } else {
    const ago = p.checked ? `${Math.max(0, Math.round(Date.now() / 1000 - p.checked))} S AGO` : "-";
    const rows = (p.hosts || []).map((h) => `<div class="pk${h.watch ? " watch" : ""}"><span>${esc(h.user.toUpperCase())}${h.watch ? " *" : ""}</span><span>${esc(h.host.toUpperCase())}</span><span>${esc(h.players)}/${esc(h.max || "-")}</span><span class="${h.online ? "ok" : ""}">${h.online ? "AVAILABLE" : "OFFLINE"}</span></div>`).join("");
    const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" }).toUpperCase();
    const ev = [...(p.events || [])].reverse().slice(0, 6).map((e) => `<div class="pk"><span>${when(e.t)}</span><span>${esc(e.user.toUpperCase())}</span><span></span><span class="${e.up ? "ok" : ""}">${e.up ? "CAME ON" : "WENT OFF"}</span></div>`).join("");
    html = `<div class="pk lh"><span>WHO</span><span>COMPUTER</span><span>IN USE</span><span>STATUS</span></div>${rows || '<div class="dim">NO COMPUTERS SHARED WITH YOU ARE ONLINE</div>'}
      ${ev ? `<div class="p-sub">RECENT</div>${ev}` : ""}
      <div class="p-foot"><span>WATCHING: ${esc((p.watch || []).join(", ").toUpperCase()) || "NOBODY // SET PARSEC WATCH IN SETTINGS > SOURCES"}</span><span class="spacer"></span><span>${p.status === "error" ? "CAN'T REACH PARSEC // " : ""}CHECKED ${ago}</span><button data-act="logout">[ LOG OUT ]</button></div>`;
  }
  if (box._html !== html) { box.innerHTML = html; box._html = html; }
}

// -= Releases with their changes; switch only where the build supports it =-
let verCache = null, verAt = 0, verAsk = null, verLoad = null, verOpen = null;
const verMore = {};

// -= Open or close one release's longer write-up, fetching each change's text once =-
function versionOpen(tag) {
  verOpen = verOpen === tag ? null : tag;
  const row = (verCache?.list || []).find((r) => r.tag === verOpen);
  for (const pr of row?.prs || []) {
    if (verMore[pr]) continue;
    verMore[pr] = { wait: true };
    fetch(`/api/versions?pr=${pr}`, { cache: "no-store" }).then((r) => r.json()).catch(() => ({ ok: false, error: "NO LINK" })).then((d) => {
      if (d.ok) verMore[pr] = d; else { delete verMore[pr]; verMore[`e${pr}`] = d.error || "NO LINK"; }
      if (detailKind?.[0] === "versions") renderVersions();
    });
  }
  renderVersions();
}

// -= The opened release's write-ups as lines =-
function versionMore(r) {
  if (!(r.prs || []).length) return '<div class="vd dim">NO LONGER NOTES FOR THIS ONE</div>';
  return r.prs.map((pr) => {
    const d = verMore[pr];
    if (!d || d.wait) return `<div class="vd dim">${d ? "LOADING..." : esc(verMore[`e${pr}`] || "LOADING...")}</div>`;
    const lines = d.lines.length ? d.lines.map(([k, x]) => `<div class="${k === "h" ? "vh" : ""}">${esc(x.toUpperCase())}</div>`).join("") : '<div class="dim">NOTHING MORE WAS WRITTEN</div>';
    return `<div class="vd">${r.prs.length > 1 ? `<div class="vt">&gt; ${esc(d.title.toUpperCase())}</div>` : ""}${lines}</div>`;
  }).join("");
}
async function renderVersions() {
  const want = detailKind;
  if (!verCache || Date.now() - verAt > 60000) {
    verLoad = verLoad || (async () => {
      try { verCache = await (await fetch("/api/versions", { cache: "no-store" })).json(); } catch { verCache = { ok: false, error: "NO LINK", list: verCache?.list || [] }; }
      verAt = Date.now();
      verLoad = null;
    })();
    if (!verCache) renderTable("versions", VER_HEAD, [], "LOADING RELEASES...", "");
    await verLoad;
    if (detailKind !== want) return;
  }
  const v = verCache;
  const rows = (v.list || []).slice(0, 40).map((r) => {
    const act = r.running ? '<span class="ok">RUNNING</span>' : r.switch ? `<button data-switch="${esc(r.tag)}">${verAsk === r.tag ? "[ SURE? RESTARTS ]" : "[ SWITCH ]"}</button>` : "<span></span>";
    const notes = (r.notes || []).length ? r.notes.map((n) => `<div>${esc(n.toUpperCase())}</div>`).join("") : '<div class="dim">NO NOTES</div>';
    const open = verOpen === r.tag;
    return `<div class="vr${r.running ? " here" : ""}${open ? " open" : ""}" data-ver="${esc(r.tag)}"><span>${open ? "v" : "&gt;"} ${esc(r.tag.toUpperCase())}</span><span>${esc(r.date)}</span><span class="vn">${notes}${open ? versionMore(r) : ""}</span>${act}</div>`;
  });
  const foot = v.hold ? `HELD AT ${esc(v.hold.toUpperCase())} // AUTO UPDATE PAUSED UNTIL YOU SWITCH TO THE NEWEST OR UPDATE` : v.exe ? "CLICK A VERSION FOR THE FULL NOTES // SWITCH WORKS FOR V2.11.0 AND NEWER, WHICH CAN ALL SWITCH BACK" : "CLICK A VERSION FOR THE FULL NOTES // SWITCHING NEEDS THE SYSMON.EXE BUILD";
  renderTable("versions", VER_HEAD, rows, v.error ? `CAN'T REACH GITHUB // ${esc(v.error)}` : "NO RELEASES", foot);
}
const VER_HEAD = `<div class="vr lh"><span>VERSION</span><span>DATE</span><span>CHANGES</span><span></span></div>`;

// -= First click asks, second switches =-
async function versionAct(tag) {
  if (verAsk !== tag) { verAsk = tag; return renderVersions(); }
  verAsk = null;
  uiLog("event", `VERSION SWITCH ${tag}`);
  try {
    const r = await (await fetch("/api/versions", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ tag }) })).json();
    toast(r.ok ? `SWITCHING TO ${tag.toUpperCase()}` : r.error || "SWITCH FAILED", r.ok ? "DOWNLOADING, THEN RESTARTING" : "");
  } catch {
    toast("SWITCH FAILED", "NO LINK");
  }
  renderVersions();
}

// -= Send the Parsec login or logout =-
async function parsecAct(act) {
  uiLog("event", `PARSEC ${act.toUpperCase()} CLICKED`);
  const msg = $("#pk-msg");
  const body = act === "login" ? { email: $("#pk-email").value, password: $("#pk-pass").value, tfa: $("#pk-tfa").value } : {};
  if (msg) msg.textContent = "...";
  try {
    const r = await (await fetch(`/api/parsec-${act}`, { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json();
    if (msg) msg.textContent = r.ok ? "LOGGED IN // LOADING..." : r.error || "FAILED";
    if (r.tfa) $("#pk-tfa").focus();
  } catch {
    if (msg) msg.textContent = "NO LINK";
  }
}

// -= Min and max of a series =-
function range(list) {
  const vals = (list || []).filter((v) => v != null);
  return vals.length ? [Math.min(...vals), Math.max(...vals)] : [null, null];
}

// --== SPECS ==--

let specCache = null, specAt = 0, specsUp = false;
const SPEC_KINDS = ["cpu", "gpu", "ram", "disk", "net", "fps"];
const SPEC_NAMES = { cpu: "CPU", gpu: "GPU", ram: "RAM", disk: "DRIVE", net: "NETWORK", fps: "DISPLAY" };

// -= Part specs from Windows, read once and kept =-
async function loadSpecs() {
  if (Date.now() - specAt < (specCache?.ready ? 60000 : 2000)) return;
  specAt = Date.now();
  try {
    specCache = await (await fetch("/api/specs", { cache: "no-store" })).json();
  } catch {}
}

// -= Sections for one part: titled rows or tables =-
function specPage(kind, arg, s, sp = specCache || {}) {
  if (!SPEC_KINDS.includes(kind)) return [];
  const pg = sp.pages || {};
  const live = { disk: arg, net: s?.net?.name }[kind];
  let secs = (kind === "disk" || kind === "net" ? pg[kind]?.[live] : pg[kind]) || [];
  secs = secs.map((x) => ({ ...x, rows: x.rows && [...x.rows], mark: x.table && live ? String(kind === "net" ? live.toUpperCase() : live) : null }));
  if (kind === "gpu" && s?.gpu?.vram_total) {
    const vram = ["VRAM", `${Math.round(s.gpu.vram_total / 1024) || fix(s.gpu.vram_total / 1024, 1)} GB`];
    const card = secs.find((x) => x.title === "CARD");
    if (card) card.rows.splice(card.rows[0]?.[0] === "NAME" ? 1 : 0, 0, vram);
    else secs.unshift({ title: "CARD", rows: [vram] });
  }
  const real = secs.some((x) => x.title !== "CARD" || x.rows.length > 1) || (kind !== "gpu" && secs.length);
  if (real) return secs;
  const why = sp.error || (sp.ready ? "WINDOWS REPORTED NOTHING FOR THIS PART" : "READING FROM WINDOWS...");
  return [...secs, { title: "SPECS", rows: [["STATUS", why]] }];
}

// -= One section as HTML =-
function specSection(x) {
  if (x.table) {
    const head = `<tr>${x.head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr>`;
    const body = x.table.map((r) => `<tr${x.mark && r[0] === x.mark ? ' class="on"' : ""}>${r.map((c) => `<td title="${esc(c)}">${esc(c)}</td>`).join("")}</tr>`).join("");
    return `<section><h4>${esc(x.title)}</h4><table>${head}${body}</table></section>`;
  }
  const rows = x.rows.map(([k, v]) => `<span>${esc(k)}</span><span title="${esc(v)}">${esc(v)}</span>`).join("");
  return `<section><h4>${esc(x.title)}</h4><div class="sp-rows">${rows}</div></section>`;
}

// -= Specs button shows only on part pop-outs =-
function renderSpecButton(kind) {
  const btn = $("#d-info");
  if (btn) btn.hidden = cfg.show_specs === false || !SPEC_KINDS.includes(kind);
}

// -= Big value split from its unit for a tile =-
const tileRate = (bps) => (bps == null ? ["--", ""] : rate(bps));
const tileBytes = (b) => (b == null ? ["--", ""] : bytes(b).split(" "));

// -= Name and four big numbers for the part beside its specs =-
function specTiles(kind, arg, s) {
  const c = s?.cpu || {}, g = s?.gpu || {}, r = s?.ram || {}, n = s?.net || {}, f = s?.fps || {};
  const d = (s?.disks || []).find((x) => arg && x.mount.toUpperCase().startsWith(arg.toUpperCase())) || {};
  const ping = (n.ping || []).find((p) => p.ms != null);
  const parts = {
    gpu: [g.name, [["VRAM", g.vram_total ? Math.round(g.vram_total / 1024) : "--", "GB"], ["TEMP", fix(g.temp), "°C"], ["CLOCK", fix(g.clock), "MHz"], ["FAN", fix(g.fan), "RPM"]]],
    cpu: [c.name, [["THREADS", c.cores ?? "--", ""], ["TEMP", fix(c.temp), "°C"], ["CLOCK", fix(c.clock), "MHz"], ["POWER", fix(c.power), "W"]]],
    ram: [r.label || "RAM", [["TOTAL", ...tileBytes(r.total)], ["USED", ...tileBytes(r.used)], ["FREE", ...tileBytes(r.free)], ["LOAD", fix(r.load), "%"]]],
    disk: [`DRIVE ${arg || ""}`, [["SIZE", ...tileBytes(d.total)], ["USED", fix(d.pct), "%"], ["READ", ...tileRate(d.read)], ["WRITE", ...tileRate(d.write)]]],
    fps: [f.app ? prog(f.app) : "DISPLAY", [["FPS", f.fps ?? "--", ""], ["REFRESH", f.hz ?? "--", "Hz"], ["FRAME", f.fps ? fix(1000 / f.fps, 1) : "--", "ms"], ["GPU LOAD", fix(g.load), "%"]]],
    net: [n.name, [["DOWN", ...tileRate(n.down)], ["UP", ...tileRate(n.up)], ["PING", ping ? fix(ping.ms, ping.ms < 10 ? 1 : 0) : "--", "ms"], ["RECEIVED", ...tileBytes(n.down_total)]]],
  };
  const [name, tiles] = parts[kind] || [SPEC_NAMES[kind], []];
  return { name: String(name || SPEC_NAMES[kind] || "").toUpperCase(), tiles };
}

// -= Fill the side column with the part name and its tiles =-
function renderSpecTiles(kind, arg) {
  const t = specTiles(kind, arg, lastStats);
  setText($("#sp-part"), `> ${t.name}`);
  setHTML($("#sp-tiles"), t.tiles.map(([k, v, u]) => `<div class="sp-tile"><span>${esc(k)}</span><b>${esc(String(v))}</b>${u ? `<i>${esc(u)}</i>` : ""}</div>`).join(""));
}

// -= Fill the specs pop-out =-
function renderSpecsPop() {
  if (!specsUp || !detailKind) return;
  const [kind, arg] = detailKind;
  setText($("#sp-title"), `> ${SPEC_NAMES[kind] || ""}${kind === "disk" && arg ? ` ${arg}` : ""} SPECS`);
  const body = $("#sp-body");
  const html = specPage(kind, arg, lastStats).map(specSection).join("");
  if (body._html !== html) { body.innerHTML = html; body._html = html; }
  renderSpecTiles(kind, arg);
  if (typeof holoShow === "function") holoShow($("#sp-holo"), kind, arg, holoInfo(kind, arg, specPage(kind, arg, lastStats)));
}

// -= Every part as plain text to paste, without addresses =-
function specsText(sp = specCache || {}, s = lastStats || {}) {
  const pg = sp.pages || {};
  const rowsOf = (secs, title) => (secs || []).find((x) => x.title === title)?.rows || [];
  const get = (rows, k) => rows.find((r) => r[0] === k)?.[1] || null;
  const join = (...xs) => xs.filter(Boolean).join(" // ");
  const proc = rowsOf(pg.cpu, "PROCESSOR"), card = rowsOf(pg.gpu, "CARD");
  const vram = s.gpu?.vram_total ? `${Math.round(s.gpu.vram_total / 1024)} GB` : null;
  const lines = [
    ["CPU", join(get(proc, "NAME") || s.cpu?.name?.toUpperCase(), get(sp.cpu || [], "CORES"), get(sp.cpu || [], "BASE CLOCK"))],
    ["BOARD", join(get(sp.board || [], "BOARD"), get(sp.board || [], "BIOS") && `BIOS ${get(sp.board, "BIOS")}`)],
    ["GPU", join(get(card, "NAME") || s.gpu?.name?.toUpperCase(), vram, get(sp.gpu || [], "DRIVER") && `DRIVER ${get(sp.gpu, "DRIVER")}`)],
    ["RAM", join(get(sp.ram || [], "INSTALLED"), get(sp.ram || [], "TYPE"), get(sp.ram || [], "SPEED"), get(sp.ram || [], "SLOTS"))],
    ["DISPLAY", get(sp.display || [], "MAIN DISPLAY")],
    ...Object.entries(sp.disk || {}).map(([l, rows], i) => [i ? "" : "DRIVES", join(l, get(rows, "MODEL"), get(rows, "TYPE"), get(rows, "CAPACITY"))]),
    ...Object.entries(sp.net || {}).map(([c, rows], i) => [i ? "" : "NET", join(c.toUpperCase(), get(rows, "ADAPTER"), get(rows, "LINK SPEED"))]),
    ["OS", get(sp.board || [], "WINDOWS")],
  ].filter(([, v]) => v);
  const ver = s.app?.version ? ` ${s.app.version.toUpperCase()}` : "";
  return [`MY PC // FROM SYSMON${ver}`, ...lines.map(([k, v]) => k.padEnd(9) + v)].join("\n");
}

// -= Copy every spec, with a fallback when the clipboard API is refused =-
async function copySpecs() {
  if (!specsUp) return;
  await loadSpecs();
  const text = specsText();
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch {}
  if (!ok) {
    const box = document.createElement("textarea");
    box.value = text;
    box.style.cssText = "position:fixed;opacity:0";
    document.body.append(box);
    box.select();
    try { ok = document.execCommand("copy"); } catch {}
    box.remove();
  }
  if (typeof pressFlash === "function") pressFlash($("#sp-copy"));
  if (typeof uiLog === "function") uiLog("event", "SPECS COPIED");
  toast(ok ? "COPIED" : "COULD NOT COPY", ok ? "CPU, BOARD, GPU, RAM, DRIVES, NETWORK AND WINDOWS // NO ADDRESSES" : "WINDOWS REFUSED THE CLIPBOARD");
}

// -= Is the specs pop-out open =-
const specsOpen = () => specsUp;

// -= Open specs on top of the part pop-out =-
async function openSpecs() {
  if (!detailKind || !SPEC_KINDS.includes(detailKind[0]) || cfg.show_specs === false) return;
  specsUp = true;
  if (typeof uiLog === "function") uiLog("event", `SPECS ${detailKind[0]}`);
  $("#detail").classList.add("under");
  unshut($("#d-specs"));
  renderSpecsPop();
  await loadSpecs();
  renderSpecsPop();
}

// -= Close specs, back to the part pop-out =-
function closeSpecs(now = false) {
  if (!specsUp) return;
  specsUp = false;
  if (typeof holoShow === "function") holoShow(null);
  $("#detail").classList.remove("under");
  const box = $("#d-specs");
  if (now) { box.classList.remove("open", "closing"); return; }
  shut(box);
}

// -= Pop-out title, stepped down in size until it fits =-
function fitTitle(text) {
  const el = $("#d-title"), pick = $("#d-only"), key = `${text}|${pick.hidden}|${pick.textContent}|${$("#d-info").hidden}|${$("#d-range").textContent.length}`;
  if (el._fit === key) return;
  el._fit = key;
  setText(el, text);
  for (const px of [44, 38, 32, 28]) {
    el.style.fontSize = `${px}px`;
    if (el.scrollWidth <= el.clientWidth) break;
  }
}

// -= Draw the open detail view =-
async function renderDetail() {
  if (!detailKind || !lastStats) return;
  const [kind, arg] = detailKind;
  const spec = DETAIL[kind](lastStats, arg);
  renderRangeBar(spec.log);
  if (spec.log) {
    detailSpec = spec;
    renderDetailProcs(null);
    renderOnlyPick(kind);
    $("#d-sens").innerHTML = ""; $("#d-sens")._html = "";
    renderSpecButton(kind);
    fitTitle(spec.title);
    return spec.custom ? spec.custom() : renderLog();
  }
  const want = detailKind;
  renderSpecButton(kind);
  renderOnlyPick(kind);
  fitTitle(spec.title);
  if (kind === "disk") loadDrive(arg);
  await Promise.all([loadHistory(), specsUp ? loadSpecs() : null]);
  if (detailKind !== want) return;
  renderSpecsPop();

  const box = $("#d-grid");
  box.dataset.layout = spec.layout || "";
  if (box._html) { box.innerHTML = ""; box._html = ""; }
  renderDetailProcs(spec.procs);
  const sig = spec.cards.map((c) => `${c.span || 1}${c.wide ? "w" : ""}`).join("");
  if (box.children.length !== spec.cards.length || box._sig !== sig) {
    box._sig = sig;
    dropCanvases(box);
    drawInAt = performance.now();
    box.innerHTML = spec.cards.map((c) => `<div class="d-card${c.wide ? " wide" : ""}${c.span === 2 ? " span2" : ""}${c.wrap ? " wrap" : ""}${c.cls ? ` ${c.cls}` : ""}"><div class="d-top"><span class="k"></span><span class="d-mm"></span><span class="d-now"></span></div><div class="bar d-meter"><i></i></div><div class="graph-wrap"><canvas></canvas></div><div class="d-legend"></div></div>`).join("");
  }
  spec.cards.forEach((card, i) => {
    const el = box.children[i];
    setText($(".k", el), card.k);
    const meter = $(".d-meter", el);
    meter.style.display = card.meter == null ? "none" : "";
    if (card.meter != null) setBar(meter, card.meter, card.meter >= 90 ? "hot" : card.meter >= 75 ? "warn" : "info");
    if (card.map) return drawMap(el, $("canvas", el), card.map);
    const [data] = card.key ? srcOf(card.key) : [[]];
    const [lo, hi] = range(data);
    const liveNow = (long[card.key] || []).at(-1);
    const only = onlyProg && card.key ? onlySrc(card.key) : null;
    el.classList.toggle("whole", !!onlyProg && !only);
    el.dataset.whole = kind === "disk" ? "THIS DRIVE ONLY" : "WHOLE PC ONLY";
    if (only) {
      const [plo, phi] = range(only[0]), mine = only[0].at(-1);
      setText($(".k", el), `${card.k} // ${title(onlyProg)}`);
      setText($(".d-now", el), card.fmt(mine ?? 0));
      return setText($(".d-mm", el), `${kind === "disk" ? "THIS DRIVE" : "WHOLE PC"} ${card.fmt(liveNow ?? data[data.length - 1])}${phi != null ? ` // LO ${card.fmt(plo)} // HI ${card.fmt(phi)}` : ""}`);
    }
    setText($(".d-now", el), card.now ?? card.fmt(liveNow ?? data[data.length - 1]));
    setText($(".d-mm", el), card.mm ?? (hi != null ? `LO ${card.fmt(lo)} // HI ${card.fmt(hi)}` : ""));
  });
  detailSpec = spec;
  drawDetailCards();

  const sens = $("#d-sens");
  if (spec.sensors) {
    await loadSensors();
    if (detailKind !== want) return;
    const rows = sensorCache[spec.sensors] || [];
    const unit = (v) => (v == null ? "-" : String(v).replace(/\s+(%|°C)/, "$1"));
    const html = rows.map(([g, n, v]) => `<div><span>${g.toUpperCase()}</span><span>${n.toUpperCase()}</span><span>${unit(v)}</span></div>`).join("");
    if (sens._html !== html) { sens.innerHTML = html; sens._html = html; sizeEpoch++; }
  } else if (sens._html) {
    sens.innerHTML = ""; sens._html = ""; sizeEpoch++;
  }
}

// -= How far the graphs have drawn in since the cards were built, 0 to 1 =-
const DRAW_IN_MS = 700;
let drawInAt = 0, graphHover = null;
function drawInAmount(ms) {
  if (cfg.draw_in === false || !cfg.anim_fps) return 1;
  const t = Math.max(0, ms) / DRAW_IN_MS;
  return t >= 1 ? 1 : 1 - (1 - t) ** 3;
}

// -= Draw every card canvas, called each frame =-
function drawDetailCards() {
  const reveal = drawInAmount(performance.now() - drawInAt);
  const spec = detailSpec, box = $("#d-grid");
  if (!spec || spec.log || !detailKind || box.children.length !== spec.cards.length) return;
  spec.cards.forEach((card, i) => {
    const cv = $("canvas", box.children[i]), ctx = fitCanvas(cv);
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (card.map) return paintMap(ctx, cv);
    if (card.draw) return card.draw(ctx, cv);
    grid(ctx, cv.width, cv.height, 24);
    const [raw, span] = card.key ? srcOf(card.key) : [[], 2];
    const data = card.idle ? idleZero(raw) : raw;
    const only = onlyProg ? onlySrc(card.key) : null;
    let [lo, hi] = range(data);
    if (only) { const [, ohi] = range(only[0]); if (ohi != null) hi = Math.max(hi ?? 0, ohi); }
    if (!card.key || hi == null) return;
    const live = detailRange === "10m" || detailRange === "1m";
    let base = 0, top = card.max || Math.max(1, hi * 1.15);
    if (card.full && cfg.graph_scale !== "zoom") top = Math.max(card.full, hi);
    else if (card.zoom) {
      const pad = Math.max((hi - lo) * 0.25, card.zoom / 2);
      base = Math.max(0, lo - pad);
      top = hi + pad - base;
    }
    const shifted = data.map((v) => (v == null ? null : v - base));
    const fmt = (v) => card.fmt(v + base);
    const x = cv.width * reveal;
    if (reveal < 1) { ctx.save(); ctx.beginPath(); ctx.rect(0, 0, x, cv.height); ctx.clip(); }
    const mine = only ? only[0].map((v) => (v == null ? null : v - base)) : null;
    if (mine) {
      series(ctx, cv.width, cv.height, shifted, top, color("--dim"), null, span, live ? 1 : 2);
      series(ctx, cv.width, cv.height, mine, top, color(card.c), tint("--glow-rgb", 0.06), only[1], live ? 1 : 2);
    } else series(ctx, cv.width, cv.height, shifted, top, color(card.c), tint("--glow-rgb", 0.06), span, live ? 1 : 2);
    if (reveal < 1) { ctx.restore(); scanHead(ctx, x, cv.height, color(card.c)); }
    axis(ctx, cv.width, cv.height, top, fmt, base > 0);
    const [mark, markSpan] = mine ? [mine, only[1]] : [shifted, span];
    if (graphHover != null && reveal >= 1) hoverMark(ctx, cv.width, cv.height, mark, top, fmt, color(card.c), markSpan, live ? 1 : 2, i === 0);
    else if (reveal >= 1) peakLabel(ctx, cv.width, cv.height, mark, top, fmt, color(card.c), markSpan, 20);
  });
}

// -= How long ago a hovered point was =-
function agoText(ms) {
  const s = Math.round(ms / 1000);
  if (s < 1) return "NOW";
  if (s < 60) return `${s} S AGO`;
  if (s < 3600) return `${Math.round(s / 60)} MIN AGO`;
  if (s < 86400) return `${Math.round(s / 3600)} H AGO`;
  return `${Math.round(s / 86400)} D AGO`;
}

// -= Boxed label on a graph =-
function tagBox(ctx, w, x, y, text, stroke, px, below) {
  ctx.font = canvasFont(px);
  const tw = ctx.measureText(text).width;
  const tx = Math.min(Math.max(x - tw / 2, 2), w - tw - 4);
  const ty = below ? y + 8 : y - px - 10;
  ctx.fillStyle = "rgba(0, 0, 0, 0.75)";
  ctx.fillRect(tx - 4, ty, tw + 8, px + 4);
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 1;
  ctx.strokeRect(tx - 4.5, ty - 0.5, tw + 9, px + 5);
  ctx.fillStyle = stroke;
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  ctx.fillText(text, tx, ty + 3);
}

// -= Line, dot and value at the hovered moment, the same moment on every graph =-
function hoverMark(ctx, w, h, data, max, fmt, stroke, span, mode, first) {
  if (!data.length) return;
  const dx = w / (span - 1);
  const x0 = w - (data.length - 1) * dx - (mode < 2 ? scrollPhase : 0) * dx;
  const n = Math.min(Math.max(Math.round((graphHover * w - x0) / dx), 0), data.length - 1);
  const x = x0 + n * dx, v = data[n];
  ctx.save();
  ctx.strokeStyle = stroke;
  ctx.globalAlpha = 0.6;
  ctx.lineWidth = 1.5;
  ctx.setLineDash([5, 5]);
  ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
  ctx.setLineDash([]);
  ctx.globalAlpha = 1;
  const step = mode === 2 && histData ? histData.step * 1000 : cfg.refresh_ms;
  const ago = (data.length - 1 - n) * step;
  let text = v == null ? "--" : fmt(v);
  if (v != null) {
    const y = h - 3 - (Math.min(v, max) / max) * (h - 8);
    ctx.fillStyle = stroke;
    ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = color("--bg");
    ctx.lineWidth = 2;
    ctx.stroke();
    if (first) {
      const at = new Date(Date.now() - ago);
      const clock = `${pad(at.getHours())}:${pad(at.getMinutes())}${step < 60000 ? ":" + pad(at.getSeconds()) : ""}`;
      text += ` // ${ago > 86400000 ? DAYS[at.getDay()] + " " : ""}${clock}`;
    }
    tagBox(ctx, w, x, first && y >= 40 ? Math.min(y, h - 30) : y, text, stroke, 20, y < 40);
  }
  if (first) tagBox(ctx, w, x, h - 40, agoText(ago), stroke, 16, true);
  ctx.restore();
}

// -= Redraw graphs now when motion is off, since no frame loop runs =-
function hoverAt(f) {
  if (graphHover === f) return;
  graphHover = f;
  if (!cfg.anim_fps) drawDetailCards();
}


// -= Program list with click-twice kill =-
let procFind = "", lastProcSpec = null;
function renderDetailProcs(p) {
  const box = $("#d-procs");
  lastProcSpec = p;
  if (!p) { box.innerHTML = ""; box._html = ""; return; }
  if (p.info && !p.list) {
    const rows = p.info.map(([k, v, c]) => `<div class="kvr"><span>${k}</span><b class="${c || ""}">${v}</b></div>`).join("");
    const html = `<div class="ph"><span class="n">${p.title || ""}</span></div>` + (rows || `<div class="dim">${p.empty}</div>`) + (p.extra || "");
    if (box._html !== html) { box.innerHTML = html; box._html = html; }
    return;
  }
  const head = `<div class="ph"><span class="sw"></span><span class="kd"></span><span class="n">${p.label || "PROGRAM"}</span>${p.head.map((h) => `<span class="c">${h}</span>`).join("")}</div>`;
  const fit = 80, isSvc = (x) => x.name.startsWith("svc:");
  const q = procFind.trim().toUpperCase();
  const src = q ? p.list.filter((x) => title(x.name).includes(q) || x.name.toUpperCase().includes(q)) : p.list;
  let list = src.filter((x) => !isSvc(x)).slice(0, fit).concat(src.filter(isSvc));
  if (procsIn || detailArmed) {
    const at = (n) => { const i = procsOrder.indexOf(n); return i < 0 ? 1e9 : i; };
    list = src.filter((x) => procsOrder.includes(x.name)).concat(list.filter((x) => !procsOrder.includes(x.name)));
    list = list.slice(0, fit + 60).sort((a, b) => at(a.name) - at(b.name));
  }
  list = list.filter((x) => !isSvc(x)).concat(list.filter(isSvc));
  procsOrder = list.map((x) => x.name);
  const nSvc = list.filter(isSvc).length;
  const hungs = new Set((lastStats?.hung || []).map((h) => h.name));
  const rows = list.map((x) => {
    const armedRow = detailArmed === x.name;
    const cls = ["pr", armedRow ? "armed" : "", x.susp ? "susp" : "", hungs.has(x.name) ? "hung" : "", detailHover === x.name ? "hov" : "", onlyProg === x.name ? "only" : ""].join(" ");
    return `<div class="${cls}" data-kill="${x.name.replace(/"/g, "")}"><span class="sw"${x.sw ? ` style="background:${x.sw}"` : ""}></span><span class="kd kd-${kindOf(x.name)}"></span><span class="n">${title(x.name)}${p.counts?.[x.name] > 1 ? ` <em>(${p.counts[x.name]})</em>` : ""}${modeTag(x.name)}</span>${x.cols.map(([t, c], i) => `<span class="c ${c || ""}">${armedRow && !i ? "KILL?" : t}</span>`).join("")}</div>`;
  });
  if (nSvc) rows.splice(list.length - nSvc, 0, `<div class="sec">&gt; WINDOWS SERVICES <em>(${nSvc})</em>${p.bloat ? `<button class="bl-btn" data-bloat-open="svc">STOP EXTRAS</button>` : ""}</div>`);
  if (!rows.length) rows.push(`<div class="dim">${q ? "NO PROGRAM MATCHES" : p.empty || "NO DATA"}</div>`);
  if (box._html !== "list") {
    box.innerHTML = `<div class="ph"></div><label class="find"><span>&gt;</span><input id="d-find" type="text" spellcheck="false" autocomplete="off" placeholder="FILTER // CLICK HERE OR PRESS /"></label><div class="rows"></div><div class="kinds">${KINDS.map(([k, t]) => `<span><span class="kd kd-${k}"></span>${t}</span>`).join("")}</div><div class="hint"></div><div class="pinfo"></div>`;
    box._html = "list";
  }
  const open = ((bloatOpen || startupOpen) && !!p.bloat) || !!p.takeover, btn = p.bloat ? `<button class="bl-btn${startupOpen ? " on" : ""}" data-startup-open>STARTUP</button><button class="bl-btn${bloatOpen ? " on" : ""}" data-bloat-open>BYE BYE BLOAT</button>` : "";
  const side = p.takeover || (p.info ? `<div class="ph"><span class="n">${p.title || ""}</span>${btn}</div>` + (open ? (startupOpen ? startupHtml() : bloatHtml(p.bloat)) : (p.info.map(([k, v, c]) => `<div class="kvr"><span>${k}</span><b class="${c || ""}">${v}</b></div>`).join("") || `<div class="dim">${p.none || ""}</div>`) + (p.extra || "")) : "");
  box.classList.toggle("bloat-open", open);
  const sideEl = box.lastElementChild;
  if (sideEl._html !== side) { sideEl.innerHTML = side; sideEl._html = side; sideEl.classList.toggle("small", !!p.small); }
  const [headEl, findEl, rowsEl, , hintEl] = box.children;
  if (findEl.control.value !== procFind) findEl.control.value = procFind;
  if (headEl._html !== head) { headEl.outerHTML = head; box.children[0]._html = head; }
  setText(hintEl, `${q ? `${list.length} OF ${p.list.length} MATCH` : `${list.length - nSvc} PROGRAMS${nSvc ? ` + ${nSvc} SERVICES` : ""}`} // CLICK TWICE TO KILL // RIGHT-CLICK FOR MORE`);
  patchRows(rowsEl, rows);
}

// -= Kind of a program, for the symbol beside its name =-
const KINDS = [["game", "GAME"], ["app", "APP"], ["bg", "BACKGROUND"], ["win", "WINDOWS"], ["self", "MERSYSMON"]];
const kindOf = (name) => lastStats?.kinds?.[name] || "bg";

// -= Windows description of a program when it has one, else its file name =-
const title = (name) => (lastStats?.titles?.[name] || "").replace(/[<>&]/g, "").toUpperCase() || prog(name);

// -= Update only the rows that changed, so the list never rebuilds under a scroll =-
function patchRows(el, rows) {
  const old = el._rows || [];
  rows.forEach((html, i) => {
    if (old[i] === html) return;
    const cur = el.children[i];
    if (cur) cur.outerHTML = html; else el.insertAdjacentHTML("beforeend", html);
  });
  while (el.children.length > rows.length) el.lastElementChild.remove();
  el._rows = rows;
}

// -= Block map of RAM by program =-
function drawMap(el, cv, m) {
  fitCanvas(cv);
  const cell = 22, gap = 4, step = cell + gap;
  const cols = Math.floor((cv.width + gap) / step), rows = Math.floor((cv.height + gap) / step);
  const n = cols * rows, per = m.total / n;
  const ox = (cv.width - (cols * step - gap)) / 2;
  const top = m.list.slice(0, MAP_COLORS.length);
  const blocks = [];
  let shown = 0;
  const busy = (x) => (m.still.includes(x.name) ? 0 : Math.min(1, Math.max(Math.sqrt((m.cpu[x.name] || 0) / 25), Math.abs(x.delta || 0) / (64 * MB))));
  top.forEach((x, i) => {
    const k = Math.max(1, Math.round(x.bytes / per)), rate = m.still.includes(x.name) ? 0 : 0.12 + 5 * busy(x);
    for (let j = 0; j < k; j++) blocks.push({ c: MAP_COLORS[i], name: x.name, rate });
    shown += x.bytes;
  });
  const rest = m.list.slice(top.length), restBytes = rest.reduce((a, x) => a + x.bytes, 0) || 1;
  const restRate = 0.12 + 5 * rest.reduce((a, x) => a + busy(x) * x.bytes, 0) / restBytes;
  const other = Math.max(0, Math.round(((m.used || 0) - shown) / per));
  for (let j = 0; j < other; j++) blocks.push({ c: color("--dim"), name: null, rate: restRate });
  const glow = mapState?.glow?.length === n ? mapState.glow : new Float32Array(n);
  mapState = { blocks, n, cols, ox, step, cell, glow, last: mapState?.last || 0 };
  setText($(".d-now", el), `${n} BLOCKS // 1 = ${bytes(per)}`);
  setText($(".d-mm", el), "");
  const legend = top.map((x, i) => `<span><i style="background:${MAP_COLORS[i]}"></i>${prog(x.name)} ${bytes(x.bytes)}</span>`).join("")
    + `<span><i style="background:var(--dim)"></i>OTHER ${bytes(Math.max(0, (m.used || 0) - shown))}</span><span><i class="free"></i>FREE ${bytes(m.total - (m.used || 0))}</span>`;
  const leg = $(".d-legend", el);
  if (leg._html !== legend) { leg.innerHTML = legend; leg._html = legend; }
}

// -= Paint the map: blocks flash at random, more often the busier their program is =-
function paintMap(ctx, cv) {
  const st = mapState;
  if (!st) return;
  const { blocks, n, cols, ox, step, cell, glow } = st;
  const t = performance.now() / 1000, dt = Math.min(0.25, t - (st.last || t)), fade = Math.exp(-dt / 0.22);
  st.last = t;
  ctx.lineWidth = 1;
  ctx.strokeStyle = tint("--glow-rgb", 0.12);
  for (let i = 0; i < n; i++) {
    const x = ox + (i % cols) * step, y = Math.floor(i / cols) * step;
    const b = blocks[i];
    if (!b) { ctx.strokeRect(x + 0.5, y + 0.5, cell - 1, cell - 1); continue; }
    const lit = !detailHover || detailHover === b.name;
    glow[i] = Math.random() < b.rate * dt ? 1 : glow[i] * fade;
    ctx.globalAlpha = lit ? 0.5 + 0.45 * glow[i] : 0.12;
    ctx.fillStyle = b.c;
    ctx.fillRect(x, y, cell, cell);
  }
  ctx.globalAlpha = 1;
}

// -= Arm or kill from the detail list =-
async function onDetailProcClick(e) {
  const st = e.target.closest("[data-startup-open], [data-startup-toggle], .st [data-what], [data-startup-close]");
  if (st) { e.stopPropagation(); return onStartupClick(st); }
  const dv = e.target.closest("[data-drive-test], [data-drive-files]");
  if (dv || e.target.closest(".dc")) { e.stopPropagation(); return dv && driveClick(dv); }
  const bl = e.target.closest("[data-bloat-open], [data-bloat-pick], [data-bloat-keep], [data-bloat-go], [data-bloat-close], [data-bloat-back], [data-what]");
  if (bl || e.target.closest(".bl")) { e.stopPropagation(); return bl && onBloatClick(bl); }
  const row = e.target.closest("[data-kill]");
  if (e.target.closest(".find")) return;
  if (!row) return closeDetail();
  e.stopPropagation();
  const name = row.dataset.kill;
  clearTimeout(detailArmTimer);
  if (detailArmed !== name) {
    detailArmed = name;
    detailArmTimer = setTimeout(() => { detailArmed = null; renderDetail(); }, 3000);
    return renderDetail();
  }
  detailArmed = null;
  return killProgram(name);
}

// -= Kill every process of a program and say how it went =-
async function killProgram(name) {
  try {
    const res = await fetch("/api/kill", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" },
      body: JSON.stringify({ name }),
    });
    const r = await res.json();
    if (r.ok) toast(r.quit ? "CLOSING MERSYSMON" : `KILLED ${prog(name)}`, `${r.killed} PROCESS${r.killed === 1 ? "" : "ES"}${r.denied ? ` // ${r.denied} DENIED` : ""}`);
    else toast(`COULD NOT KILL ${prog(name)}`, r.error || "");
  } catch {
    toast(`COULD NOT KILL ${prog(name)}`, "NO LINK");
  }
  renderDetail();
}

// --== BYE BYE BLOAT ==--
let bloatOpen = false, bloatPick = new Set(), svcPick = new Set(), bloatOnly = "", bloatKeep = false, bloatBusy = false;

// -= Checklist of running bloat and extra services, shown in place of the program list =-
function bloatHtml(b) {
  const sv = b.svc || { running: [], kept: [] }, run = bloatOnly === "svc" ? [] : b.running || [], srun = sv.running || [];
  const picked = run.filter((x) => bloatPick.has(x.key)).concat(srun.filter((x) => svcPick.has(x.key)));
  const total = picked.reduce((n, x) => n + x.bytes, 0), warns = bloatKeep ? picked.filter((x) => x.warn) : [];
  const rowOf = (x, kind, on) => `<div class="bl-row${on ? " on" : ""}" data-bloat-pick="${esc(x.key)}"${kind === "svc" ? " data-svc" : ""}><span class="bx"></span><span class="n">${esc(x.label)}<small>${esc(x.what || "")}${x.warn ? ` // <em class="w">${x.warn}</em>` : x.note ? ` // ${x.note}` : ""}</small></span><span class="c">${x.bytes ? bytes(x.bytes) : "SHARED"}</span><button class="bl-q" data-what="${kind}|${esc(x.key)}">?</button></div>`;
  const rows = run.map((x) => rowOf(x, "bloat", bloatPick.has(x.key))).join(""), svcRows = (list) => list.map((x) => rowOf(x, "svc", svcPick.has(x.key))).join("");
  const apps = srun.filter((x) => x.app), srows = svcRows(srun.filter((x) => !x.app)) + (apps.length ? `<div class="bl-g">FROM YOUR PROGRAMS // ${apps.length}<small>THE PROGRAM MAY NOT WORK FULLY WITHOUT IT</small></div>${svcRows(apps)}` : "");
  const backOf = (k, kind) => `<div class="bl-row kept"><span class="n">${esc(k.label)}</span>${k.warn ? `<span class="w">${k.warn}</span>` : ""}<button data-bloat-back="${esc(k.key)}"${kind === "svc" ? " data-svc" : ""}>LET BACK</button></div>`;
  const back = (bloatOnly === "svc" ? [] : b.kept || []).map((k) => backOf(k, "bloat")).join("") + (sv.kept || []).map((k) => backOf(k, "svc")).join("");
  const any = run.length + srun.length;
  return `<div class="bl">`
    + (bloatOnly === "svc" ? "" : `<div class="bl-h">BYE BYE BLOAT // ${run.length} RUNNING</div>${rows || `<div class="dim">NOTHING FROM THE LIST IS RUNNING</div>`}`)
    + `<div class="bl-h${bloatOnly === "svc" ? "" : " bl-kept"}">EXTRA SERVICES // ${srun.length} RUNNING${srun.length ? ` // ${bytes(srun.reduce((n, x) => n + x.bytes, 0))}` : ""}</div>${srows || `<div class="dim">NONE OF THEM IS RUNNING</div>`}`
    + (any ? `<div class="bl-row bl-keep${bloatKeep ? " on" : ""}" data-bloat-keep><span class="bx"></span><span class="n">KEEP THEM FROM COMING BACK</span></div>`
    + `<div class="bl-sub in">STOPS THEM STARTING WITH WINDOWS // LET BACK ANY TIME</div>`
    + warns.map((x) => `<div class="bl-warn">${esc(x.label)} WILL STAY OFF // ${x.warn}</div>`).join("")
    + `<div class="bl-go"><button data-bloat-go${picked.length && !bloatBusy ? "" : " disabled"}>${bloatOnly === "svc" ? `STOP ${picked.length} // ${bytes(total)}` : `BYE BYE ${bytes(total)}`}</button><button data-bloat-close>CANCEL</button></div>` : `<div class="bl-go"><button data-bloat-close>CLOSE</button></div>`)
    + (back ? `<div class="bl-h bl-kept">KEPT AWAY</div>${back}` : "") + "</div>";
}

// -= Open, pick, end or let back from the checklist =-
async function onBloatClick(el) {
  const b = lastProcSpec?.bloat || { running: [], kept: [] }, d = el.dataset, sv = b.svc || { running: [], kept: [] };
  if ("what" in d) return openWhat(...d.what.split("|"));
  if ("bloatOpen" in d) {
    const only = d.bloatOpen === "svc" ? "svc" : "";
    bloatOpen = !(bloatOpen && bloatOnly === only);
    bloatOnly = only;
    startupOpen = false;
    bloatPick = new Set(only ? [] : b.running.filter((x) => x.on).map((x) => x.key));
    svcPick = new Set(sv.running.filter((x) => x.on).map((x) => x.key));
    bloatKeep = false;
  } else if ("bloatClose" in d) bloatOpen = false;
  else if ("bloatPick" in d) {
    const set = "svc" in d ? svcPick : bloatPick;
    set.has(d.bloatPick) ? set.delete(d.bloatPick) : set.add(d.bloatPick);
  } else if ("bloatKeep" in d) bloatKeep = !bloatKeep;
  else if ("bloatGo" in d && !bloatBusy) {
    const keys = bloatOnly === "svc" ? [] : b.running.filter((x) => bloatPick.has(x.key)).map((x) => x.key), svcs = sv.running.filter((x) => svcPick.has(x.key)).map((x) => x.key);
    bloatBusy = true;
    renderDetail();
    const r = await bloatPost({ act: "bye", keys, svcs, keep: bloatKeep });
    bloatBusy = false;
    if (r.ok) {
      bloatOpen = false;
      toast(`BYE BYE // ${bytes(r.freed || 0)} BACK`, [`ENDED ${r.ended.length}`, r.kept.length ? `KEPT AWAY ${r.kept.length}` : "", r.denied.length ? `${r.denied.length} DENIED` : ""].filter(Boolean).join(" // "));
    } else toast(bloatOnly === "svc" ? "NOTHING WAS STOPPED" : "BYE BYE BLOAT DID NOTHING", r.error || "");
  } else if ("bloatBack" in d) {
    const isSvc = "svc" in d, name = ((isSvc ? sv : b).kept.find((k) => k.key === d.bloatBack) || {}).label || "";
    const r = await bloatPost({ act: "back", key: d.bloatBack, svc: isSvc });
    toast(r.ok ? `LET ${name} BACK` : `COULD NOT LET ${name} BACK`, r.ok ? "IT CAN START AGAIN" : r.error || "");
  }
  renderDetail();
}

// -= Send one checklist action to Sysmon =-
async function bloatPost(body) {
  try {
    return await (await fetch("/api/bloat", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json();
  } catch {
    return { ok: false, error: "NO LINK" };
  }
}

// --== WHAT IS THIS ==--
let whatCard = null;

// -= Open the ? card: facts first, then cost and web text =-
async function openWhat(kind, key) {
  const card = whatCard = { kind, key, facts: null, more: null };
  renderWhat();
  card.facts = await whatPost({ act: "facts", kind, key });
  if (whatCard !== card) return;
  renderWhat();
  if (!card.facts.ok) return;
  card.more = await whatPost({ act: "more", kind, key });
  if (whatCard === card) renderWhat();
}

// -= Close the ? card; true when one was open =-
function closeWhat() {
  const was = !!whatCard;
  whatCard = null;
  $("#what")?.classList.remove("open");
  return was;
}

// -= Draw the ? card =-
function renderWhat() {
  const box = $("#what"), c = whatCard;
  if (!box || !c) return;
  const f = c.facts, m = c.more, kv = (k, v) => `<div class="wr"><span>${k}</span><b>${v}</b></div>`;
  let body = `<div class="dim">READING...</div>`;
  if (f && !f.ok) body = `<div class="dim">${esc(f.error || "NO LINK")}</div>`;
  else if (f) {
    const cost = m?.cost, on = cost?.count > 0;
    const now = !m ? kv("MEMORY", f.running ? "MEASURING..." : "NOT RUNNING") : !on ? kv("MEMORY", "NOT RUNNING")
      : kv(f.shared ? "MEMORY // SHARED HOST" : "MEMORY", bytes(cost.mem)) + kv("CPU", `${fix(cost.cpu, 1)}%`) + kv("DISK", `${bytes(cost.disk)}/S`) + (cost.count > 1 ? kv("PROCESSES", cost.count) : "");
    const web = m && !m.web ? "" : `<div class="wh">FROM THE WEB</div><p>${!m ? "LOOKING..." : m.text ? esc(m.text.toUpperCase()) : "NOTHING FOUND"}</p>${m?.source ? `<small>SOURCE: ${esc(m.source.toUpperCase())}</small>` : ""}`;
    body = `<div class="wh">FROM THIS PC</div>${f.rows.map(([k, v]) => kv(k, esc(String(v).toUpperCase()))).join("")}${f.note ? `<p>${esc(f.note.toUpperCase())}</p>` : ""}`
      + `<div class="wh">RIGHT NOW</div>${now}${f.boot ? kv("WHEN WINDOWS STARTS", esc(f.boot)) : ""}${web}`;
  }
  const html = `<h3>&gt; WHAT IS ${esc(f?.title || c.key.toUpperCase())}?</h3>${body}<div class="wb">${f?.ok ? `<button data-what-web>[ OPEN IN BROWSER ]</button>` : ""}<button data-what-close>[ CLOSE ]</button></div>`;
  if (box._html !== html) { box.innerHTML = html; box._html = html; }
  box.classList.add("open");
}

// -= Send one ? card request to Sysmon =-
async function whatPost(body) {
  try {
    return await (await fetch("/api/what", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json();
  } catch {
    return { ok: false, error: "NO LINK" };
  }
}

$("#what")?.addEventListener("click", async (e) => {
  if (e.target.closest("[data-what-close]")) return closeWhat();
  if (e.target.closest("[data-what-web]") && whatCard) {
    const r = await whatPost({ act: "open", kind: whatCard.kind, key: whatCard.key });
    toast(r.ok ? "OPENED" : "COULD NOT OPEN THE PAGE", r.ok ? "IN YOUR BROWSER" : r.error || "");
  }
});
addEventListener("keydown", (e) => { if (whatCard && e.key === "Escape") { e.stopImmediatePropagation(); e.preventDefault(); closeWhat(); } }, true);

// --== STARTUP LIST ==--
let startupOpen = false, startupData = null, startupBusy = new Set();

// -= Everything that starts with Windows, its impact and an on/off switch =-
function startupHtml() {
  if (!startupData) return `<div class="bl st"><div class="bl-h">STARTS WITH WINDOWS</div><div class="dim">READING...</div></div>`;
  if (!startupData.ok) return `<div class="bl st"><div class="bl-h">STARTS WITH WINDOWS</div><div class="dim">${esc(startupData.error || "COULD NOT READ THE LIST")}</div><div class="bl-go"><button data-startup-close>CLOSE</button></div></div>`;
  const items = startupData.items || [], mb = (b) => b >= 10 * MB ? `${fix(b / MB)} MB` : b >= MB ? `${fix(b / MB, 1)} MB` : `${fix(b / 1024)} KB`;
  const rows = items.map((x) => {
    const cost = x.cpu == null ? "NOT MEASURED" : `${fix(x.cpu, 1)} S // ${mb(x.disk || 0)}`;
    const imp = x.impact ? `<span class="imp imp-${x.impact.toLowerCase()}">${x.impact}</span>` : `<span class="imp">--</span>`;
    const name = esc(x.exe.replace(/\.(exe|lnk)$/i, "").toUpperCase()), what = esc(x.what);
    return `<div class="bl-row st-row${x.on ? " on" : ""}"><span class="n">${name}<small>${what === name ? esc(x.exe.toUpperCase()) : what}</small></span>${imp}<span class="c">${cost}</span>`
      + `<button class="st-tg${x.on ? " on" : ""}" data-startup-toggle="${esc(x.id)}"${startupBusy.has(x.id) ? " disabled" : ""}>${x.on ? "ON" : "OFF"}</button><button class="bl-q" data-what="startup|${esc(x.exe)}">?</button></div>`;
  }).join("");
  const on = items.filter((x) => x.on).length;
  return `<div class="bl st"><div class="bl-h">STARTS WITH WINDOWS // ${on} APP${on === 1 ? "" : "S"}${items.length > on ? ` <em>+${items.length - on} OFF</em>` : ""}</div>${rows || `<div class="dim">NOTHING STARTS WITH WINDOWS</div>`}`
    + `<div class="bl-sub in">IMPACT = CPU AND DISK IT USES WHILE WINDOWS STARTS, THE SAME NUMBERS TASK MANAGER USES${startupData.measured ? "" : " // RUN AS ADMIN TO SEE THEM"}</div>`
    + `<div class="bl-sub in">OFF ONLY STOPS IT STARTING WITH WINDOWS. NOTHING IS UNINSTALLED.</div>`
    + `<div class="bl-go"><button data-startup-close>CLOSE</button></div></div>`;
}

// -= Open, switch or look up a startup item =-
async function onStartupClick(el) {
  const d = el.dataset;
  if ("startupOpen" in d) {
    startupOpen = !startupOpen;
    bloatOpen = false;
    if (startupOpen) { startupData = null; startupPost({ act: "list" }).then((r) => { startupData = r; renderDetail(); }); }
  } else if ("startupClose" in d) startupOpen = false;
  else if ("what" in d) return openWhat(...d.what.split("|"));
  else if ("startupToggle" in d && !startupBusy.has(d.startupToggle)) {
    const item = (startupData?.items || []).find((x) => x.id === d.startupToggle);
    if (!item) return;
    startupBusy.add(item.id);
    renderDetail();
    const r = await startupPost({ act: "toggle", id: item.id, on: !item.on });
    startupBusy.delete(item.id);
    if (r.ok) item.on = r.on;
    toast(r.ok ? `${item.exe.toUpperCase()} ${r.on ? "STARTS" : "NO LONGER STARTS"} WITH WINDOWS` : `COULD NOT CHANGE ${item.exe.toUpperCase()}`, r.ok ? (r.on ? "FROM YOUR NEXT SIGN-IN" : "NOTHING WAS UNINSTALLED") : r.error || "");
  }
  renderDetail();
}

// -= Send one startup action to Sysmon =-
async function startupPost(body) {
  try {
    return await (await fetch("/api/startup", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json();
  } catch {
    return { ok: false, error: "NO LINK" };
  }
}


// --== PROGRAM MENU ==--
let procMenu = null, menuKill = false;
const MODE_TAGS = { eco: "ECO", low: "LOW" };

// -= ECO or LOW beside a program that Sysmon slowed down =-
const modeTag = (name) => { const m = lastStats?.procs?.modes?.[name]; return MODE_TAGS[m] ? ` <i class="mtag mtag-${m}">${MODE_TAGS[m]}</i>` : ""; };

// -= Right-click menu for one program in the pop-out list =-
function openProcMenu(e) {
  const row = e.target.closest("#d-procs [data-kill]");
  if (!row) return;
  e.preventDefault();
  hideTip();
  const name = row.dataset.kill, host = $("#detail"), r = host.getBoundingClientRect(), k = r.width / host.offsetWidth || 1;
  const mode = lastStats?.procs?.modes?.[name] || "normal";
  let menu = $("#pmenu");
  if (!menu) { menu = document.createElement("div"); menu.id = "pmenu"; host.appendChild(menu); }
  procMenu = name;
  menuKill = false;
  const item = (m, label, sub) => `<button data-mode="${m}"${mode === m ? ' class="on"' : ""}><span class="pm-l">${label}</span><small>${sub}</small></button>`;
  const follow = onlyProg === name ? `<button data-only=""><span class="pm-l">SHOW ALL PROGRAMS</span><small>GRAPHS GO BACK TO THE WHOLE PC</small></button>`
    : ONLY_KINDS.includes(detailKind?.[0]) ? `<button data-only="${esc(name)}"><span class="pm-l">SHOW ONLY THIS PROGRAM</span><small>GRAPHS FOLLOW JUST THIS ONE</small></button>` : "";
  menu.innerHTML = `<div class="pm-h">${esc(title(name))}</div>` + follow
    + item("eco", "EFFICIENCY MODE", "LOWEST PRIORITY, SAVES POWER")
    + item("low", "LOW PRIORITY", "GIVES WAY TO GAMES")
    + item("normal", "NORMAL", "AS WINDOWS STARTED IT")
    + `<button data-menu-kill class="kill"><span class="pm-l">END TASK // CLICK TWICE</span></button>`;
  menu.classList.add("on");
  const x = (e.clientX - r.left) / k, y = (e.clientY - r.top) / k;
  menu.style.left = `${Math.min(x, host.offsetWidth - menu.offsetWidth - 10)}px`;
  menu.style.top = `${Math.min(y, host.offsetHeight - menu.offsetHeight - 10)}px`;
}

// -= Hide the program menu =-
function closeProcMenu() {
  procMenu = null;
  $("#pmenu")?.classList.remove("on");
}

// -= Pick a mode or end the task from the menu =-
async function onProcMenu(e) {
  const b = e.target.closest("#pmenu button");
  e.stopPropagation();
  if (!b || !procMenu) return;
  if ("only" in b.dataset) return setOnly(b.dataset.only);
  const name = procMenu;
  if ("menuKill" in b.dataset) {
    if (!menuKill) { menuKill = true; b.innerHTML = `<span class="pm-l">END ${esc(prog(name))}? CLICK AGAIN</span>`; return; }
    closeProcMenu();
    return killProgram(name);
  }
  closeProcMenu();
  const mode = b.dataset.mode;
  try {
    const r = await (await fetch("/api/mode", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ name, mode }) })).json();
    if (r.ok && lastStats?.procs) lastStats.procs.modes = { ...(lastStats.procs.modes || {}), [name]: mode === "normal" ? undefined : mode };
    const done = { eco: "IN EFFICIENCY MODE", low: "ON LOW PRIORITY", normal: "BACK TO NORMAL" }[mode];
    toast(r.ok ? `${prog(name)} ${done}` : `COULD NOT CHANGE ${prog(name)}`, r.ok ? (mode === "normal" ? "" : "UNTIL IT CLOSES OR SYSMON RESTARTS") : r.error || "");
  } catch {
    toast(`COULD NOT CHANGE ${prog(name)}`, "NO LINK");
  }
  renderDetail();
}

// -= Bright line at the front of a graph that is drawing in =-
function scanHead(ctx, x, h, c) {
  ctx.save();
  ctx.strokeStyle = c;
  ctx.lineWidth = 2;
  ctx.shadowColor = c;
  ctx.shadowBlur = 14;
  ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
  ctx.restore();
}

// -= Scale labels at top, middle and bottom =-
function axis(ctx, w, h, top, fmt, floor = false) {
  ctx.font = canvasFont(18);
  ctx.textAlign = "left";
  ctx.fillStyle = color("--dim");
  ctx.strokeStyle = tint("--glow-rgb", 0.18);
  ctx.setLineDash([4, 6]);
  for (const f of [1, 0.5]) {
    const y = h - 3 - f * (h - 8);
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    ctx.textBaseline = "top";
    ctx.fillText(fmt(top * f), 6, y + 4);
  }
  if (floor) { ctx.textBaseline = "bottom"; ctx.fillText(fmt(0), 6, h - 6); }
  ctx.setLineDash([]);
}


// --== INPUT ==--

// -= Panel clicks open details =-
function onPanelClick(e) {
  if (e.target.closest(".p-proc")) return;
  const disk = e.target.closest(".disk");
  if (disk) return openDetail("disk", $(".k", disk).textContent.trim().slice(0, 2));
  if (e.target.closest('#cpu .row[data-k="fan"], #gpu .row[data-k="fan"]')) return openDetail("fans");
  if (e.target.closest("#cpu")) return openDetail("cpu");
  if (e.target.closest("#gpu")) return openDetail("gpu");
  if (e.target.closest(".p-net")) return openDetail("net");
  if (e.target.closest(".p-ram")) return openDetail("ram");
  if (e.target.closest(".clock-side.obs")) return openDetail("obs");
  if (e.target.closest(".p-fps") && !e.target.closest("#fps-app, #fps-pick")) return openDetail("fps");
}


// --== START ==--

$("#screen").addEventListener("click", onPanelClick);
$("#detail").addEventListener("click", (e) => {
  if (e.target.closest("#d-specs")) {
    if (e.target.closest("#sp-copy")) return copySpecs();
    if (e.target.closest("#sp-close") || !e.target.closest(".sp-panel, .sp-box")) closeSpecs();
    return;
  }
  if (fanClick(e)) return;
  const all = e.target.closest("[data-fps-all]");
  if (all) { gamesName = all.dataset.fpsAll; gamesAt = 0; return openDetail("games"); }
  if (e.target.closest("#d-info")) return openSpecs();
  const rg = e.target.closest("[data-range]");
  if (rg) return cycleRange(rg.dataset.range);
  if (e.target.closest("#d-procs .bl, #d-procs .dc, #d-procs [data-bloat-open], #d-procs [data-startup-open], #d-procs [data-drive-test], #d-procs [data-drive-files]")) return onDetailProcClick(e);
  if (e.target.closest("input, label, button, .p-login, [data-ver], [data-game], [data-games-days], .w11-col, .fc-cards, .fc-card, .fc-box")) return;
  return e.target.closest("#d-procs") ? onDetailProcClick(e) : closeDetail();
});
$("#alert-btn").addEventListener("click", () => openDetail("alerts"));
$("#parsec-btn").addEventListener("click", () => openDetail("parsec"));
$("#d-grid").addEventListener("mousemove", (e) => {
  const cv = e.target.closest?.("canvas");
  const card = cv && detailSpec?.cards?.[[...$("#d-grid").children].indexOf(cv.parentElement.closest("#d-grid > *"))];
  if (!card?.key || card.map) return hoverAt(null);
  const r = cv.getBoundingClientRect();
  hoverAt(Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1));
});
$("#d-grid").addEventListener("mouseleave", () => hoverAt(null));
$("#d-grid").addEventListener("pointerdown", curveDrag);
for (const ev of ["pointermove", "pointerup", "pointercancel"]) addEventListener(ev, curveDrag);
$("#d-grid").addEventListener("click", (e) => {
  const sw = e.target.closest("[data-switch]");
  if (sw) return versionAct(sw.dataset.switch);
  const vr = detailKind?.[0] === "versions" && e.target.closest("[data-ver]");
  if (vr) return versionOpen(vr.dataset.ver);
  if (detailKind?.[0] === "readings" && e.target.closest(".p-foot")) return resetTally();
  if (detailKind?.[0] === "ranks") return ranksClick(e);
  if (detailKind?.[0] === "fans") return curveClick(e);
  if (detailKind?.[0] === "win11") return win11Click(e);
  if (detailKind?.[0] === "games") {
    const tab = e.target.closest("[data-games-days]"), row = e.target.closest("[data-game]");
    if (tab) return gamesGo(Number(tab.dataset.gamesDays));
    if (row) return gamesGo(null, row.dataset.game);
    if (gamesName && e.target.closest(".p-foot")) return gamesGo(null, null);
  }
  const b = e.target.closest("[data-act]");
  if (b) parsecAct(b.dataset.act);
});
$("#ver").addEventListener("click", () => openDetail("versions"));
$("#d-only").addEventListener("click", (e) => {
  if (e.target.closest("[data-only-clear]")) return setOnly(null);
  if (procMenu) return;
  openOnlyMenu();
});
$("#alert").addEventListener("click", () => openDetail("alerts"));
$("#d-procs").addEventListener("mouseover", (e) => { detailHover = e.target.closest("[data-kill]")?.dataset.kill || null; });
$("#d-procs").addEventListener("mouseleave", () => { detailHover = null; procsIn = false; hideTip(); });
$("#d-procs").addEventListener("contextmenu", openProcMenu);
$("#detail").addEventListener("click", (e) => { if (e.target.closest("#pmenu")) onProcMenu(e); else if (procMenu) { e.stopPropagation(); closeProcMenu(); } }, true);
$("#detail").addEventListener("wheel", () => { if (procMenu) closeProcMenu(); }, { passive: true });
addEventListener("keydown", (e) => { if (procMenu && e.key === "Escape") { e.stopImmediatePropagation(); e.preventDefault(); closeProcMenu(); } }, true);
$("#d-procs").addEventListener("mouseover", (e) => {
  const row = e.target.closest("[data-kill]");
  if (!row) return hideTip();
  if (tipFor === row.dataset.kill) return;
  tipFor = row.dataset.kill;
  clearTimeout(tipTimer);
  if (cfg.hover_card === false) return;
  tipTimer = setTimeout(() => showTip(row, tipFor), cfg.hover_ms ?? 250);
});

$(".p-proc").addEventListener("mouseover", (e) => {
  const name = e.target.closest("[data-name]")?.dataset.name;
  if (!name) return hideTip();
  if (tipFor === name) return;
  tipFor = name;
  clearTimeout(tipTimer);
  if (cfg.hover_card === false) return;
  tipTimer = setTimeout(() => showTip(null, name, true), cfg.hover_ms ?? 250);
});
$(".p-proc").addEventListener("mouseleave", hideTip);

// -= Filter box: narrow the list as you type =-
function setFind(text) {
  procFind = text;
  procsOrder = [];
  hideTip();
  if (lastProcSpec) renderDetailProcs(lastProcSpec);
  const rows = $("#d-procs .rows");
  if (rows) rows.scrollTop = 0;
}
$("#d-procs").addEventListener("input", (e) => { if (e.target.id === "d-find") setFind(e.target.value); });

// -= Hover card: what a program is, where it lives, what it is made of =-
let tipFor = null, tipTimer, tipCache = {};
const esc = (t) => String(t ?? "").replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;" })[c]);
const ago = (t) => { const s = Math.max(0, Date.now() / 1000 - t); return s < 3600 ? `${Math.floor(s / 60)} M AGO` : s < 86400 ? `${Math.floor(s / 3600)} H ${Math.floor((s % 3600) / 60)} M AGO` : `${Math.floor(s / 86400)} D ${Math.floor((s % 86400) / 3600)} H AGO`; };

function hideTip() {
  clearTimeout(tipTimer);
  tipFor = null;
  document.querySelectorAll(".tipcard.on").forEach((el) => el.classList.remove("on"));
}

async function showTip(row, name, main = false) {
  let hit = tipCache[name];
  if (!hit || Date.now() - hit.t > 15000) {
    try { hit = tipCache[name] = { t: Date.now(), d: await (await fetch(`/api/info?name=${encodeURIComponent(name)}`)).json() }; } catch { return; }
  }
  if (tipFor !== name) return;
  row = main ? [...document.querySelectorAll(".p-proc [data-name]")].find((el) => el.dataset.name === name) : [...document.querySelectorAll("#d-procs [data-kill]")].find((el) => el.dataset.kill === name);
  if (!row) return;
  const d = hit.d, kv = (k, v) => (v ? `<div class="kv"><span>${k}</span><b>${esc(v)}</b></div>` : "");
  const path = d.path || "", cut = path.lastIndexOf("\\");
  const parts = (d.parts || []).map(([n, c]) => `${n}${c > 1 ? ` x${c}` : ""}`).join(", ");
  const svcs = (d.services || []).map((x) => `<div class="svc"><b>${esc(x.display)}</b> <em>${esc(x.name)}</em>${x.note ? `<p>${esc(x.note)}</p>` : ""}</div>`).join("") + (d.more ? `<div class="svc"><em>+${d.more} MORE</em></div>` : "");
  const icon = cfg.icons === false || name.startsWith("svc:") ? "" : `<img alt="" src="/api/icon?name=${encodeURIComponent(name)}">`;
  const html = `<h3>${icon}<span>&gt; ${esc(title(name))}</span></h3>` + (d.gone ? `<div class="kv"><span>STATUS</span><b>NO LONGER RUNNING</b></div>` :
    kv("FILE", d.file || (cut >= 0 ? path.slice(cut + 1) : name.startsWith("svc:") ? "svchost.exe" : name)) + kv("PRODUCT", d.productname) + kv("COMPANY", d.companyname) + kv("VERSION", d.fileversion) +
    kv("FOLDER", d.folder || (cut >= 0 ? path.slice(0, cut) : "")) + kv("KIND", d.kind) + kv("RUNS AS", d.user) + kv("STARTED", d.started ? ago(d.started) : "") +
    kv("PROCESSES", `${d.count}${parts && (d.parts.length > 1 || d.parts[0][0] !== name) ? ` // ${parts}` : ""}`) + kv("KILL", d.locked ? `LOCKED // ${d.lock || "WINDOWS NEEDS IT"}` : "CLICK TWICE") + svcs);
  const id = main ? "p-tip" : "d-tip";
  let tip = $(`#${id}`);
  if (!tip) { tip = document.createElement("div"); tip.id = id; tip.className = "tipcard"; (main ? $("#screen") : $("#d-procs").parentElement).appendChild(tip); }
  tip.innerHTML = html;
  const img = $("h3 img", tip);
  if (img) { img.onload = () => img.classList.add("on"); img.onerror = () => img.remove(); }
  const host = tip.parentElement.getBoundingClientRect(), r = row.getBoundingClientRect(), k = host.height / tip.parentElement.offsetHeight || 1;
  tip.classList.add("on");
  const top = (r.top - host.top) / k - 10, max = tip.parentElement.offsetHeight - tip.offsetHeight - (main ? 28 : 0);
  tip.style.top = `${Math.max(0, Math.min(top, max))}px`;
  if (main) tip.style.left = `${($(".p-proc").getBoundingClientRect().right - host.left) / k + 14}px`;
}
$("#d-procs").addEventListener("mouseenter", () => { procsIn = true; });
