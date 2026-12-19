// --== VARIABLES ==--

let settingsData = null;
let settingsTab = 0;
let PROFILE_KEYS = [], PROFILES = [];
const SLIDERS = [
  ["refresh_ms", "SCAN SPEED", 250, 5000, 250, true, (v) => `${v} MS`],
  ["anim_fps", "ANIMATION FPS", 0, 60, 5, false, (v) => (v ? `${v} FPS` : "OFF")],
  ["fps_ms", "FPS COUNTER SPEED", 50, 2000, 25, true, (v) => `${v} MS`],
  ["visuals", "VISUALS", 0, 27, 1, false, (v, mixed) => `${v} OF ${SLIDERS[3][3]}${mixed ? " // MIXED" : ""}`],
];
let customValues = null;
const TAB_ICONS = { PROFILE: "person", DISPLAY: "screen", LAYOUT: "window", SPEED: "gauge", MOTION: "wave", PROGRAMS: "window", TEMPERATURES: "thermo", ALERTS: "alert", SOURCES: "plug", LABELS: "tag" };
const ROW_HEADS = { alert_offline: "THINGS THAT HAPPEN", alert_toasts: "WHEN AN ALERT FIRES", overlay: "IN-GAME OVERLAY", phone_view: "ON YOUR PHONE" };
const ROW_NOTES = { alert_fan: "PUBLIC IP ASKS 1.1.1.1 EVERY 10 MIN AND NEVER LOGS OR POSTS THE ADDRESS // NEW PROGRAM NEEDS ADMIN", alert_discord: "DISCORD ONLY GETS THE ALERT LINE, LIKE GPU THROTTLE // 80°C // GAME", overlay_items: "WORKS IN BORDERLESS AND WINDOWED GAMES. GAMES IN EXCLUSIVE FULLSCREEN DRAW OVER IT. IT NEVER TAKES CLICKS OR FOCUS." };
const PANEL_NAMES = [["clock", "CLOCK"], ["fps", "FPS"], ["procs", "PROCS"], ["cpu", "CPU"], ["gpu", "GPU"], ["ram", "RAM"], ["net", "NET"], ["storage", "STORAGE"]];
const LAYOUT_PRESETS = [["EVERYTHING", PANEL_NAMES.map(([k]) => k)], ["GAMING", ["fps", "cpu", "gpu", "ram", "net"]], ["STREAMING", ["clock", "fps", "cpu", "gpu", "net"]], ["ESSENTIALS", ["cpu", "gpu", "ram"]]];
const TICK_ROWS = { panels: PANEL_NAMES, overlay_items: [["fps", "FPS"], ["cpu", "CPU"], ["gpu", "GPU"], ["ram", "RAM"], ["ping", "PING"]] };
const PRIVACY = "NO TRACKING. NO ACCOUNT. ONLINE ONLY FOR UPDATES, YOUR PINGS, PARSEC FRIENDS AND A DISCORD LINK YOU ADD.";
const SETTINGS = [
  ["PROFILE", [
    ["auto_profile", "AUTO PROFILE", "bool"],
    ["auto_profile_to", "DROPS TO", "choice", [["minimal", "MINIMAL"], ["low", "LOW"], ["light", "LIGHT"]]],
    ["auto_profile_on", "WHEN", "choice", [["both", "GAME OR CPU THROTTLE"], ["game", "GAME RUNNING"], ["throttle", "CPU THROTTLING"]]],
  ]],
  ["DISPLAY", [
    ["monitor", "MONITOR", "monitor"],
    ["theme", "COLOR THEME", "choice", [["blue", "BLUE"], ["amber", "AMBER"], ["green", "GREEN"], ["white", "WHITE"], ["red", "RED"], ["purple", "PURPLE"], ["pink", "PINK"], ["cyan", "CYAN"], ["custom", "CUSTOM"]]],
    ["theme_main", "CUSTOM: MAIN COLOR", "color"],
    ["theme_accent", "CUSTOM: ACCENT COLOR", "color"],
    ["fullscreen", "FULLSCREEN", "bool"],
    ["fill_window", "FILL THE WHOLE WINDOW (OFF = 16:9 WITH BARS)", "bool"],
    ["small_screen", "SMALL WINDOWS", "choice", [["scroll", "TWO PANELS A ROW, SCROLL"], ["shrink", "SHRINK TO FIT"]]],
    ["on_top", "ALWAYS ON TOP", "bool"],
    ["tray", "TRAY ICON ONLY", "bool"],
    ["tray_temps", "CPU AND GPU TEMPS AS TRAY NUMBERS", "bool"],
    ["sleep_hidden", "SLEEP WHILE COVERED OR MINIMIZED", "bool"],
    ["sleep_after_s", "SLEEP AFTER (S)", "num", 10, 600, 5],
    ["hotkey", "MOVE HOTKEY", "text"],
    ["profile_hotkey", "PROFILE HOTKEY", "text"],
    ["away_mode", "AWAY MODE: BIG CLOCK WHEN THE PC IS IDLE", "bool"],
    ["away_min", "AWAY MODE AFTER (MIN)", "num", 1, 120, 1],
    ["update_check", "CHECK GITHUB FOR NEW VERSIONS", "bool"],
    ["auto_update", "AUTO UPDATE (SYSMON.EXE ONLY)", "bool"],
    ["overlay", "IN-GAME OVERLAY", "bool"],
    ["overlay_show", "SHOW IT", "choice", [["game", "WHEN A GAME IS RUNNING"], ["hotkey", "ONLY WITH THE HOTKEY"]]],
    ["overlay_hotkey", "OVERLAY HOTKEY", "text"],
    ["overlay_corner", "CORNER", "choice", [["tl", "TOP LEFT"], ["tr", "TOP RIGHT"], ["bl", "BOTTOM LEFT"], ["br", "BOTTOM RIGHT"]]],
    ["overlay_size", "SIZE (%)", "num", 75, 150, 5],
    ["overlay_items", "WHAT IT SHOWS", "ticks"],
    ["phone_view", "PHONE VIEW OVER WI-FI", "bool"],
    ["phone_port", "PHONE VIEW PORT", "num", 1024, 65535, 1],
  ]],
  ["LAYOUT", [
    ["panels", "PANELS ON THE MAIN SCREEN", "ticks"],
  ]],
  ["SPEED", [
    ["net_every", "NETWORK EVERY N SCANS", "num", 1, 20, 1],
    ["storage_every", "DRIVES EVERY N SCANS", "num", 1, 20, 1],
    ["gpu_every", "GPU APPS EVERY N SCANS (1 = AUTO)", "num", 1, 20, 1],
    ["refresh_ms", "READINGS EVERY (MS)", "num", 250, 5000, 250],
    ["anim_fps", "ANIMATION FPS (0 = OFF)", "num", 0, 60, 5],
    ["fps_ms", "FPS COUNTER EVERY (MS)", "num", 50, 2000, 25],
    ["fps_source", "FPS COUNTER FOLLOWS", "choice", [["games", "GAMES FIRST"], ["focus", "LAST FOCUSED WINDOW"]]],
    ["fps_switch_s", "GAMES FIRST: SWITCH AFTER (S)", "num", 0, 30, 1],
    ["parsec_s", "PARSEC CHECK EVERY (S)", "num", 10, 600, 5],
    ["debug_log", "DEBUG LOG (VERBOSE)", "bool"],
    ["rest_unwatched", "SLOWER READINGS WHILE UNWATCHED", "bool"],
    ["rest_hidden", "SLOWER READINGS FOR HIDDEN PANELS", "bool"],
    ["memory_trace", "MEMORY TRACE (RESTART)", "bool"],
  ]],
  ["MOTION", [
    ["smoke", "SMOKE WHEN HOT OR FULL", "bool"],
    ["sparks", "SPARK ON 50% JUMPS", "bool"],
    ["roll_numbers", "ROLLING NUMBERS (CPU COST)", "bool"],
    ["breathe", "BREATHING BORDERS", "bool"],
    ["spring_gauges", "SPRINGY GAUGES", "bool"],
    ["peak_ticks", "PEAK MARK ON CPU / GPU DIALS", "bool"],
    ["dial_sweep", "DIALS SWEEP TO FULL ON START", "bool"],
    ["power_on", "PANELS POWER ON ONE BY ONE", "bool"],
    ["pop_open", "POP-OUTS OPEN AND CLOSE FROM A LINE", "bool"],
    ["draw_in", "POP-OUT GRAPHS DRAW IN", "bool"],
    ["key_flash", "FLASH THE LABEL ON A KEY PRESS", "bool"],
    ["theme_fade", "FADE BETWEEN COLOR THEMES", "bool"],
    ["typewriter", "TYPEWRITER NAMES", "bool"],
    ["haze", "HEAT HAZE", "bool"],
    ["packet_flow", "NET PACKET FLOW", "bool"],
    ["drive_leds", "DRIVE LIGHTS", "bool"],
    ["fan_spin", "FAN SPIN", "bool"],
    ["grid_drift", "BACKGROUND GRID DRIFT", "bool"],
    ["hologram", "PART HOLOGRAM BESIDE SPECS", "bool"],
    ["holo_heat", "HOLOGRAM COLOR FOLLOWS TEMPERATURE", "bool"],
    ["neon_bloom", "GLOW ON THE TIPS OF BUSY BARS AND DIALS", "bool"],
    ["liquid_ram", "LIQUID RAM TANK", "bool"],
    ["warp_stars", "WARP STARS BEHIND THE PANELS", "bool"],
    ["warp_style", "WARP STARS STYLE", "choice", [["soft", "SOFT STREAKS"], ["dust", "DRIFTING DUST"], ["edge", "EDGE WARP"]]],
    ["snow", "SNOW PILES ON THE PANELS, HOT ONES MELT IT", "bool"],
    ["snow_when", "SNOW FALLS", "choice", [["december", "IN DECEMBER"], ["always", "ALL YEAR"]]],
    ["tilt", "PANELS TILT TOWARD THE MOUSE", "bool"],
    ["crt_tube", "CRT TUBE GLASS (GPU COST)", "bool"],
    ["crt_strength", "CRT TUBE STRENGTH %", "num", 10, 100, 5],
  ]],
  ["PROGRAMS", [
    ["icons", "PROGRAM ICONS", "bool"],
    ["kind_symbols", "TYPE SYMBOLS IN LISTS", "bool"],
    ["group_helpers", "GROUP HELPERS UNDER THEIR APP", "bool"],
    ["split_services", "SPLIT HOST PROCESS INTO SERVICES", "bool"],
    ["service_min_mb", "SERVICE GETS OWN ROW FROM (MB)", "num", 1, 500, 1],
    ["hover_card", "HOVER CARD", "bool"],
    ["hover_ms", "HOVER CARD DELAY (MS)", "num", 0, 3000, 50],
    ["graph_style", "GRAPH STYLE", "choice", [["line", "LINE"], ["bars", "BARS"], ["blocks", "BLOCKS"]]],
    ["graph_scale", "USED / TOTAL GRAPHS", "choice", [["full", "0 TO MAX"], ["zoom", "ZOOMED RANGE"]]],
    ["detail_range", "POPOUT GRAPH RANGE", "choice", [["1m", "1 MIN"], ["10m", "10 MIN"], ["30m", "30 MIN"], ["1h", "1 H"], ["6h", "6 H"], ["12h", "12 H"], ["24h", "24 H"], ["7d", "7 DAYS"]]],
    ["show_specs", "SPECS BUTTON IN POP-OUTS", "bool"],
    ["frame_time", "FRAME TIME GRAPH IN FPS POP-OUT", "bool"],
    ["cores_card", "CORES CARD IN CPU POP-OUT", "bool"],
    ["game_history", "GAME HISTORY (G)", "bool"],
    ["batteries", "BATTERY LEVELS", "bool"],
    ["about_web", "WEB TEXT IN THE ? CARD", "bool"],
    ["rankings", "HARDWARE RANKINGS (K)", "bool"],
  ]],
  ["TEMPERATURES", [
    ["temp_warn.cpu", "CPU WARN °C", "num", 30, 110, 1],
    ["temp_hot.cpu", "CPU HOT °C", "num", 30, 110, 1],
    ["temp_warn.gpu", "GPU WARN °C", "num", 30, 110, 1],
    ["temp_hot.gpu", "GPU HOT °C", "num", 30, 110, 1],
  ]],
  ["ALERTS", [
    ["alerts.cpu_temp", "CPU TEMP °C", "num", 30, 110, 1],
    ["alerts.gpu_temp", "GPU TEMP °C", "num", 30, 110, 1],
    ["alerts.ram", "RAM LOAD %", "num", 10, 100, 1],
    ["alerts.commit", "COMMIT LIMIT % (0 = OFF)", "num", 0, 100, 1],
    ["alerts.disk_full", "DRIVE FULL %", "num", 10, 100, 1],
    ["alerts.ping_loss", "PING LOSS % (0 = OFF)", "num", 0, 100, 1],
    ["show_throttle", "THROTTLING WARNING", "bool"],
    ["show_frozen", "FROZEN APP WARNING", "bool"],
    ["alert_offline", "CONNECTION LOST", "bool"],
    ["alert_ip", "PUBLIC IP CHANGED", "bool"],
    ["alert_new_net", "NEW PROGRAM GOES ONLINE", "bool"],
    ["alerts.battery_low", "BATTERY LOW % (0 = OFF)", "num", 0, 100, 1],
    ["alert_fan", "A FAN STOPS WHILE THE PC IS HOT (70°C OR MORE)", "bool"],
    ["health_log", "HEALTH RECORDING (H)", "bool"],
    ["alert_health", "ALERT WHEN HEALTH DRIFTS", "bool"],
    ["alert_toasts", "WINDOWS NOTIFICATION (NEEDS THE TRAY ICON)", "bool"],
    ["alert_run", "RUN A PROGRAM", "program"],
    ["alert_discord", "POST TO DISCORD", "webhook"],
  ]],
  ["SOURCES", [
    ["lhm_url", "LHM URL", "text"],
    ["lhm_auto", "START THE BUNDLED LHM IF NONE ANSWERS", "bool"],
    ["presentmon", "PRESENTMON EXE", "text"],
    ["obs_url", "OBS WEBSOCKET URL", "text"],
    ["obs_password", "OBS PASSWORD", "secret"],
    ["parsec_watch", "PARSEC WATCH", "list"],
    ["ping_hosts", "PING HOSTS", "list"],
    ["nic", "NETWORK ADAPTER", "text"],
    ["drives", "DRIVES (EMPTY = ALL)", "list"],
  ]],
  ["LABELS", [
    ["board_label", "BOARD NAME", "text"],
    ["ram_label", "RAM NAME", "text"],
    ["cpu_fan", "CPU FAN SENSOR", "text"],
  ]],
];


// --== HELPERS ==--

// -= Read a dotted key =-
const getKey = (obj, key) => key.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);

// -= Write a dotted key =-
function setKey(obj, key, value) {
  const parts = key.split(".");
  const last = parts.pop();
  const target = parts.reduce((o, k) => (o[k] = o[k] || {}), obj);
  target[last] = value;
}

// -= Is the settings screen open =-
const settingsOpen = () => $("#settings").classList.contains("open");


// --== PROFILES ==--

// -= A profile value in the type of its setting =-
const profileValue = (i, v) => (i < 3 ? v : !!v);

// -= Current value of each profile setting, read from the form =-
function formProfile() {
  return PROFILE_KEYS.map((key) => {
    const el = document.querySelector(`#s-body [data-key="${key}"]`);
    return el.dataset.kind === "bool" ? el.classList.contains("on") : Number(el.value);
  });
}

// -= Index of the preset the form matches, or -1 for custom =-
function profileIndex() {
  const now = formProfile();
  return PROFILES.findIndex(([, , vals]) => vals.every((v, i) => profileValue(i, v) === now[i]));
}

// -= Write a set of profile values into the form =-
function fillProfile(vals) {
  PROFILE_KEYS.forEach((key, i) => {
    const el = document.querySelector(`#s-body [data-key="${key}"]`), v = profileValue(i, vals[i]);
    if (el.dataset.kind === "bool") {
      el.classList.toggle("on", v);
      el.textContent = v ? "[ ON  ]" : "[ OFF ]";
    } else el.value = v;
  });
  markProfile();
}

// -= Move the sliders to what the form holds =-
function syncSliders() {
  const now = formProfile();
  for (const [key, , lo, hi, , flip, fmt] of SLIDERS) {
    const el = document.querySelector(`#s-body [data-slide="${key}"]`);
    if (!el) continue;
    const switches = now.slice(3), on = switches.filter(Boolean).length;
    const v = key === "visuals" ? on : now[PROFILE_KEYS.indexOf(key)];
    el.value = flip ? lo + hi - v : v;
    el.style.setProperty("--fill", `${((el.value - lo) / (hi - lo)) * 100}%`);
    setText(el.nextElementSibling, fmt(v, key === "visuals" && switches.slice(0, on).some((x) => !x)));
  }
}

// -= A slider moved: write its value into the real settings =-
function onSlide(el) {
  const [key, , lo, hi, , flip] = SLIDERS.find((r) => r[0] === el.dataset.slide);
  const v = flip ? lo + hi - Number(el.value) : Number(el.value);
  if (key !== "visuals") return fillProfile(formProfile().map((old, i) => (PROFILE_KEYS[i] === key ? v : old)));
  fillProfile(formProfile().map((old, i) => (i < 3 ? old : i - 3 < v)));
}

// -= Light the matching row; remember custom values so CUSTOM can bring them back =-
function markProfile() {
  syncSliders();
  const at = profileIndex();
  if (at < 0) customValues = formProfile();
  document.querySelectorAll("#s-body .s-prof").forEach((el) => el.classList.toggle("on", +el.dataset.profile === at));
  const tab = $("#s-body .s-tab .dim");
  if (tab) tab.textContent = at < 0 ? "CUSTOM" : PROFILES[at][0];
}

// -= The profile list =-
function profileHtml() {
  const row = (i, n, name, text) => `<button class="s-prof" data-profile="${i}"><span class="n">${n}</span><span class="t">${name}</span><span class="d">${text}</span></button>`;
  return `<div class="s-profs">${PROFILES.map(([name, text], i) => row(i, i + 1, name, text)).join("")}${row(-1, "*", "CUSTOM", "YOUR OWN MIX FROM THE SPEED, MOTION AND PROGRAMS TABS")}</div>
    <div class="s-rows s-slides">${SLIDERS.map(([key, name, lo, hi, step]) => `<label class="s-row"><span class="s-k">${name}</span><input type="range" data-slide="${key}" min="${lo}" max="${hi}" step="${step}"><span class="s-val"></span></label>`).join("")}</div>
    <p class="s-note dim">PICK A PROFILE OR DRAG A SLIDER, THEN SAVE. RIGHT IS FASTER AND BUSIER. ${String(settingsData.config.profile_hotkey || "").toUpperCase() || "THE PROFILE HOTKEY"} STEPS THROUGH THE PROFILES FROM ANYWHERE. AUTO PROFILE GOES LIGHTER BY ITSELF AND COMES BACK AFTERWARDS.</p>`;
}


// --== RENDER ==--

// -= One control =-
function control([key, , kind, lo, hi, step], cfgNow) {
  const val = getKey(cfgNow, key);
  if (kind === "bool") return `<button class="s-tog${val ? " on" : ""}" data-key="${key}" data-kind="bool">${val ? "[ ON  ]" : "[ OFF ]"}</button>`;
  if (kind === "monitor") {
    const opts = (settingsData.monitors.length ? settingsData.monitors : [{ num: val, label: `DISPLAY ${val}` }])
      .map((m) => `<option value="${m.num}"${m.num === val ? " selected" : ""}>${m.label}</option>`).join("");
    return `<select data-key="${key}" data-kind="num">${opts}</select>`;
  }
  if (kind === "color") return `<span class="s-color"><input type="color" data-key="${key}" data-kind="text" value="${val}"><b>${String(val).toUpperCase()}</b></span>`;
  if (kind === "choice") return `<select data-key="${key}" data-kind="text">${lo.map(([v, t]) => `<option value="${v}"${v === val ? " selected" : ""}>${t}</option>`).join("")}</select>`;
  if (kind === "num") return `<span class="s-num"><button data-step="-${step}">-</button><input data-key="${key}" data-kind="num" type="number" min="${lo}" max="${hi}" step="${step}" value="${val}"><button data-step="${step}">+</button></span>`;
  const text = Array.isArray(val) ? val.join(", ") : val ?? "";
  if (kind === "ticks") {
    const on = new Set(Array.isArray(val) ? val : String(text).split(/\s*,\s*/));
    return `<span class="s-ticks"><input data-key="${key}" data-kind="list" type="text" hidden value="${String(text).replace(/"/g, "&quot;")}">${TICK_ROWS[key].map(([v, t]) => `<button type="button" class="s-tick${on.has(v) ? " on" : ""}" data-tick="${v}">${t}</button>`).join("")}</span>`;
  }
  if (kind === "program") return `<span class="s-act"><input data-key="${key}" data-kind="text" type="text" spellcheck="false" placeholder="NOTHING PICKED" value="${String(text).replace(/"/g, "&quot;")}"><button class="s-btn" data-pick-program>PICK PROGRAM</button></span>`;
  if (kind === "webhook") return `<span class="s-act"><input data-key="${key}" data-kind="text" type="password" spellcheck="false" placeholder="PASTE A CHANNEL WEBHOOK LINK" value="${String(text).replace(/"/g, "&quot;")}"><button class="s-btn" data-send-test>SEND TEST</button></span>`;
  if (kind === "secret") return `<input data-key="${key}" data-kind="text" type="password" spellcheck="false" value="${String(text).replace(/"/g, "&quot;")}">`;
  return `<input data-key="${key}" data-kind="${kind}" type="text" spellcheck="false" value="${String(text).replace(/"/g, "&quot;")}">`;
}

// -= Build the screen from current config =-
function renderSettings() {
  const c = settingsData.config, restart = new Set(settingsData.restart);
  PROFILE_KEYS = settingsData.profiles.keys;
  PROFILES = settingsData.profiles.list;
  SLIDERS[3][3] = PROFILE_KEYS.length - 3;
  const tabs = SETTINGS.map(([title, rows], i) => `<button class="s-tab" data-tab="${i}"><span>${TAB_ICONS[title] ? `<svg class="s-ic" aria-hidden="true"><use href="#i-${TAB_ICONS[title]}"/></svg>` : ""}${title}</span><span class="dim">${rows.length}</span></button>`).join("");
  const groups = SETTINGS.map(([title, rows], i) => `<section class="s-group" data-group="${i}"><h3>&gt; ${title}</h3>${i ? "" : profileHtml()}${title === "LAYOUT" ? layoutHtml() : ""}<div class="s-rows">${rows.map((r) =>
    (ROW_HEADS[r[0]] ? `<h4 class="s-sub">${ROW_HEADS[r[0]]}</h4>` : "")
    + `<label class="s-row" data-row="${r[0]}"><span class="s-k"><span class="s-lab">${r[1]}</span>${restart.has(r[0].split(".")[0]) ? '<i title="NEEDS RESTART">*</i>' : ""}</span>${control(r, c)}</label>`
    + (ROW_NOTES[r[0]] ? `<div class="s-note">${ROW_NOTES[r[0]]}</div>` : "")).join("")}</div>${title === "ALERTS" ? exportHtml() : ""}${title === "PROFILE" ? fileHtml() : ""}${title === "DISPLAY" ? '<div class="s-phone" id="s-phone"></div>' : ""}<button class="s-reset" data-reset="${i}">[ RESET THIS TAB ]</button></section>`).join("");
  const find = `<label class="s-find"><span>&gt;</span><input id="s-find" type="text" spellcheck="false" autocomplete="off" placeholder="FIND A SETTING"></label>`;
  $("#s-body").innerHTML = `<nav id="s-tabs">${find}${tabs}<div class="s-privacy">${PRIVACY}</div><span class="hint dim">/ TO FIND // UP / DOWN TO SWITCH</span></nav><div id="s-groups"><div id="s-found"></div>${groups}</div>`;
  resetArm = null;
  drawLayoutMap();
  showTab(settingsTab);
  customValues = null;
  markProfile();
  setText($("#s-status"), `* = APPLIES AFTER RESTART // SAVED IN ${String(settingsData.folder || "").toUpperCase()}`);
  loadPhone();
}


// -= Show one section =-
function showTab(i) {
  if ($("#s-find")?.value) findSettings("");
  settingsTab = (i + SETTINGS.length) % SETTINGS.length;
  document.querySelectorAll("#s-body .s-tab").forEach((el) => el.classList.toggle("on", +el.dataset.tab === settingsTab));
  document.querySelectorAll("#s-body .s-group").forEach((el) => el.classList.toggle("on", +el.dataset.group === settingsTab));
}


// --== ALERT ACTIONS AND EXPORT ==--

// -= History and alerts as CSV, under the alert rows =-
function exportHtml() {
  const ranges = [["1h", "LAST HOUR"], ["24h", "LAST 24H"], ["7d", "LAST 7 DAYS"]];
  return `<div class="s-export"><h4 class="s-sub">EXPORT</h4><div class="s-row"><span class="s-k"><span class="s-lab">HISTORY AND ALERTS AS CSV</span></span><span class="s-act"><select id="s-export-range">${ranges.map(([v, t]) => `<option value="${v}"${v === "24h" ? " selected" : ""}>${t}</option>`).join("")}</select><button class="s-btn hi" data-export>EXPORT CSV</button></span></div><div class="s-note">SAVES TO YOUR DOWNLOADS FOLDER // OPENS IN EXCEL OR SHEETS</div></div>`;
}

// -= A small map of the main screen to click, and presets =-
function layoutHtml() {
  return `<div class="s-lay"><div class="s-map" id="s-map"></div><div class="s-lay-side"><h4 class="s-sub">PRESETS</h4><div class="s-presets">${LAYOUT_PRESETS.map(([t], i) => `<button type="button" class="s-btn" data-lay-preset="${i}">${t}</button>`).join("")}</div>
    <div class="s-note">CLICK A PANEL ON THE MAP TO HIDE IT. THE ONES LEFT GROW TO FILL THE ROW. HIDDEN PANELS WAIT BELOW. NOTHING CHANGES UNTIL YOU SAVE.</div><div class="s-hidden" id="s-hidden"></div></div></div>`;
}

// -= Redraw the map from the ticked panels =-
function drawLayoutMap() {
  const input = $('#s-body [data-key="panels"]'), map = $("#s-map");
  if (!input || !map) return;
  const picked = input.value.split(",").map((x) => x.trim()).filter(Boolean), g = panelGrid(picked.length ? picked : PANEL_NAMES.map(([k]) => k));
  const name = Object.fromEntries(PANEL_NAMES), mid = g.on.filter((k) => PANELS[k][2] === 1);
  map.style.gridTemplateAreas = g.areas;
  map.style.gridTemplateRows = g.rows.replace("40px", "14px").replace("196px", "0.62fr").replace("316px", "1fr").replace(/(^| )1fr/, "$11.3fr");
  map.innerHTML = `<i style="grid-area:t"></i>${g.on.filter((k) => PANELS[k][2] !== 1).map((k) => `<button type="button" data-panel="${k}" style="grid-area:${PANELS[k][0]}">${name[k]}</button>`).join("")}`
    + (mid.length ? `<div class="s-map-mid" style="grid-area:m;grid-template-columns:${g.mid.replace("330px", "0.45fr")}">${mid.map((k) => `<button type="button" data-panel="${k}">${name[k]}</button>`).join("")}</div>` : "");
  const off = PANEL_NAMES.filter(([k]) => !g.on.includes(k));
  $("#s-hidden").innerHTML = off.length ? `<span class="dim">HIDDEN:</span> ${off.map(([k, t]) => `<button type="button" class="s-btn off" data-panel="${k}">${t}</button>`).join("")}` : "";
  const now = g.on.join();
  document.querySelectorAll("[data-lay-preset]").forEach((b) => b.classList.toggle("hi", PANEL_NAMES.map(([k]) => k).filter((k) => LAYOUT_PRESETS[b.dataset.layPreset][1].includes(k)).join() === now));
}

// -= Show or hide one panel, or take a preset; the last panel cannot be hidden =-
function layoutClick(el) {
  const input = $('#s-body [data-key="panels"]');
  let picked = input.value.split(",").map((x) => x.trim()).filter(Boolean);
  if (el.dataset.layPreset != null) picked = LAYOUT_PRESETS[el.dataset.layPreset][1];
  else if (picked.includes(el.dataset.panel)) { if (picked.length > 1) picked = picked.filter((k) => k !== el.dataset.panel); }
  else picked = picked.concat(el.dataset.panel);
  setControl(input, PANEL_NAMES.map(([k]) => k).filter((k) => picked.includes(k)));
  drawLayoutMap();
}

// -= Settings as a file, to carry a setup to another PC =-
function fileHtml() {
  return `<div class="s-export"><h4 class="s-sub">SETTINGS FILE</h4><div class="s-row"><span class="s-k"><span class="s-lab">MOVE YOUR SETUP TO ANOTHER PC</span></span><span class="s-act"><button class="s-btn hi" data-file-out>EXPORT</button><button class="s-btn" data-file-in>IMPORT</button></span></div><div class="s-note">EXPORT SAVES TO DOWNLOADS // PASSWORDS, LINKS AND THIS PC'S HARDWARE PICKS STAY OUT OF THE FILE</div></div>`;
}

// -= Post to Sysmon with the token =-
async function sysPost(path, body) {
  try {
    return await (await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify(body) })).json();
  } catch {
    return { ok: false, error: "NO LINK" };
  }
}

// -= Pick a program, send a Discord test or export, from the alert rows =-
async function onAlertAction(btn) {
  if ("pickProgram" in btn.dataset) {
    const r = await sysPost("/api/pick-program", {});
    if (r.ok) { $('#s-body [data-key="alert_run"]').value = r.path; return setText($("#s-status"), "PICKED // PRESS SAVE TO KEEP IT"); }
    return setText($("#s-status"), r.error === "NOTHING PICKED" ? "NOTHING PICKED" : `PICK PROGRAM: ${r.error || "FAILED"} // YOU CAN TYPE THE PATH`);
  }
  if ("sendTest" in btn.dataset) {
    const url = $('#s-body [data-key="alert_discord"]').value.trim();
    if (!url) return setText($("#s-status"), "PASTE A CHANNEL WEBHOOK LINK FIRST");
    setText($("#s-status"), "SENDING A TEST TO DISCORD...");
    const r = await sysPost("/api/alert-test", { url });
    return setText($("#s-status"), r.ok ? "TEST SENT // CHECK THE CHANNEL" : `DISCORD TEST: ${r.error || "FAILED"}`);
  }
  if ("fileOut" in btn.dataset) {
    const r = await sysPost("/api/export-settings", {});
    return setText($("#s-status"), r.ok ? `SAVED ${r.count} SETTINGS TO ${String(r.folder || "DOWNLOADS").toUpperCase()}` : `EXPORT: ${r.error || "FAILED"}`);
  }
  if ("fileIn" in btn.dataset) {
    const r = await sysPost("/api/import-settings", {});
    if (!r.ok) return setText($("#s-status"), r.error === "NOTHING PICKED" ? "NOTHING PICKED" : `IMPORT: ${r.error || "FAILED"}`);
    await reloadCfg();
    settingsData = await (await fetch("/api/settings", { cache: "no-store" })).json();
    renderSettings();
    return setText($("#s-status"), `IMPORTED ${r.changed.length} CHANGE${r.changed.length === 1 ? "" : "S"}${r.skipped.length ? ` // ${r.skipped.length} LEFT OUT` : ""}${r.restart ? " // RESTART TO FINISH" : ""}`);
  }
  if ("export" in btn.dataset) {
    setText($("#s-status"), "EXPORTING...");
    const r = await sysPost("/api/export", { range: $("#s-export-range").value });
    return setText($("#s-status"), r.ok ? `SAVED ${r.rows} ROWS AND ${r.alerts} ALERT${r.alerts === 1 ? "" : "S"} TO ${String(r.folder || "DOWNLOADS").toUpperCase()}` : `EXPORT: ${r.error || "FAILED"}`);
  }
}


// --== PHONE VIEW ==--

const PHONE_NOTES = ["OFF UNTIL YOU TURN IT ON.", "ONLY DEVICES ON YOUR OWN WI-FI CAN REACH IT, AND ONLY WITH THE CODE.", "NOTHING GOES TO THE INTERNET.",
  "THE PHONE CAN LOOK, NOT CHANGE ANYTHING.", "WINDOWS MAY ASK ONCE TO LET SYSMON THROUGH ITS FIREWALL."];
let phoneTimer = null;

// -= How long ago, short =-
const phoneAgo = (s) => (s < 60 ? "JUST NOW" : s < 3600 ? `${Math.round(s / 60)} MIN AGO` : s < 86400 ? `${Math.round(s / 3600)} H AGO` : `${Math.round(s / 86400)} D AGO`);

// -= The phone card under the display rows: QR, address, code and phones =-
function phoneHtml(r) {
  const notes = `<ul class="s-ph-notes">${PHONE_NOTES.map((t) => `<li>${t}</li>`).join("")}</ul>`;
  if (!r.on) {
    const why = r.error ? `PHONE VIEW: ${esc(r.error)}` : r.want ? "STARTING..." : "TURN PHONE VIEW ON AND SAVE TO GET THE CODE.";
    return `<h4 class="s-sub">PHONE VIEW</h4><div class="s-note">${why}</div>${notes}`;
  }
  const live = r.phones.filter((p) => p.live).length, now = Date.now() / 1000;
  const rows = r.phones.map((p) => `<div class="s-ph-row${p.live ? " on" : ""}"><span>${esc(p.name)}</span><span class="dim">${esc(p.ip)} // ${p.live ? "CONNECTED" : phoneAgo(now - p.seen)}</span><button class="s-btn" data-phone-drop="${esc(p.id)}">DISCONNECT</button></div>`).join("");
  return `<h4 class="s-sub">PHONE VIEW</h4><div class="s-ph-box"><div class="s-ph-qr">${qrSvg(r.url, 4)}</div><div class="s-ph-info">
    <div class="s-ph-k">SCAN WITH THE PHONE CAMERA, OR OPEN</div><div class="s-ph-addr">${esc(r.address)}</div>
    <div class="s-ph-k">CODE</div><div class="s-ph-code">${esc(r.code)}</div><button class="s-btn" data-phone-code>NEW CODE</button></div></div>
    <div class="s-ph-k">PHONES CONNECTED NOW: ${live}</div>${rows || '<div class="s-note">NONE YET</div>'}${notes}`;
}

// -= Fetch the phone card; refreshes while settings stay open =-
async function loadPhone(act = "view", id = "") {
  clearTimeout(phoneTimer);
  const box = $("#s-phone");
  if (!box || !settingsOpen()) return;
  const r = await sysPost("/api/phone", { act, id });
  if (r.ok) setHTML(box, phoneHtml(r));
  phoneTimer = setTimeout(loadPhone, 5000);
}

// -= New code or log a phone out =-
function phoneAct(btn) {
  if ("phoneCode" in btn.dataset) { setText($("#s-status"), "NEW CODE // PHONES ALREADY IN STAY IN"); return loadPhone("code"); }
  setText($("#s-status"), "PHONE LOGGED OUT");
  return loadPhone("drop", btn.dataset.phoneDrop);
}


// --== FIND / RESET ==--

let resetArm = null, resetTimer;

// -= Show every matching setting from all tabs, editable where it stands =-
function findSettings(text) {
  const q = text.trim().toUpperCase(), box = $("#s-groups"), input = $("#s-find");
  if (input && input.value !== text) input.value = text;
  box.classList.toggle("finding", !!q);
  box.querySelectorAll(".s-export .s-row, .s-phone").forEach((el) => { el.hidden = !!q; });
  let hits = 0, tabs = 0;
  SETTINGS.forEach(([, rows], i) => {
    const group = $(`.s-group[data-group="${i}"]`, box), tab = $(`.s-tab[data-tab="${i}"]`);
    let n = 0;
    rows.forEach(([key, label]) => {
      const row = $(`.s-row[data-row="${key}"]`, group), lab = $(".s-lab", row);
      const at = q ? label.toUpperCase().indexOf(q) : -1;
      const hit = !q || at >= 0 || key.toUpperCase().replace(/[._]/g, " ").includes(q);
      row.hidden = !hit;
      lab.innerHTML = at >= 0 ? `${esc(label.slice(0, at))}<mark>${esc(label.slice(at, at + q.length))}</mark>${esc(label.slice(at + q.length))}` : esc(label);
      if (q && hit) n++;
    });
    hits += n;
    if (n) tabs++;
    group.classList.toggle("on", q ? n > 0 : i === settingsTab);
    tab.classList.toggle("miss", !!q && !n);
    tab.classList.toggle("hit", !!q && n > 0);
    tab.classList.toggle("on", !q && i === settingsTab);
    $(".dim", tab).textContent = q ? (n || "") : rows.length;
  });
  setHTML($("#s-found"), q ? `&gt; FIND: ${esc(q)} <span class="dim">// ${hits ? `${hits} SETTING${hits > 1 ? "S" : ""} IN ${tabs} TAB${tabs > 1 ? "S" : ""} // CHANGE THEM RIGHT HERE, THEN SAVE` : "NOTHING MATCHES // ESC CLEARS"}</span>` : "");
  if (!q) markProfile();
}

// -= What a form control holds, in the shape of its setting =-
function formValue(el) {
  if (el.dataset.kind === "bool") return el.classList.contains("on");
  if (el.dataset.kind === "num") return Number(el.value);
  if (el.dataset.kind === "list") return el.value.split(",").map((x) => x.trim()).filter(Boolean).join(", ");
  return el.value;
}

// -= Put a value into a form control =-
function setControl(el, v) {
  if (el.dataset.kind === "bool") {
    el.classList.toggle("on", !!v);
    el.textContent = v ? "[ ON  ]" : "[ OFF ]";
  } else if (el.type === "color") {
    el.value = v;
    setText(el.nextElementSibling, String(v).toUpperCase());
  } else el.value = Array.isArray(v) ? v.join(", ") : v;
  if (el.parentElement?.classList.contains("s-ticks")) syncTicks(el);
}

// -= Light the tick buttons that match a list control =-
function syncTicks(el) {
  const on = new Set(el.value.split(/\s*,\s*/));
  el.parentElement.querySelectorAll(".s-tick").forEach((b) => b.classList.toggle("on", on.has(b.dataset.tick)));
}

// -= Profile values the defaults give =-
const defaultProfile = () => PROFILE_KEYS.map((k, n) => profileValue(n, getKey(settingsData.defaults || {}, k)));

// -= Settings in a tab that differ from the defaults; the monitor and passwords stay =-
function tabChanges(i) {
  const defs = settingsData.defaults || {};
  const rows = SETTINGS[i][1].filter(([key, , kind]) => {
    const el = $(`#s-body [data-key="${key}"]`), d = getKey(defs, key);
    return el && kind !== "monitor" && kind !== "secret" && d !== undefined && formValue(el) !== (Array.isArray(d) ? d.join(", ") : d);
  });
  const want = defaultProfile(), prof = i === 0 && formProfile().some((v, n) => v !== want[n]);
  return { rows, prof };
}

// -= First click arms, second click puts the tab back to its defaults; nothing saves until SAVE =-
function resetTab(i, btn) {
  const { rows, prof } = tabChanges(i), want = defaultProfile();
  const base = PROFILES.findIndex(([, , vals]) => vals.every((v, n) => profileValue(n, v) === want[n]));
  clearTimeout(resetTimer);
  if (!rows.length && !prof) {
    btn.textContent = "[ ALREADY ON DEFAULTS ]";
    resetTimer = setTimeout(() => { btn.textContent = "[ RESET THIS TAB ]"; }, 2000);
    return;
  }
  if (resetArm !== i) {
    resetArm = i;
    const said = [...(prof ? [`PROFILE BACK TO ${base >= 0 ? PROFILES[base][0] : "DEFAULT"}`] : []), ...rows.map(([key, label]) => {
      const d = getKey(settingsData.defaults, key);
      return `${label.replace(/ \(.*\)$/, "")} ${typeof d === "boolean" ? (d ? "ON" : "OFF") : Array.isArray(d) ? (d.length ? d.join(", ") : "EMPTY") : String(d).toUpperCase() || "EMPTY"}`;
    })];
    btn.classList.add("armed");
    btn.textContent = `[ CLICK AGAIN: ${said.slice(0, 3).join(", ")}${said.length > 3 ? ` +${said.length - 3} MORE` : ""} ]`;
    resetTimer = setTimeout(() => disarmReset(), 5000);
    return;
  }
  for (const [key] of rows) setControl($(`#s-body [data-key="${key}"]`), getKey(settingsData.defaults, key));
  if (prof) fillProfile(want);
  disarmReset();
  if (i === 1) previewTheme($('#s-body [data-key="theme"]'));
  markProfile();
  setText($("#s-status"), `${SETTINGS[i][0]} PUT BACK TO DEFAULTS // NOTHING IS SAVED UNTIL YOU PRESS SAVE`);
}

// -= Put an armed reset button back =-
function disarmReset() {
  resetArm = null;
  clearTimeout(resetTimer);
  document.querySelectorAll("#s-body .s-reset").forEach((b) => { b.classList.remove("armed"); b.textContent = "[ RESET THIS TAB ]"; });
}


// --== OPEN / SAVE ==--

// -= Open settings =-
async function openSettings() {
  if (onPhone()) return;
  if (typeof detailOpen === "function" && detailOpen()) closeDetail();
  try {
    settingsData = await (await fetch("/api/settings", { cache: "no-store" })).json();
  } catch {
    return toast("SETTINGS UNAVAILABLE", "NO LINK");
  }
  renderSettings();
  unshut($("#settings"));
  loadPhone();
}

// -= Close settings; an unsaved theme preview goes back to the saved one =-
function closeSettings() {
  shut($("#settings"));
  setTheme(cfg.theme, cfg.theme_main, cfg.theme_accent);
}

// -= Show the picked theme right away; picking a color switches to CUSTOM =-
function previewTheme(el) {
  const pick = (k) => $(`#s-body [data-key="${k}"]`);
  if (el.type === "color") {
    setText(el.nextElementSibling, el.value.toUpperCase());
    pick("theme").value = "custom";
  }
  setTheme(pick("theme").value, pick("theme_main").value, pick("theme_accent").value);
}

// -= Gather values from the form =-
function collectSettings() {
  const out = {};
  document.querySelectorAll("#s-body [data-key]").forEach((el) => {
    const kind = el.dataset.kind;
    let v = el.value;
    if (kind === "bool") v = el.classList.contains("on");
    else if (kind === "num") v = Number(v);
    else if (kind === "list") v = v.split(",").map((x) => x.trim()).filter(Boolean);
    setKey(out, el.dataset.key, v);
  });
  return out;
}

// -= Ask GitHub for the newest release now; in the exe a second click installs it =-
async function checkUpdate() {
  const btn = $("#s-update"), install = !!btn.dataset.install;
  if (btn.classList.contains("busy")) return;
  btn.classList.add("busy");
  btn.textContent = install ? "[ STARTING... ]" : "[ CHECKING... ]";
  let r = { ok: false, error: "NO LINK" };
  try {
    r = await (await fetch("/api/update", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: JSON.stringify({ install }) })).json();
  } catch {}
  btn.classList.remove("busy");
  delete btn.dataset.install;
  btn.textContent = "[ CHECK FOR UPDATES ]";
  const latest = (r.latest || "").toUpperCase(), mine = (r.version || "").toUpperCase();
  if (!r.ok) $("#s-status").textContent = `CHECK FAILED: ${(r.error || "").toUpperCase()}`;
  else if (r.installing) $("#s-status").textContent = `DOWNLOADING ${latest} // SYSMON RESTARTS BY ITSELF`;
  else if (!r.newer) $("#s-status").textContent = `${mine} IS THE NEWEST`;
  else if (!r.exe) $("#s-status").textContent = `${latest} IS OUT // RUN GIT PULL, THEN RESTART`;
  else {
    $("#s-status").textContent = `${latest} IS OUT // RUNNING ${mine}`;
    btn.dataset.install = "1";
    btn.textContent = `[ INSTALL ${latest} ]`;
  }
}

// -= Open the uninstaller; it asks before it removes anything =-
async function askUninstall() {
  let r = { ok: false, error: "NO LINK" };
  try {
    r = await (await fetch("/api/uninstall", { method: "POST", headers: { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" }, body: "{}" })).json();
  } catch {}
  $("#s-status").textContent = r.ok ? "THE UNINSTALLER IS ASKING IN A WINDOWS BOX // NOTHING IS REMOVED UNTIL YOU SAY YES" : `UNINSTALL: ${r.error || "FAILED"}`;
}

// -= Post settings, optionally restart =-
async function saveSettings(restart) {
  try {
    const head = { "Content-Type": "application/json", "X-Sysmon-Token": cfg.token || "" };
    const r = await (await fetch("/api/settings", { method: "POST", headers: head, body: JSON.stringify(collectSettings()) })).json();
    if (!r.ok) return setText($("#s-status"), `ERROR: ${r.error || "NOT SAVED"}`);
    await reloadCfg();
    if (!restart && !r.restart && r.changed.some((k) => k.startsWith("phone_"))) {
      settingsData = await (await fetch("/api/settings", { cache: "no-store" })).json();
      renderSettings();
      return setText($("#s-status"), "SAVED // PHONE VIEW UPDATED BELOW");
    }
    if (restart || r.restart) {
      if (!restart) {
        setText($("#s-status"), "SAVED // SOME CHANGES NEED A RESTART");
        $("#s-restart").classList.add("hl");
        return;
      }
      await fetch("/api/restart", { method: "POST", headers: head, body: "{}" });
      setText($("#s-status"), "RESTARTING...");
      return;
    }
    closeSettings();
    toast("SETTINGS SAVED", r.changed.length ? r.changed.join(" // ").toUpperCase() : "NOTHING CHANGED");
  } catch {
    setText($("#s-status"), "ERROR: NO LINK");
  }
}


// --== INPUT ==--

// -= Clicks inside the settings screen =-
function onSettingsClick(e) {
  const rs = e.target.closest(".s-reset");
  if (rs) return resetTab(+rs.dataset.reset, rs);
  if (resetArm != null) disarmReset();
  const tab = e.target.closest(".s-tab");
  if (tab) return showTab(+tab.dataset.tab);
  const prof = e.target.closest(".s-prof");
  if (prof) {
    const i = +prof.dataset.profile;
    if (i >= 0) fillProfile(PROFILES[i][2]);
    else if (customValues) fillProfile(customValues);
    return;
  }
  const tog = e.target.closest(".s-tog");
  if (tog) {
    e.preventDefault();
    const on = !tog.classList.contains("on");
    tog.classList.toggle("on", on);
    tog.textContent = on ? "[ ON  ]" : "[ OFF ]";
    return markProfile();
  }
  const tick = e.target.closest(".s-tick");
  if (tick) {
    e.preventDefault();
    tick.classList.toggle("on");
    const box = tick.parentElement, picked = [...box.querySelectorAll(".s-tick.on")].map((b) => b.dataset.tick);
    box.querySelector("input").value = picked.join(", ");
    drawLayoutMap();
    return markProfile();
  }
  const stepBtn = e.target.closest("[data-step]");
  if (stepBtn) {
    e.preventDefault();
    const input = stepBtn.parentElement.querySelector("input");
    const v = Number(input.value) + Number(stepBtn.dataset.step);
    input.value = Math.max(Number(input.min), Math.min(Number(input.max), v));
    return markProfile();
  }
  const ph = e.target.closest("[data-phone-code], [data-phone-drop]");
  if (ph) { e.preventDefault(); return phoneAct(ph); }
  const lay = e.target.closest("[data-panel], [data-lay-preset]");
  if (lay) { e.preventDefault(); return layoutClick(lay); }
  const act = e.target.closest("[data-pick-program], [data-send-test], [data-export], [data-file-out], [data-file-in]");
  if (act) { e.preventDefault(); return onAlertAction(act); }
  if (e.target.closest("#s-update")) return checkUpdate();
  if (e.target.closest("#s-uninstall")) return askUninstall();
  if (e.target.closest("#s-save")) return saveSettings(false);
  if (e.target.closest("#s-restart")) return saveSettings(true);
  if (e.target.closest("#s-cancel")) return closeSettings();
}


// --== START ==--

$("#settings").addEventListener("click", onSettingsClick);
$("#settings").addEventListener("input", (e) => {
  if (e.target.id === "s-find") return findSettings(e.target.value);
  if (/^theme/.test(e.target.dataset.key || "")) return previewTheme(e.target);
  return e.target.dataset.slide ? onSlide(e.target) : markProfile();
});
document.addEventListener("keydown", (e) => {
  if (!settingsOpen() || /INPUT|SELECT/.test(e.target.tagName)) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    showTab(settingsTab + (e.key === "ArrowDown" ? 1 : -1));
  }
});
$("#set-btn").addEventListener("click", openSettings);
