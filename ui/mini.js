// --== VARIABLES ==--

const $ = (sel) => document.querySelector(sel);
let cfg = { refresh_ms: 1000, temp_warn: { cpu: 70, gpu: 75 }, temp_hot: { cpu: 85, gpu: 85 } };
const fix = (v, d = 0) => (v == null || isNaN(v) ? "--" : Number(v).toFixed(d));


// --== RENDER ==--

// -= Set text only when it changed =-
function put(id, text, cls = "") {
  const el = $(id);
  if (el.textContent !== text) el.textContent = text;
  const want = el.classList.contains("t") ? `t ${cls}`.trim() : cls;
  if (el.className !== want) el.className = want;
}

// -= Warm colour for a temperature =-
const heat = (part, v) => (v == null ? "" : v >= (cfg.temp_hot?.[part] ?? 85) ? "hot" : v >= (cfg.temp_warn?.[part] ?? 75) ? "warn" : "");

// -= The one line of readings =-
function render(s) {
  const fps = s.fps?.status === "on" ? s.fps.fps : null;
  put("#m-fps", fps == null ? "--" : fix(fps));
  put("#m-cpu", `${fix(s.cpu?.load)}%`);
  put("#m-cpu-t", `${fix(s.cpu?.temp)}°`, heat("cpu", s.cpu?.temp));
  put("#m-gpu", s.gpu ? `${fix(s.gpu.load)}%` : "--");
  put("#m-gpu-t", s.gpu ? `${fix(s.gpu.temp)}°` : "--", heat("gpu", s.gpu?.temp));
  put("#m-ram", `${fix(s.ram?.load)}%`);
  const pings = s.net?.ping || [], p = pings.find((x) => x.name !== "ROUTER") || pings[0];
  put("#m-ping", !p ? "--" : p.ms == null ? "LOST" : `${fix(p.ms, p.ms < 10 ? 1 : 0)} ms`, p && p.ms == null ? "hot" : "");
}


// --== LOOP ==--

// -= Read the latest snapshot =-
async function poll() {
  try {
    const s = await (await fetch("/api/stats", { cache: "no-store" })).json();
    if (s?.ok) render(s);
  } catch {}
  setTimeout(poll, Math.max(500, cfg.refresh_ms));
}

// -= Back to the full Sysmon window =-
function openFull() {
  fetch("/api/mini", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ on: false }) }).catch(() => {});
}


// --== START ==--

addEventListener("dblclick", openFull);
addEventListener("keydown", (e) => { if (e.key === "Escape" || e.key === "Enter") openFull(); });
fetch("/api/config").then((r) => r.json()).then((c) => {
  cfg = { ...cfg, ...c };
  document.documentElement.dataset.theme = cfg.theme === "custom" ? "blue" : cfg.theme || "blue";
  const main = cfg.theme_main, root = document.documentElement;
  if (cfg.theme === "custom" && /^#[0-9a-f]{6}$/i.test(main || "")) {
    const mix = { "--text": 100, "--bright": 100, "--muted": 60, "--frame-hi": 35, "--panel": 8 };
    for (const [v, pct] of Object.entries(mix)) root.style.setProperty(v, `color-mix(in srgb, ${main} ${pct}%, black)`);
  }
}).catch(() => {}).finally(poll);
