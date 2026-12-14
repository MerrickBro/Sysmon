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
    for kind, arg, want in (("cpu", None, "CORES"), ("gpu", None, "VRAM"), ("ram", None, "SLOTS"), ("disk", "C:", "MODEL"), ("net", None, "LINK SPEED")):
        page.evaluate(f"openDetail('{kind}', {repr(arg) if arg else 'null'})")
        page.wait_for_timeout(2000)
        page.screenshot(path=str(OUT / f"pop-{kind}-specs.png"))
        labels = page.eval_on_selector_all("#d-spec div span:first-child", "ss => ss.map((s) => s.textContent)")
        if want not in labels:
            raise SystemExit(f"> {kind.upper()} POP-OUT HAS NO {want} SPEC {labels}")
        sizes = page.eval_on_selector_all("#d-grid canvas", "cs => cs.map((c) => [c.width, c.height, c.clientWidth, c.clientHeight])")
        if [x for x in sizes if abs(x[0] - x[2]) > 1 or abs(x[1] - x[3]) > 1]:
            raise SystemExit(f"> {kind.upper()} GRAPHS STRETCHED UNDER THE SPECS")
        print(f"> CHECK {kind.upper()} POP-OUT SHOWS {len(labels)} SPECS")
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
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    left = page.evaluate("[getComputedStyle(document.querySelector('#detail')).display, document.querySelector('#detail').className]")
    if left[0] != "none":
        raise SystemExit(f"> POP-OUT STILL ON SCREEN AFTER CLOSING {left}")
    print("> CHECK POP-OUT FOLDS AWAY")
    page.close()
    print("> PREVIEW pop-outs")
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.goto(URL)
    page.wait_for_function("document.querySelector('#boot').classList.contains('done')", timeout=20000)
    page.wait_for_timeout(450)
    page.screenshot(path=str(OUT / "start-power-on.png"))
    started = page.evaluate("[document.querySelectorAll('.panel.power-on').length, document.querySelector('#cpu')._sweepAt > 0]")
    if not started[0] or not started[1]:
        raise SystemExit(f"> START SEQUENCE DID NOT RUN {started}")
    page.wait_for_timeout(3000)
    page.screenshot(path=str(OUT / "start-settled.png"))
    after = page.evaluate("[document.querySelectorAll('.panel.power-on').length, Math.min(...[...document.querySelectorAll('#screen .panel')].map((p) => +getComputedStyle(p).opacity)), document.querySelector('#cpu')._sweepAt]")
    if after[0] or after[1] < 1 or after[2]:
        raise SystemExit(f"> START SEQUENCE DID NOT SETTLE {after}")
    print(f"> CHECK {started[0]} PANELS POWERED ON AND THE DIALS SWEPT")
    if page.evaluate("typeof document.startViewTransition") != "function":
        raise SystemExit("> NO VIEW TRANSITIONS, THEME FADE WOULD NOT RUN")
    page.evaluate("setTheme('amber')")
    page.wait_for_timeout(200)
    page.screenshot(path=str(OUT / "theme-fade-mid.png"))
    page.wait_for_timeout(800)
    if page.evaluate("document.documentElement.dataset.theme") != "amber":
        raise SystemExit("> THEME FADE DID NOT LAND ON AMBER")
    print("> CHECK THEME FADES TO AMBER")
    page.keyboard.press("s")
    page.wait_for_timeout(60)
    page.screenshot(path=str(OUT / "key-flash.png"))
    page.close()
    print("> PREVIEW start and motion")
    browser.close()
