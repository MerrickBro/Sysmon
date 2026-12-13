import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

# --== VARIABLES ==--

URL = "http://127.0.0.1:8790/"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "previews-out")
THEMES = ["blue", "amber", "green", "white", "red", "purple", "pink", "cyan"]
SHOTS = [(t, 1920, 1080) for t in THEMES] + [("blue-wide", 2560, 1080), ("blue-tall", 1920, 1200)]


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


# --== SHOTS ==--

wait_server()
OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge")
    for name, w, h in SHOTS:
        page = browser.new_page(viewport={"width": w, "height": h})
        page.goto(f"{URL}?noboot&theme={name.split('-')[0]}")
        page.wait_for_timeout(8000)
        page.screenshot(path=str(OUT / f"{name}.png"))
        page.close()
        print(f"> PREVIEW {name} {w}x{h}")
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.goto(f"{URL}?noboot")
    page.wait_for_timeout(8000)
    page.click("#cpu")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(OUT / "pop-cpu-first-open.png"))
    sizes = page.eval_on_selector_all("#d-grid canvas", "cs => cs.map((c) => [c.width, c.height, c.clientWidth, c.clientHeight])")
    off = [x for x in sizes if abs(x[0] - x[2]) > 1 or abs(x[1] - x[3]) > 1]
    if not sizes or off:
        raise SystemExit(f"> GRAPHS STRETCHED ON FIRST OPEN {off or 'NO CANVASES'}")
    print(f"> CHECK {len(sizes)} GRAPHS MATCH THEIR BOXES")
    page.keyboard.press("Escape")
    for n in range(5):
        page.keyboard.press("v")
        page.wait_for_timeout(1500)
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
    page.keyboard.press("v")
    page.wait_for_timeout(2000)
    page.screenshot(path=str(OUT / "pop-versions-sixth-open.png"))
    rows = page.eval_on_selector_all("#d-grid .v-list > *", "rs => rs.map((r) => r.textContent.trim()).filter(Boolean).length")
    if not rows:
        raise SystemExit("> VERSIONS BLANK ON SIXTH OPEN")
    print(f"> CHECK VERSIONS SHOWS {rows} ROWS ON SIXTH OPEN")
    page.keyboard.press("Escape")
    page.click("#alert-btn")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(OUT / "pop-alerts.png"))
    scroll = page.eval_on_selector("#d-grid .v-list", "el => getComputedStyle(el).overflowY")
    if scroll != "auto":
        raise SystemExit(f"> ALERT LIST DOES NOT SCROLL ({scroll})")
    print("> CHECK ALERT LIST SCROLLS")
    page.close()
    print("> PREVIEW pop-outs")
    browser.close()
