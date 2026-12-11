// --== VARIABLES ==--

let detailKind = null;
let sensorCache = {};
let sensorTime = 0;

const MB = 1048576;
const DETAIL = {
  cpu: (s) => ({
    title: `> CPU :: ${(s.cpu?.name || "-").toUpperCase()}`,
    sensors: "cpu",
    cards: [
      { k: "LOAD", key: "cpu.load", max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "TEMPERATURE", key: "cpu.temp", max: 100, fmt: (v) => `${fix(v)}°C`, c: "--warn" },
      { k: "CLOCK", key: "cpu.clock", fmt: (v) => `${fix(v)} MHz`, c: "--ok" },
      { k: "POWER", key: "cpu.power", fmt: (v) => `${fix(v, 1)} W`, c: "--up" },
    ],
  }),
  gpu: (s) => ({
    title: `> GPU :: ${(s.gpu?.name || "-").toUpperCase()}`,
    sensors: "gpu",
    cards: [
      { k: "LOAD", key: "gpu.load", max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "TEMPERATURE", key: "gpu.temp", max: 100, fmt: (v) => `${fix(v)}°C`, c: "--warn" },
      { k: "CLOCK", key: "gpu.clock", fmt: (v) => `${fix(v)} MHz`, c: "--ok" },
      { k: "POWER", key: "gpu.power", fmt: (v) => `${fix(v, 1)} W`, c: "--up" },
    ],
  }),
  net: (s) => ({
    title: `> NET :: ${(s.net?.name || "-").toUpperCase()}  ${s.net?.ip || ""}`,
    sensors: null,
    cards: [
      { k: "DOWNLOAD", key: "net.down", fmt: (v) => rate(v).join(" "), c: "--ok" },
      { k: "UPLOAD", key: "net.up", fmt: (v) => rate(v).join(" "), c: "--up" },
      ...(s.net?.ping || []).map((p) => ({ k: `PING ${p.name}`, key: `ping.${p.name}`, fmt: (v) => (v == null ? "LOST" : `${fix(v)} ms`), c: "--warn" })),
    ],
  }),
  disk: (s, arg) => ({
    title: `> DRIVE :: ${arg}`,
    sensors: null,
    cards: [
      { k: "ACTIVE TIME", key: `disk.${arg}.act`, max: 100, fmt: (v) => `${fix(v)}%`, c: "--text" },
      { k: "READ", key: `disk.${arg}.read`, fmt: (v) => rate(v).join(" "), c: "--ok" },
      { k: "WRITE", key: `disk.${arg}.write`, fmt: (v) => rate(v).join(" "), c: "--up" },
      { k: "USED SPACE", key: null, fmt: () => {
        const d = (s.disks || []).find((x) => x.mount.slice(0, 2) === arg);
        return d ? `${fix(d.pct)}%  ${bytes(d.used)} / ${bytes(d.total)}` : "-";
      }, c: "--text" },
    ],
  }),
};


// --== OPEN / CLOSE ==--

// -= Is the detail view open =-
const detailOpen = () => !!detailKind;

// -= Open detail for a panel =-
function openDetail(kind, arg = null) {
  detailKind = [kind, arg];
  $("#detail").classList.add("open");
  $("#d-grid").innerHTML = "";
  sensorTime = 0;
  renderDetail();
}

// -= Close detail =-
function closeDetail() {
  detailKind = null;
  $("#detail").classList.remove("open");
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

// -= Min and max of a series =-
function range(list) {
  const vals = (list || []).filter((v) => v != null);
  return vals.length ? [Math.min(...vals), Math.max(...vals)] : [null, null];
}

// -= Draw the open detail view =-
async function renderDetail() {
  if (!detailKind || !lastStats) return;
  const [kind, arg] = detailKind;
  const spec = DETAIL[kind](lastStats, arg);
  $("#d-title").textContent = spec.title;

  const box = $("#d-grid");
  if (box.children.length !== spec.cards.length) {
    box.innerHTML = spec.cards.map(() => `<div class="d-card"><div class="d-top"><span class="k"></span><span class="d-mm"></span><span class="d-now"></span></div><div class="graph-wrap"><canvas></canvas></div></div>`).join("");
  }
  spec.cards.forEach((card, i) => {
    const el = box.children[i];
    const data = card.key ? long[card.key] || [] : [];
    const [lo, hi] = range(data);
    $(".k", el).textContent = card.k;
    $(".d-now", el).textContent = card.fmt(card.key ? data[data.length - 1] : null);
    $(".d-mm", el).textContent = card.key && hi != null ? `MIN ${card.fmt(lo)} // MAX ${card.fmt(hi)} // 10 MIN` : "";
    const cv = $("canvas", el), ctx = fitCanvas(cv);
    ctx.clearRect(0, 0, cv.width, cv.height);
    grid(ctx, cv.width, cv.height, 24);
    if (card.key) {
      const top = card.max || Math.max(1, (hi || 0) * 1.15);
      series(ctx, cv.width, cv.height, data, top, color(card.c), "rgba(176, 224, 255, 0.06)", LONG);
      axis(ctx, cv.width, cv.height, top, card.fmt);
      peakLabel(ctx, cv.width, cv.height, data, top, card.fmt, color(card.c), LONG, 20);
    }
  });

  const sens = $("#d-sens");
  if (spec.sensors) {
    await loadSensors();
    const rows = sensorCache[spec.sensors] || [];
    sens.innerHTML = rows.map(([g, n, v]) => `<div><span>${g.toUpperCase()}</span><span>${n}</span><span>${v ?? "-"}</span></div>`).join("");
  } else {
    sens.innerHTML = "";
  }
}


// -= Scale labels at top, middle and bottom =-
function axis(ctx, w, h, top, fmt) {
  ctx.font = canvasFont(18);
  ctx.textAlign = "left";
  ctx.fillStyle = color("--dim");
  ctx.strokeStyle = "rgba(176, 224, 255, 0.18)";
  ctx.setLineDash([4, 6]);
  for (const f of [1, 0.5]) {
    const y = h - 3 - f * (h - 8);
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    ctx.textBaseline = "top";
    ctx.fillText(fmt(top * f), 6, y + 4);
  }
  ctx.setLineDash([]);
}


// --== INPUT ==--

// -= Panel clicks open details =-
function onPanelClick(e) {
  if (e.target.closest(".p-proc")) return;
  const disk = e.target.closest(".disk");
  if (disk) return openDetail("disk", $(".k", disk).textContent.trim().slice(0, 2));
  if (e.target.closest("#cpu")) return openDetail("cpu");
  if (e.target.closest("#gpu")) return openDetail("gpu");
  if (e.target.closest(".p-net")) return openDetail("net");
}


// --== START ==--

$("#screen").addEventListener("click", onPanelClick);
$("#detail").addEventListener("click", closeDetail);
