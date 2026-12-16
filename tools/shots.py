import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

# --== VARIABLES ==--

URL = "http://127.0.0.1:8790/"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "shots-out")
# -= Switch a set of visuals off and keep them off past the config load =-
def visuals_off(*keys):
    sets = "; ".join(f"cfg.{k} = false" for k in keys)
    return f"setInterval(() => {{ if (cfg.{keys[0]} !== false) {{ {sets}; applyCfg(); }} }}, 200)"


VIEWS = [
    ("main", None),
    ("pop-cpu", "openDetail('cpu', null)"),
    ("pop-gpu", "openDetail('gpu', null)"),
    ("pop-ram", "openDetail('ram', null)"),
    ("bloat", "openDetail('ram', null); setTimeout(() => { const q = (s) => document.querySelector(s); q('#d-procs .ph [data-bloat-open]')?.click(); setTimeout(() => { q('#d-procs [data-bloat-pick=\"gamebar\"]')?.click(); q('#d-procs [data-bloat-keep]')?.click(); }, 300); }, 1500)"),
    ("pop-disk", "openDetail('disk', 'C:')"),
    ("pop-net", "openDetail('net', null)"),
    ("specs-cpu", "openDetail('cpu', null); setTimeout(() => document.querySelector('#d-info') && document.querySelector('#d-info').click(), 1200)"),
    ("specs-gpu", "openDetail('gpu', null); setTimeout(() => document.querySelector('#d-info') && document.querySelector('#d-info').click(), 1200)"),
    ("specs-ram", "openDetail('ram', null); setTimeout(() => document.querySelector('#d-info') && document.querySelector('#d-info').click(), 1200)"),
    ("specs-disk-d", "openDetail('disk', 'D:'); setTimeout(() => document.querySelector('#d-info') && document.querySelector('#d-info').click(), 1200)"),
    ("specs-net", "openDetail('net', null); setTimeout(() => document.querySelector('#d-info') && document.querySelector('#d-info').click(), 1200)"),
    ("settings", "openSettings()"),
    ("alerts", "document.querySelector('#alert-btn').click()"),
    ("graph-hover", "openDetail('cpu', null); setTimeout(() => { graphHover = 0.62; }, 1500)"),
    ("specs-copy", "openDetail('cpu', null); setTimeout(() => document.querySelector('#d-info') && document.querySelector('#d-info').click(), 1200); setTimeout(() => document.querySelector('#sp-copy') && document.querySelector('#sp-copy').click(), 2400)"),
    ("settings-find", "openSettings(); setTimeout(() => { if (typeof findSettings === 'function') findSettings('temp'); }, 900)"),
    ("settings-reset", "openSettings(); setTimeout(() => { showTab(SETTINGS.findIndex((g) => g[0] === 'ALERTS')); const i = document.querySelector('[data-key=\"alerts.cpu_temp\"]'); if (i) i.value = 80; const b = document.querySelector('.s-group.on .s-reset'); if (b) b.click(); }, 900)"),
    ("keys", "if (typeof toggleKeys === 'function') toggleKeys(true)"),
    ("boot", "BOOT"),
    ("boot-tube", "document.querySelector('#boot').classList.add('done'); document.body.classList.add('tube'); setTimeout(() => document.body.classList.add('tube-open'), 60)", 260),
    ("snow", "cfg.snow = true; cfg.snow_when = 'always'; setTimeout(() => snow.piles.forEach((p) => p.cols.forEach((_, i, c) => { c[i] = (9 + 5 * Math.sin(i / 4)) * snow.k; })), 400)"),
    ("snow-tilt", "cfg.snow = true; cfg.snow_when = 'always'; cfg.tilt = true; setTimeout(() => snow.piles.forEach((p) => p.cols.forEach((_, i, c) => { c[i] = (9 + 5 * Math.sin(i / 4)) * snow.k; })), 400); setInterval(() => dispatchEvent(new MouseEvent('mousemove', { clientX: 1560, clientY: 260 })), 300)"),
    ("snow-hover", "cfg.snow = true; cfg.snow_when = 'always'; applyCfg(); setInterval(() => snow.flakes.forEach((f, i) => { const h = n => ((Math.sin(n) * 43758.5453) % 1 + 1) % 1; if (i < 70) Object.assign(f, { x: 400 + h(i * 12.99) * 320, y: 45 + h(i * 78.23) * 110, r: 1.2 + h(i * 3.7) * 1.6, v: 0 }); }), 40)", 2500, "#set-btn"),
    ("snow-fall", "cfg.snow = true; cfg.snow_when = 'always'; applyCfg(); setInterval(() => snow.flakes.forEach((f) => { if (f.v < 200) f.v = 260 + f.r * 40; }), 50)", 12000),
    ("tilt", "cfg.tilt = true; setInterval(() => dispatchEvent(new MouseEvent('mousemove', { clientX: 1560, clientY: 260 })), 300)"),
    ("crt", "setInterval(() => { if (!cfg.crt_tube) { cfg.crt_tube = true; cfg.crt_strength = 70; applyCfg(); } }, 200)"),
    ("away", "cfg.away_min = 1; away.input = performance.now() - 61000; awayGame = () => false; awaySet(true)"),
    ("row-hover", "document.querySelector('.p-gpu .row[data-k=\"temp\"]')", 500, ".p-gpu .row[data-k=\"temp\"]"),
    ("startup", "openDetail('ram', null); setTimeout(() => document.querySelector('#d-procs [data-startup-open]')?.click(), 1500)"),
    ("proc-menu", "openDetail('cpu', null); setTimeout(() => { const r = document.querySelectorAll('#d-procs [data-kill]')[1]; if (!r) return; const b = r.getBoundingClientRect(); r.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: b.left + b.width * 0.4, clientY: b.top + b.height / 2 })); }, 1800)"),
    ("settings-alerts", "openSettings(); setTimeout(() => showTab(SETTINGS.findIndex((g) => g[0] === 'ALERTS')), 900)"),
    ("filter", "openDetail('cpu', null); setTimeout(() => setOnly((lastStats.cpu.users || [])[0]?.name), 1500)", 6000),
    ("small", None),
    ("small-scrolled", "scrollTo(0, 99999)", 2000),
    ("phone", "setInterval(() => { if (!cfg.phone) { cfg.phone = true; applyCfg(); } }, 200)"),
    ("mini", "PAGE mini.html"),
    ("overlay", "OVERLAY tl 100 fps,cpu,gpu,ram"),
    ("overlay-all", "OVERLAY br 125 fps,cpu,gpu,ram,ping"),
    ("settings-overlay", "fetch('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Sysmon-Token': cfg.token }, body: JSON.stringify({ overlay: true }) }).then(() => { openSettings(); setTimeout(() => { showTab(1); [...document.querySelectorAll('.s-sub')].find((h) => h.textContent === 'IN-GAME OVERLAY')?.scrollIntoView(); }, 900); })", 5000),
    ("settings-phone", "fetch('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Sysmon-Token': cfg.token }, body: JSON.stringify({ phone_view: true }) }).then(() => { openSettings(); setTimeout(() => { showTab(1); document.querySelector('#s-phone')?.scrollIntoView(); }, 900); })", 5000),
]
SIZES = {"small": (1366, 768), "small-scrolled": (1366, 768), "phone": (390, 844), "mini": (880, 52)}
FULL = {"phone"}


# -= A made-up game scene to show the overlay on =-
def game_scene(w, h):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        k = y / h
        d.line([(0, y), (w, y)], fill=(int(40 + 180 * k), int(60 + 90 * k), int(110 - 40 * k), 255))
    d.polygon([(0, h * 0.62), (w * 0.18, h * 0.44), (w * 0.34, h * 0.58), (w * 0.52, h * 0.40), (w * 0.72, h * 0.56), (w * 0.9, h * 0.46), (w, h * 0.55), (w, h), (0, h)], fill=(52, 70, 66, 255))
    d.polygon([(0, h * 0.74), (w * 0.3, h * 0.66), (w * 0.62, h * 0.72), (w, h * 0.64), (w, h), (0, h)], fill=(70, 96, 58, 255))
    cx, cy = w // 2, h // 2
    for a, b in (((cx - 18, cy), (cx - 6, cy)), ((cx + 6, cy), (cx + 18, cy)), ((cx, cy - 18), (cx, cy - 6)), ((cx, cy + 6), (cx, cy + 18))):
        d.line([a, b], fill=(255, 255, 255, 230), width=3)
    d.rectangle([w * 0.34, h - 70, w * 0.48, h - 52], outline=(255, 255, 255, 200), width=2)
    d.rectangle([w * 0.34 + 4, h - 66, w * 0.44, h - 56], fill=(120, 230, 140, 230))
    return img


# -= The in-game overlay as Sysmon draws it, over the game scene; the before side has none =-
def shoot_overlay(name, corner, size, items):
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    from parts import overlay as ov
    w, h = SIZES.get(name, (1920, 1080))
    scene = game_scene(w, h)
    cfg = json.load(urllib.request.urlopen(URL + "api/config", timeout=10))
    if "overlay_items" in cfg:
        stats = json.load(urllib.request.urlopen(URL + "api/stats", timeout=10))
        css = (root / "ui" / "style.css").read_text(encoding="utf-8")
        lines = ov.rows(stats, ov.clean_items(items), cfg.get("temp_warn"), cfg.get("temp_hot"))
        img = ov.image(lines, int(size), corner, ov.palette(css, "blue"), root / "ui" / "fonts" / "3270-Regular.ttf")
        scene.alpha_composite(img, ov.spot({"x": 0, "y": 0, "w": w, "h": h}, corner, *img.size))
    scene.convert("RGB").save(OUT / f"{name}.png")
    print(f"> SHOT {name}")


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


# -= Open the app, reloading until stats and the stylesheet arrive =-
def open_app(page, tries=3):
    for _ in range(tries):
        page.goto(f"{URL}?noboot&theme=blue")
        try:
            page.wait_for_function("typeof lastStats !== 'undefined' && lastStats", timeout=20000, polling=200)
        except Exception:
            continue
        page.wait_for_timeout(6000)
        if page.evaluate("getComputedStyle(document.querySelector('#screen')).position") == "absolute":
            return True
    return False


# --== PICK ==--

ALL = ("ui/style.css", "ui/app.js", "ui/index.html", "monitor.py", "parts/core.py", "requirements.txt")
TOUCHES = {
    "ui/fun.js": ("main", "boot", "snow", "tilt", "crt", "away"),
    "ui/detail.js": ("pop-", "specs-", "bloat", "graph-hover", "startup", "proc-menu"),
    "ui/settings.js": ("settings", "keys"),
    "parts/startup.py": ("startup",),
    "parts/bloat.py": ("bloat", "pop-ram"),
    "parts/programs.py": ("bloat", "pop-", "main", "proc-menu"),
    "parts/hardware.py": ("main", "pop-", "specs-", "row-hover"),
    "parts/phone.py": ("settings-phone",),
    "ui/qr.js": ("settings-phone",),
    "ui/mini.js": ("mini",),
    "ui/mini.css": ("mini",),
    "ui/mini.html": ("mini",),
    "ui/phone.html": ("phone",),
    "parts/overlay.py": ("overlay",),
}


# -= Views a change between two commits can alter; both sides use this script, so its own edits only reshoot the views they name =-
def pick(before, after):
    import subprocess
    names = [v[0] for v in VIEWS]
    try:
        files = subprocess.run(["git", "diff", "--name-only", before, after], capture_output=True, text=True, check=True).stdout.split()
        shots = subprocess.run(["git", "diff", "-U0", before, after, "--", "tools/shots.py"], capture_output=True, text=True, check=True).stdout
    except Exception:
        return names
    out = set()
    for f in files:
        if f in ALL or (f.startswith(("ui/", "parts/")) and f not in TOUCHES):
            return names
        if f == "tools/shots.py":
            lines = [ln for ln in shots.splitlines() if ln[:1] in "+-" and ln[:3] not in ("+++", "---")]
            for ln in lines:
                out.update(n for n in names if ln[1:].startswith(f'    ("{n}"'))
        out.update(n for n in names for pre in TOUCHES.get(f, ()) if n.startswith(pre))
    return [n for n in names if n in out] or ["main"]


if len(sys.argv) > 3 and sys.argv[1] == "--pick":
    print(" ".join(pick(sys.argv[2], sys.argv[3])))
    raise SystemExit


# --== SHOTS ==--

ONLY = set(os.environ.get("SHOTS_ONLY", "").split())
wait_server()
OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    for name, js, *wait in VIEWS:
        if ONLY and name not in ONLY:
            continue
        if js and js.startswith("OVERLAY "):
            shoot_overlay(name, *js.split()[1:])
            continue
        w, h = SIZES.get(name, (1920, 1080))
        page = browser.new_page(viewport={"width": w, "height": h}, permissions=["clipboard-read", "clipboard-write"])
        if js and js.startswith("PAGE "):
            page.goto(URL + js[5:])
            page.wait_for_timeout(4000)
            page.screenshot(path=str(OUT / f"{name}.png"))
            page.close()
            print(f"> SHOT {name}")
            continue
        if js == "BOOT":
            page.goto(f"{URL}?theme=blue")
            try:
                page.wait_for_function("/ALL SYSTEMS|READY/.test(document.querySelector('#boot-text').textContent)", timeout=20000, polling=50)
            except Exception:
                print(f"> BOOT NEVER FINISHED TYPING FOR {name}")
            page.screenshot(path=str(OUT / f"{name}.png"))
            page.close()
            print(f"> SHOT {name}")
            continue
        if not open_app(page):
            raise SystemExit(f"> STYLESHEET NEVER LOADED FOR {name}")
        if js:
            try:
                page.evaluate(js)
            except Exception as err:
                print(f"> SKIP {name}: {str(err).splitlines()[0]}")
                page.close()
                continue
            page.wait_for_timeout(wait[0] if wait else 3500)
        if len(wait) > 1:
            page.hover(wait[1])
            page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / f"{name}.png"), full_page=name in FULL)
        page.close()
        print(f"> SHOT {name}")
    browser.close()
