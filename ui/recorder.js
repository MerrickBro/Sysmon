// --== RECORDER ==--

const recorder = document.createElement("dialog");
recorder.id = "recorder";
recorder.setAttribute("aria-label", "Incident recorder");
document.body.append(recorder);
recorder.innerHTML = '<header>&gt; RECORDER <button id="r-close">[ ESC ]</button></header><nav></nav><div id="r-view"></div>';
const recView = $("#r-view");
let recPage = 0, recTimer, recGeneration = 0;
const recTime = (t) => new Date(t * 1000).toLocaleString();
const recValue = (v, unit = "") => Number.isFinite(v) ? fix(v, 1) + unit : "--";
const recCard = (key, value) => `<article>${esc(key)}<b>${esc(value ?? "--")}</b></article>`;
const recFetch = async (url) => {
  const result = await fetch(url, { cache: "no-store" });
  if (!result.ok) throw Error("NO LINK");
  return result.json();
};

$("#r-close").onclick = () => recorder.close();
recorder.onclose = () => { clearTimeout(recTimer); recGeneration++; recView.replaceChildren(); };
recorder.onkeydown = (e) => e.stopPropagation();
function openRecorder() {
  if (cfg.phone) return;
  recorder.showModal();
  recShow(0);
}

async function recShow(page, id = 0, range = "10m") {
  clearTimeout(recTimer);
  const gen = ++recGeneration;
  recPage = page;
  $("#recorder nav").innerHTML = ["INCIDENTS", "HISTORY", "PERFORMANCE", "LAYOUT"].map((v, i) =>
    `<button class="${i === page ? "selected" : ""}" data-page="${i}">${v}</button>`).join("");
  $("#recorder nav").onclick = e => { if (e.target.dataset.page) recShow(+e.target.dataset.page); };
  recView.textContent = "READING...";
  try {
    if (page === 3) return editLayout();
    if (page === 2) return await recPerformance(gen);
    if (page === 1) {
      const h = await recFetch("/api/history?range=" + range);
      if (gen !== recGeneration) return;
      recView.innerHTML = '<div class="r-line">' + ["10m","30m","1h","6h","12h","24h","7d"].map(k =>
        `<button data-span="${k}" class="${k === range ? "selected" : ""}">${k.toUpperCase()}</button>`).join("") + "</div>";
      recView.querySelectorAll("[data-span]").forEach(b => b.onclick = () => recShow(1, 0, b.dataset.span));
      const rows = Array.from({length:h.n}, (_,i) => {
        const read = key => h.series[key]?.[i];
        return {time:h.end - (h.n-i)*h.step, cpu:read("cpu.load"), gpu:read("gpu.load"), ram:read("ram.load"), fps:read("fps"),
          cpuTemp:read("cpu.temp"), gpuTemp:read("gpu.temp"), cpuThrottle:read("cpu.throttle"), gpuThrottle:read("gpu.throttle")};
      });
      return recGraph(rows);
    }
    let data = await recFetch("/api/recorder?id=" + id);
    if (!id && data.clips.length) data = await recFetch("/api/recorder?id=" + data.clips[0].id);
    if (gen !== recGeneration) return;
    const clip = data.clips.find(c => c.id === id) || data.clips[0];
    recView.innerHTML = '<div class="r-line"><button id="r-refresh">REFRESH</button></div><p>15 SECONDS BEFORE AND AFTER EACH TRIGGER // LAST 20 IN MEMORY</p>';
    $("#r-refresh").onclick = () => recShow(0);
    if (!clip || !data.rows.length) return recView.append("WAITING FOR A 70 MS FRAME, FPS DROP OR THROTTLING");
    recView.firstChild.insertAdjacentHTML("afterbegin", '<select aria-label="Incident">' + data.clips.map(c =>
      `<option value="${c.id}" ${c.id === clip.id ? "selected" : ""}>${recTime(c.time)} // ${esc(c.reason)}</option>`).join("") + '</select><button id="r-export">EXPORT JSON</button><small id="r-status"></small>');
    recView.querySelector("select").onchange = e => recShow(0, +e.target.value);
    $("#r-export").onclick = async () => {
      const result = await sysPost("/api/export-incident", {id:clip.id});
      if (gen === recGeneration) $("#r-status").textContent = result.path || result.error;
    };
    if (Date.now()/1000 < clip.time + 15) $("#r-status").textContent = "CAPTURING // REFRESH FOR NEW SAMPLES";
    recGraph(data.rows, clip.time);
  } catch {
    if (gen === recGeneration) recView.textContent = "READING UNAVAILABLE // SELECT THE TAB TO RETRY";
  }
}

function recGraph(rows, trigger) {
  const fields = {cpu:"CPU %", gpu:"GPU %", ram:"RAM %", fps:"FPS", cpuTemp:"CPU °C", gpuTemp:"GPU °C"};
  if (trigger) fields.frame = "WORST FRAME MS";
  else Object.assign(fields, {cpuThrottle:"CPU THROTTLE % OF SAMPLES", gpuThrottle:"GPU THROTTLE % OF SAMPLES"});
  const initial = trigger ? "fps" : "cpu";
  recView.insertAdjacentHTML("beforeend", `<div class="r-line"><select aria-label="Metric" id="r-field">${Object.entries(fields).map(([k,v]) =>
    `<option value="${k}" ${k === initial ? "selected" : ""}>${v}</option>`).join("")}</select><span id="r-at"></span></div>
    <canvas width="1500" height="320"></canvas><input id="r-seek" aria-label="Sample" type="range" min="0" max="${rows.length-1}">
    <div class="r-line"><button id="r-play">PLAY</button><small>DRAG TO INSPECT // GAPS ARE MISSING READINGS</small></div><div class="r-grid"></div>`);
  const cv = recView.querySelector("canvas"), ctx = cv.getContext("2d"), seek = $("#r-seek"), play = $("#r-play");
  const at = trigger ? rows.findIndex(r => r.time >= trigger - .001) : -1;
  seek.value = at >= 0 ? at : rows.length-1;
  function draw() {
    const key = $("#r-field").value, index = +seek.value, row = rows[index];
    const max = Math.max(1, ...rows.map(r => r[key] || 0)), x = i => 8 + i * 1484 / Math.max(1, rows.length-1);
    ctx.clearRect(0,0,1500,320);
    const line = (x1,y1,x2,y2,c) => { ctx.strokeStyle = color(c); ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x2,y2); ctx.stroke(); };
    ctx.lineWidth = 2;
    for (let i=0;i<=4;i++) line(0,10+i*75,1500,10+i*75,"--track");
    ctx.strokeStyle = color("--ok"); ctx.lineWidth = 3; ctx.beginPath();
    let connected = false;
    rows.forEach((r,i) => {
      if (r[key] == null) { connected = false; return; }
      const y = 310 - r[key]*300/max;
      if (connected) ctx.lineTo(x(i),y);
      else { ctx.moveTo(x(i),y); ctx.lineTo(x(i)+1,y); }
      connected = true;
    });
    ctx.stroke();
    if (at >= 0) line(x(at),0,x(at),320,"--hot");
    line(x(index),0,x(index),320,"--text");
    $("#r-at").textContent = recTime(row.time) + " // " + recValue(row[key]) + " // PEAK " + recValue(Math.max(...rows.map(r=>r[key] ?? -Infinity)));
    recView.querySelector(".r-grid").innerHTML = Object.entries(fields).map(([k,v]) => recCard(v,recValue(row[k]))).join("") +
      (trigger ? recCard("APP",row.app) + recCard("TOP CPU",row.topCpu) + recCard("RAM RISER",row.rising) + recCard("THROTTLING",row.throttle || "NONE") : "");
  }
  const scrub = e => { const b = cv.getBoundingClientRect(); seek.value = Math.round((e.clientX-b.left)/b.width*(rows.length-1)); draw(); };
  cv.onpointerdown = e => { cv.setPointerCapture(e.pointerId); scrub(e); };
  cv.onpointermove = e => { if (cv.hasPointerCapture(e.pointerId)) scrub(e); };
  seek.oninput = $("#r-field").onchange = draw;
  play.onclick = () => {
    if (play.textContent === "PAUSE") { clearTimeout(recTimer); play.textContent = "PLAY"; return; }
    if (+seek.value === rows.length-1) seek.value = 0;
    play.textContent = "PAUSE";
    function step() {
      draw();
      if (+seek.value >= rows.length-1) { play.textContent = "PLAY"; return; }
      recTimer = setTimeout(() => { seek.stepUp(); step(); }, 100);
    }
    step();
  };
  draw();
}

async function recPerformance(gen) {
  const [data, frames] = await Promise.all([recFetch("/api/recorder"), recFetch("/api/frames")]);
  if (gen !== recGeneration) return;
  const s = lastStats || {}, own = s.self || {}, g = s.gpu || {}, c = s.cpu || {}, p = s.procs || {};
  const cpu = Math.max(c.load ?? 0, ...(c.threads || [])), gpu = g.load;
  const bound = !s.fps?.fps || gpu == null ? "NO DATA" : gpu >= 95 && cpu >= 95 ? "BOTH BUSY" :
    gpu >= 95 ? "LIKELY GPU" : cpu >= 95 && gpu < 85 ? "POSSIBLE CPU" : "UNCLEAR";
  const estimate = c.power != null && g.power != null ? c.power + g.power + 40 : null;
  const sensors = [["CPU TEMP",c.temp],["GPU TEMP",g.temp],["CPU POWER",c.power],["GPU POWER",g.power],["CPU FAN",c.fan],["GPU FAN",g.fan]].filter(a=>a[1]==null);
  const cards = [
    ["SYSMON CPU",recValue(own.cpu,"%")],["SYSMON RAM",recValue(own.mem/1048576," MiB")],
    ["SCAN AVG",recValue(own.ms," MS")],["BOTTLENECK HINT",bound],
    ["SYSTEM EST. / CPU + GPU + 40 W",recValue(estimate," W")],
    ["VRAM USED / TOTAL",recValue(g.vram_used,"") + " / " + recValue(g.vram_total," MiB")],
    ["PROCESS VRAM / ALL ADAPTERS",recValue(g.processMiB," MiB")],
    ["UNAVAILABLE",sensors.map(a=>a[0]).join(", ") || "NONE"]
  ];
  const pct = frames.percentiles || [], labels = ["P50","P90","P95","P99","P99.9"];
  const bars = pct.map((n,i) => `<div>${labels[i]} <meter min="0" max="${Math.max(...pct,1)}" value="${n}"></meter> ${recValue(n," MS")}</div>`).join("");
  const growing = (p.growers || []).map(v => recCard(v.name, "+" + recValue(v.per_h/1048576," MiB/H"))).join("");
  const costs = Object.entries(data.costs).map(([k,v]) => `<tr><td>${esc(k.toUpperCase())}</td>${v.map(n=>`<td>${fix(n,2)}</td>`).join("")}</tr>`).join("");
  recView.innerHTML = `<div class="r-grid">${cards.map(pair=>recCard(...pair)).join("")}</div>
    <div class="r-grid"><article>COLLECTOR MS // LAST 120 SCANS<table><tr><td>PART</td><td>AVG</td><td>P95</td><td>MAX</td></tr>${costs}</table></article>
    <article>FRAME TIME // ${esc(frames.app || "--")}<p>${bars || "WAITING FOR FRAMES"}</p>
    1% LOW ${recValue(frames.low1)} // 0.1% LOW ${recValue(frames.low01)}
    <p>POSSIBLE MEMORY LEAKS // ${esc(p.growers_mins || 0)} MIN</p>${growing || "NO STEADY GROWTH DETECTED"}</article></div>
    <small>BOTTLENECK HINT USES PEAK THREAD AND GPU LOAD. POWER ASSUMES 40 W FOR OTHER PARTS. PROCESS MEMORY CAN COUNT SHARED ALLOCATIONS MORE THAN ONCE.</small>`;
  recTimer = setTimeout(() => recPerformance(gen).catch(() => {
    if (gen === recGeneration) recView.textContent = "NO LINK // SELECT PERFORMANCE TO RETRY";
  }), 2000);
}

// --== PANEL LAYOUT ==--

function layoutRows(on, layout) {
  return [0,1,2].map(n => on.filter(k => PANELS[k][2] === n).sort((a,b) => (layout[a]?.[0] ?? 8) - (layout[b]?.[0] ?? 8))).filter(r=>r.length);
}

window.applyPanelLayout = (layout,on) => {
  const screen = $("#screen");
  screen.classList.toggle("arranged", !!layout);
  screen.style.gridTemplateColumns = layout ? "repeat(24,minmax(0,1fr))" : "";
  for (const [,selector] of Object.values(PANELS)) $(selector).style.gridArea = "";
  if (!layout) return;
  screen.style.gridTemplateAreas = "none";
  layoutRows(on,layout).forEach((row,i) => {
    const weights = row.map(k=>layout[k]?.[1] || 6), sum = weights.reduce((a,b)=>a+b,0);
    let start = 1, used = 0;
    const minimum = row.map(k => k === "procs" ? 4 : ["cpu","gpu"].includes(k) ? 8 : row.length === 2 ? 9 : 7);
    const extra = 24 - minimum.reduce((a,b)=>a+b,0);
    let base = 1;
    row.forEach((k,j) => {
      used += weights[j]; base += minimum[j];
      const end = base + Math.round(extra * used / sum);
      $(PANELS[k][1]).style.gridArea = `${i+2} / ${start} / ${i+3} / ${end}`;
      start = end;
    });
  });
};

function editLayout() {
  const profile = lastStats?.layoutProfile;
  if (profile == null) return recView.textContent = "WAITING FOR FIRST READING";
  const on = Object.keys(PANELS).filter(k => !cfg.panels || cfg.panels.includes(k));
  const layout = JSON.parse(JSON.stringify(cfg.panel_layouts?.[profile] || {}));
  let dragged;
  const name = ["MINIMAL","LOW","LIGHT","BALANCED","HIGH","MAXIMUM"][profile] || "CUSTOM";
  const rows = layoutRows(on,layout);
  function paint() {
    recView.innerHTML = `<p>${name} // DRAG WITHIN A ROW TO REORDER. SLIDERS ADJUST RELATIVE WIDTH. DESKTOP ONLY.</p>` +
      rows.map(row => '<div class="r-row">' + row.map((k,j) => {
        layout[k] = [j,layout[k]?.[1] ?? (k === "procs" ? 2 : 6)];
        return `<article draggable="true" data-panel="${k}" style="flex:${layout[k][1]} 1 12%"><b>${k.toUpperCase()}</b>
          <input aria-label="${k} width" type="range" min="1" max="12" value="${layout[k][1]}">
          <button aria-label="Move ${k} left" ${j ? "" : "disabled"}>←</button>
          <button aria-label="Move ${k} right" ${j === row.length-1 ? "disabled" : ""}>→</button></article>`;
      }).join("") + "</div>").join("") + '<div class="r-line"><button id="r-save">SAVE LAYOUT</button><button id="r-reset">RESTORE DEFAULT</button><span id="r-result"></span></div>';
    for (const card of recView.querySelectorAll("article")) {
      const k = card.dataset.panel, row = rows.find(r=>r.includes(k)), j = row.indexOf(k);
      const swap = other => {
        if (!row.includes(other) || other === k) return;
        row[row.indexOf(other)] = k; row[j] = other; paint();
      };
      card.ondragstart = e => { dragged = k; e.dataTransfer.setData("text/plain",k); };
      card.ondragover = e => e.preventDefault();
      card.ondrop = e => { e.preventDefault(); swap(dragged); };
      card.querySelector("input").oninput = e => { layout[k][1] = +e.target.value; card.style.flexGrow = e.target.value; };
      card.querySelector("input").onpointerdown = () => card.draggable = false;
      card.onpointerup = () => card.draggable = true;
      card.querySelectorAll("button").forEach((b,i) => b.onclick = () => swap(row[j+(i?1:-1)]));
    }
    $("#r-save").onclick = () => save(false);
    $("#r-reset").onclick = () => save(true);
  }
  async function save(reset) {
    const result = $("#r-result"), next = {...cfg.panel_layouts};
    if (reset) delete next[profile]; else next[profile] = layout;
    const response = await sysPost("/api/settings",{panel_layouts:next});
    if (!response.ok) { result.textContent = response.error || "SAVE FAILED"; return; }
    cfg.panel_layouts = JSON.parse(JSON.stringify(next));
    applyPanels();
    if (recorder.open && recPage === 3) { editLayout(); $("#r-result").textContent = "SAVED"; }
  }
  paint();
}

setInterval(() => {
  if (!document.hidden && sampleTick && performance.now() - sampleTick > Math.max(5000,cfg.refresh_ms*2.5)) {
    $("#link").textContent = "[ STALE STATS ]";
    $("#link").classList.add("off");
  }
},1000);
