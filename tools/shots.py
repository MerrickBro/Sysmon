import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

# --== VARIABLES ==--

URL = "http://127.0.0.1:8790/"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "shots-out")
VIEWS = [
    ("main", None),
    ("pop-cpu", "openDetail('cpu', null)"),
    ("pop-gpu", "openDetail('gpu', null)"),
    ("pop-ram", "openDetail('ram', null)"),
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
    ("settings-reset", "openSettings(); setTimeout(() => { showTab(6); const i = document.querySelector('[data-key=\"alerts.cpu_temp\"]'); if (i) i.value = 80; const b = document.querySelector('.s-group.on .s-reset'); if (b) b.click(); }, 900)"),
    ("keys", "if (typeof toggleKeys === 'function') toggleKeys(true)"),
]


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
        if page.evaluate("getComputedStyle(document.body).overflow") == "hidden":
            return True
    return False


# --== SHOTS ==--

wait_server()
OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    for name, js in VIEWS:
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, permissions=["clipboard-read", "clipboard-write"])
        if not open_app(page):
            raise SystemExit(f"> STYLESHEET NEVER LOADED FOR {name}")
        if js:
            try:
                page.evaluate(js)
            except Exception as err:
                print(f"> SKIP {name}: {str(err).splitlines()[0]}")
                page.close()
                continue
            page.wait_for_timeout(3500)
        page.screenshot(path=str(OUT / f"{name}.png"))
        page.close()
        print(f"> SHOT {name}")
    browser.close()
