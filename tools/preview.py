import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

# --== VARIABLES ==--

URL = "http://127.0.0.1:8790/"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "previews-out")
SHOTS = [("blue", 1920, 1080), ("amber", 1920, 1080), ("green", 1920, 1080), ("white", 1920, 1080),
         ("blue-wide", 2560, 1080), ("blue-tall", 1920, 1200)]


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
    browser.close()
