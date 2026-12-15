import json
import random
import sys
import time
import urllib.request
from pathlib import Path

import psutil
from playwright.sync_api import sync_playwright

# --== VARIABLES ==--

URL = "http://127.0.0.1:8790/"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "cost-out")
SETTLE_S = 3
MEASURE_S = 8
ROUNDS = 3
PICKED = ["neon_bloom", "holo_heat", "hologram", "breathe", "grid_drift", "haze", "liquid_ram", "warp_stars", "snow", "tilt"]
EFFECTS = ["icons", "drive_leds", "fan_spin", "peak_ticks", "key_flash",
           "packet_flow", "typewriter", "spring_gauges", "smoke", "sparks", "dial_sweep", "power_on", "pop_open", "draw_in", "theme_fade", "hologram",
           "neon_bloom", "holo_heat", "breathe", "grid_drift", "haze", "liquid_ram", "warp_stars", "snow", "tilt"]
SETS = {
    "OPTION A": ["breathe", "grid_drift", "haze", "liquid_ram", "warp_stars", "snow", "tilt"],
    "OPTION B": ["grid_drift", "haze", "warp_stars", "tilt"],
    "OPTION C": ["warp_stars", "tilt"],
    "LIGHT": ["neon_bloom", "holo_heat", "breathe", "grid_drift", "haze", "liquid_ram", "warp_stars", "snow", "tilt"],
}
FORCE = """(off) => {
  window._off = off;
  if (!window._offTick) window._offTick = setInterval(() => {
    let moved = false;
    for (const k of window._off) if (cfg[k] !== false) { cfg[k] = false; moved = true; }
    for (const k of window._was || []) if (!window._off.includes(k) && cfg[k] === false) { cfg[k] = true; moved = true; }
    if (moved) applyCfg();
    window._was = window._off.slice();
  }, 200);
}"""
WIGGLE = "if (!window._wig) window._wig = setInterval(() => { const t = performance.now() / 900; dispatchEvent(new MouseEvent('mousemove', { clientX: 960 + 700 * Math.cos(t), clientY: 540 + 380 * Math.sin(t) })); }, 50)"


# -= Wait for the demo server =-
def wait_server(limit=60):
    end = time.time() + limit
    while time.time() < end:
        try:
            urllib.request.urlopen(URL + "api/config", timeout=3).close()
            return
        except OSError:
            time.sleep(1)
    raise SystemExit("> DEMO SERVER NEVER ANSWERED")


# -= Every Edge process Playwright started, GPU process included =-
def edge_procs():
    me = psutil.Process()
    return [p for p in me.children(recursive=True) if "msedge" in (p.name() or "").lower()]


# -= CPU seconds used so far by those processes =-
def cpu_now(procs):
    total = 0.0
    for p in procs:
        try:
            t = p.cpu_times()
            total += t.user + t.system
        except psutil.Error:
            pass
    return total


# -= One measured window: browser CPU %, page main thread ms per second, frames per second =-
def measure(page, cdp, off):
    page.evaluate(FORCE, off)
    page.wait_for_timeout(SETTLE_S * 1000)
    procs = edge_procs()
    m0 = {x["name"]: x["value"] for x in cdp.send("Performance.getMetrics")["metrics"]}
    c0, w0 = cpu_now(procs), time.perf_counter()
    page.evaluate("window._frames = 0; (function f() { window._frames++; requestAnimationFrame(f); })()")
    page.wait_for_timeout(MEASURE_S * 1000)
    frames = page.evaluate("window._frames")
    c1, w1 = cpu_now(procs), time.perf_counter()
    m1 = {x["name"]: x["value"] for x in cdp.send("Performance.getMetrics")["metrics"]}
    span = w1 - w0
    return {"cpu": 100 * (c1 - c0) / span, "main": 1000 * (m1["TaskDuration"] - m0["TaskDuration"]) / span, "fps": frames / span}


# -= Average of a few rounds =-
def average(runs):
    return {k: sum(r[k] for r in runs) / len(runs) for k in runs[0]}


# --== MAIN ==--

wait_server()
OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.goto(f"{URL}?noboot&theme=blue")
    page.wait_for_timeout(4000)
    page.evaluate(WIGGLE)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Performance.enable")
    on = page.evaluate("Object.fromEntries(%s.map((k) => [k, cfg[k]]))" % json.dumps(EFFECTS))
    print(f"> BALANCED FLAGS ON {sum(1 for v in on.values() if v)} OF {len(EFFECTS)} // SNOW {page.evaluate('typeof snowSeason === \"function\" ? snowSeason() : null')}")
    rows, base = {}, []
    for r in range(ROUNDS):
        order = [(k, [k]) for k in (PICKED if "--picked" in sys.argv else EFFECTS)] + list(SETS.items())
        random.Random(r).shuffle(order)
        base.append(measure(page, cdp, []))
        for i, (name, off) in enumerate(order):
            rows.setdefault(name, []).append(measure(page, cdp, off))
            if i == len(order) // 2:
                base.append(measure(page, cdp, []))
        print(f"> ROUND {r + 1} DONE")
    base.append(measure(page, cdp, []))
    b = average(base)
    result = {"balanced": b, "rounds": ROUNDS, "noise_cpu": max(x["cpu"] for x in base) - min(x["cpu"] for x in base), "fps_range": [min(x["fps"] for x in base), max(x["fps"] for x in base)]}
    print(f"> BALANCED NOW: BROWSER CPU {b['cpu']:.1f}% // PAGE THREAD {b['main']:.0f} MS PER S // {b['fps']:.1f} FPS ({result['fps_range'][0]:.1f} TO {result['fps_range'][1]:.1f}) // CPU NOISE {result['noise_cpu']:.1f}%")
    table = []
    for k, runs in rows.items():
        a = average(runs)
        table.append((k, b["cpu"] - a["cpu"], b["main"] - a["main"], a["fps"] - b["fps"], max(x["fps"] for x in runs) - min(x["fps"] for x in runs)))
    table.sort(key=lambda x: -x[3])
    print(f"> {'TURNED OFF':<16}{'FPS GAINED':>12}{'SPREAD':>8}{'THREAD MS/S':>13}{'CPU SAVED %':>13}")
    for k, cpu, main, fps, spread in table:
        print(f"> {k.upper():<16}{fps:>12.1f}{spread:>8.1f}{main:>13.0f}{cpu:>13.1f}")
    result["saved"] = {k: {"cpu": cpu, "main": main, "fps": fps, "spread": spread} for k, cpu, main, fps, spread in table}
    (OUT / "cost.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    browser.close()
