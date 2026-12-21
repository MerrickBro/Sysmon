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


# -= Right-click where a row is now; the list redraws too often for a stable element click =-
def right_click(page, sel):
    box = page.evaluate(f"(() => {{ const r = document.querySelector({sel!r}).getBoundingClientRect(); return [r.left + r.width * 0.3, r.top + r.height / 2]; }})()")
    page.mouse.click(box[0], box[1], button="right")


# --== SHOTS ==--

wait_server()
OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    page = browser.new_page(viewport={"width": 1600, "height": 900})
    page.goto(URL + "?noboot")
    page.wait_for_function("!!lastStats")
    page.keyboard.press("j")
    for i, tab in enumerate(("incidents", "history", "performance", "layout")):
        page.click(f'#recorder [data-page="{i}"]')
        page.wait_for_selector(("#r-seek", "#r-seek", "#r-view table", "#r-save")[i])
        page.screenshot(path=str(OUT / f"recorder-{tab}.png"))
    page.click('[aria-label="Move clock right"]')
    page.click("#r-save")
    page.wait_for_selector("#screen.arranged")
    assert page.evaluate('document.querySelector(".p-clock").offsetLeft > document.querySelector(".p-fps").offsetLeft')
    page.click("#r-reset")
    page.wait_for_selector("#screen.arranged", state="detached")
    page.keyboard.press("Escape")
    page.close()
    for name, w, h in SHOTS:
        page = browser.new_page(viewport={"width": w, "height": h})
        page.on("requestfailed", lambda r: print(f"> REQUEST FAILED {r.url} {r.failure}"))
        page.goto(f"{URL}?noboot&theme={name.split('-')[0]}", timeout=90000)
        page.wait_for_timeout(8000)
        page.screenshot(path=str(OUT / f"{name}.png"))
        page.close()
        print(f"> PREVIEW {name} {w}x{h}")
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.on("requestfailed", lambda r: print(f"> REQUEST FAILED {r.url} {r.failure}"))
    page.goto(f"{URL}?noboot")
    page.wait_for_timeout(8000)
    for sel, want in (("#set-btn", "SETTINGS (S)"), ("#alert-btn", "ALERTS (A)"), ("#parsec-btn", "PARSEC")):
        page.hover(sel)
        for _ in range(15):
            page.wait_for_timeout(200)
            tip = page.evaluate(f"(() => {{ const st = getComputedStyle(document.querySelector('{sel}'), '::after'); return [st.content, st.opacity]; }})()")
            if float(tip[1]) >= 0.9:
                break
        if want not in tip[0] or float(tip[1]) < 0.9:
            raise SystemExit(f"> {sel} HOVER NAME MISSING {tip}")
        if sel == "#alert-btn":
            page.screenshot(path=str(OUT / "titlebar-hover.png"), clip={"x": 0, "y": 0, "width": 1100, "height": 120})
        print(f"> CHECK {sel} SHOWS {tip[0]} ON HOVER")
    page.mouse.move(960, 600)
    page.wait_for_timeout(300)
    wide = page.evaluate("[...document.querySelectorAll('.tb-ic')].map((e) => Math.round(e.getBoundingClientRect().width))")
    if any(w > 60 for w in wide[:2]):
        raise SystemExit(f"> TITLE BAR SYMBOLS TOO WIDE {wide}")
    print(f"> CHECK TITLE BAR SYMBOLS ARE {wide} PX WIDE")
    page.evaluate("openSettings()")
    page.wait_for_timeout(1200)
    marks = page.evaluate("[...document.querySelectorAll('#s-tabs .s-tab')].map((t) => { const u = t.querySelector('.s-ic use'); return [t.textContent.trim().split(/\\s+/)[0], u ? Math.round(u.getBBox().width) : 0]; })")
    bare = [m for m in marks if m[1] < 8]
    if not marks or bare:
        raise SystemExit(f"> SETTINGS TABS WITHOUT A SYMBOL {bare or 'NO TABS'}")
    page.screenshot(path=str(OUT / "settings-tabs.png"))
    print(f"> CHECK {len(marks)} SETTINGS TABS EACH SHOW A SYMBOL")
    page.evaluate("closeSettings()")
    page.wait_for_timeout(600)
    page.click("#cpu")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(OUT / "pop-cpu-first-open.png"))
    sizes = page.eval_on_selector_all("#d-grid canvas", "cs => cs.map((c) => [c.width, c.height, c.clientWidth, c.clientHeight])")
    off = [x for x in sizes if abs(x[0] - x[2]) > 1 or abs(x[1] - x[3]) > 1]
    if not sizes or off:
        raise SystemExit(f"> GRAPHS STRETCHED ON FIRST OPEN {off or 'NO CANVASES'}")
    print(f"> CHECK {len(sizes)} GRAPHS MATCH THEIR BOXES")
    scrolled = []
    for kind, arg, want in (("cpu", None, "PROCESSOR"), ("gpu", None, "CARD"), ("ram", None, "STICKS"), ("disk", "C:", "ALL DRIVES"), ("net", None, "ADAPTER")):
        page.evaluate(f"openDetail('{kind}', {repr(arg) if arg else 'null'})")
        page.wait_for_timeout(1200)
        if not page.is_visible("#d-info"):
            raise SystemExit(f"> {kind.upper()} POP-OUT HAS NO SPECS BUTTON")
        if kind == "ram":
            page.keyboard.press("i")
        else:
            page.click("#d-info")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / f"pop-{kind}-specs.png"))
        page.wait_for_timeout(800)
        hs = page.evaluate("holoStats()")
        if hs["failed"] or not hs["on"] or hs["points"] < 1500 or hs["frames"] < 3 or hs["kind"] != kind:
            raise SystemExit(f"> {kind.upper()} HOLOGRAM NOT DRAWING {hs}")
        page.screenshot(path=str(OUT / f"holo-{kind}.png"), clip={"x": 0, "y": 60, "width": 640, "height": 960})
        side = page.evaluate("[document.querySelector('#sp-part').textContent, [...document.querySelectorAll('#sp-tiles .sp-tile b')].map((b) => b.textContent)]")
        if len(side[0]) < 4 or len(side[1]) != 4 or all(v == "--" for v in side[1]):
            raise SystemExit(f"> {kind.upper()} SIDE TILES MISSING {side}")
        print(f"> CHECK {kind.upper()} SIDE SHOWS {side[0]} WITH {' / '.join(side[1])}")
        print(f"> CHECK {kind.upper()} HOLOGRAM DRAWS {hs['points']} POINTS, {hs['frames']} FRAMES SO FAR")
        if kind in ("gpu", "cpu"):
            if not hs["tint"] or hs["warmth"] <= 0.01:
                raise SystemExit(f"> {kind.upper()} HOLOGRAM COLOR DOES NOT FOLLOW TEMP {hs}")
            print(f"> CHECK {kind.upper()} HOLOGRAM WARMTH {hs['warmth']:.2f} COLOR {[round(v, 2) for v in hs['tint']]}")
        heads = page.eval_on_selector_all("#sp-body h4", "hs => hs.map((h) => h.textContent)")
        if want not in heads:
            raise SystemExit(f"> {kind.upper()} SPECS HAVE NO {want} SECTION {heads}")
        rows = page.eval_on_selector_all("#sp-body .sp-rows span, #sp-body td", "xs => xs.length")
        box = page.evaluate("(() => { const b = document.querySelector('#sp-body'); return [b.scrollHeight, b.clientHeight, getComputedStyle(b).overflowY]; })()")
        if box[2] != "auto":
            raise SystemExit(f"> {kind.upper()} SPECS CANNOT SCROLL {box}")
        if box[0] > box[1] + 4:
            page.hover("#sp-body")
            page.mouse.wheel(0, 600)
            for _ in range(15):
                page.wait_for_timeout(200)
                if page.evaluate("document.querySelector('#sp-body').scrollTop") > 0:
                    break
            if page.evaluate("document.querySelector('#sp-body').scrollTop") <= 0:
                raise SystemExit(f"> {kind.upper()} SPECS DID NOT SCROLL WITH THE WHEEL")
            page.screenshot(path=str(OUT / f"pop-{kind}-specs-scrolled.png"))
            scrolled.append(kind)
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        still = page.evaluate("[detailOpen(), specsOpen(), document.querySelector('#detail').classList.contains('under')]")
        if still != [True, False, False]:
            raise SystemExit(f"> ESC DID NOT GO BACK TO THE {kind.upper()} POP-OUT {still}")
        sizes = page.eval_on_selector_all("#d-grid canvas", "cs => cs.map((c) => [c.width, c.height, c.clientWidth, c.clientHeight])")
        if [x for x in sizes if abs(x[0] - x[2]) > 1 or abs(x[1] - x[3]) > 1]:
            raise SystemExit(f"> {kind.upper()} GRAPHS STRETCHED AFTER SPECS")
        print(f"> CHECK {kind.upper()} SPECS OPEN ON TOP WITH {len(heads)} SECTIONS AND {rows} CELLS, ESC GOES BACK")
    if not scrolled:
        raise SystemExit("> NO SPECS PAGE WAS LONG ENOUGH TO TEST SCROLLING")
    print(f"> CHECK LONG SPECS SCROLL WITH THE WHEEL ON {' '.join(k.upper() for k in scrolled)}")
    page.evaluate("openDetail('ram')")
    page.wait_for_timeout(800)
    page.click("#d-info")
    page.wait_for_timeout(600)
    page.mouse.click(30, 540)
    page.wait_for_timeout(500)
    if page.evaluate("[detailOpen(), specsOpen()]") != [True, False]:
        raise SystemExit("> CLICKING BESIDE THE SPECS DID NOT CLOSE ONLY THE SPECS")
    print("> CHECK CLICKING BESIDE THE SPECS CLOSES ONLY THE SPECS")
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    page.evaluate("openDetail('ram')")
    page.wait_for_timeout(1200)
    page.click("#d-procs .ph [data-bloat-open]")
    page.wait_for_timeout(400)
    rows = page.eval_on_selector_all("#d-procs .bl-row[data-bloat-pick]", "rs => rs.map((r) => [r.dataset.bloatPick, r.classList.contains('on'), !!r.querySelector('small').textContent, !!r.querySelector('[data-what]')])")
    if len(rows) < 3 or not all(r[2] and r[3] for r in rows) or dict((r[0], r[1]) for r in rows).get("gamebar") is not False:
        raise SystemExit(f"> BYE BYE BLOAT LIST LOOKS WRONG {rows}")
    page.click("#d-procs [data-bloat-pick='gamebar']")
    page.click("#d-procs [data-bloat-keep]")
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT / "bloat-open.png"))
    if not page.is_visible("#d-procs .bl-warn") or page.is_visible("#d-procs .rows"):
        raise SystemExit("> GAME BAR WARNING DID NOT SHOW WITH KEEP TICKED")
    page.click("#d-procs [data-what='bloat|widgets']")
    page.wait_for_function("document.querySelector('#what.open small')", timeout=8000, polling=200)
    card = page.inner_text("#what")
    page.screenshot(path=str(OUT / "what-is-this.png"))
    if "WHAT IS WIDGETS?" not in card or "RIGHT NOW" not in card or "186 MB" not in card or "FROM THE WEB" not in card:
        raise SystemExit(f"> THE ? CARD LOOKS WRONG {card!r}")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    if page.is_visible("#what") or not page.evaluate("detailOpen() && bloatOpen"):
        raise SystemExit("> ESC DID NOT CLOSE ONLY THE ? CARD")
    print("> CHECK THE ? CARD SHOWS FACTS, COST AND WEB TEXT, AND ESC CLOSES ONLY THE CARD")
    page.click("#d-procs [data-bloat-go]")
    try:
        page.wait_for_function("!lastProcSpec.bloat.running.some((x) => ['widgets', 'gamebar'].includes(x.key))", timeout=15000, polling=200)
    except Exception:
        pass
    page.wait_for_timeout(600)
    if bloat_left := page.evaluate("lastProcSpec.bloat.running.map((x) => x.key).filter((k) => ['widgets', 'gamebar'].includes(k))"):
        raise SystemExit(f"> BYE BYE LEFT {bloat_left} RUNNING")
    page.click("#d-procs .ph [data-bloat-open]")
    page.wait_for_timeout(400)
    kept = page.eval_on_selector_all("#d-procs [data-bloat-back]", "bs => bs.map((b) => b.dataset.bloatBack)")
    if "gamebar" not in kept:
        raise SystemExit(f"> KEPT AWAY LIST MISSING GAME BAR {kept}")
    page.click("#d-procs [data-bloat-back='gamebar']")
    try:
        page.wait_for_function("!document.querySelector(\"#d-procs [data-bloat-back='gamebar']\")", timeout=10000, polling=200)
    except Exception:
        pass
    if "gamebar" in page.eval_on_selector_all("#d-procs [data-bloat-back]", "bs => bs.map((b) => b.dataset.bloatBack)"):
        page.screenshot(path=str(OUT / "bloat-let-back-failed.png"))
        seen = page.evaluate("[lastProcSpec && lastProcSpec.bloat, detailKind, bloatOpen]")
        served = urllib.request.urlopen(URL + "api/stats", timeout=5).read().decode()
        raise SystemExit(f"> LET BACK DID NOT TAKE GAME BAR OFF THE KEPT LIST // PAGE {seen} // SERVER {served[served.find('bloat'):][:300]}")
    page.click("#d-procs [data-bloat-close]") if page.is_visible("#d-procs [data-bloat-close]") else page.click("#d-procs .ph [data-bloat-open]")
    page.wait_for_timeout(300)
    if not page.is_visible("#d-procs .rows"):
        raise SystemExit("> PROGRAM LIST DID NOT COME BACK AFTER CLOSING BYE BYE BLOAT")
    print(f"> CHECK BYE BYE BLOAT LISTS {len(rows)}, WARNS ON GAME BAR, ENDS, KEEPS AWAY AND LETS BACK")
    page.locator("#d-procs .sec [data-bloat-open='svc']").scroll_into_view_if_needed()
    page.click("#d-procs .sec [data-bloat-open='svc']")
    page.wait_for_timeout(400)
    svc = page.eval_on_selector_all("#d-procs .bl-row[data-bloat-pick]", "rs => rs.map((r) => [r.dataset.bloatPick, 'svc' in r.dataset, r.classList.contains('on')])")
    page.click("#d-procs [data-bloat-pick='search']")
    page.wait_for_timeout(300)
    go = page.inner_text("#d-procs [data-bloat-go]")
    page.screenshot(path=str(OUT / "services-open.png"))
    if not svc or not all(r[1] for r in svc) or dict((r[0], r[2]) for r in svc).get("spooler") is not False or not go.startswith("STOP ") or go.startswith("STOP 0"):
        raise SystemExit(f"> EXTRA SERVICES LIST LOOKS WRONG {svc} {go!r}")
    page.click("#d-procs [data-bloat-go]")
    try:
        page.wait_for_function("lastProcSpec.bloat.svc.running.every((x) => x.key !== 'search') && lastProcSpec.bloat.svc.running.some((x) => x.key === 'spooler')", timeout=10000, polling=200)
    except Exception:
        raise SystemExit(f"> STOP EXTRAS DID NOT STOP ONLY WHAT WAS TICKED {page.evaluate('lastProcSpec.bloat.svc')}")
    if not page.is_visible("#d-procs .rows"):
        raise SystemExit("> PROGRAM LIST DID NOT COME BACK AFTER STOPPING EXTRAS")
    print(f"> CHECK STOP EXTRAS LISTS {len(svc)} SERVICES, LEAVES THE SPOOLER UNTICKED AND STOPS WHAT IS TICKED")
    page.click("#d-procs [data-startup-open]")
    page.wait_for_function("document.querySelectorAll('#d-procs .st-row').length > 3", timeout=4000)
    st = page.eval_on_selector_all("#d-procs .st-row", "rs => rs.map((r) => [r.querySelector('[data-startup-toggle]').dataset.startupToggle, r.classList.contains('on'), !!r.querySelector('.imp'), !!r.querySelector('[data-what]')])")
    if not all(r[2] and r[3] for r in st) or not any(not r[1] for r in st):
        raise SystemExit(f"> STARTUP LIST LOOKS WRONG {st}")
    first = next(r[0] for r in st if r[1])
    page.click(f"#d-procs [data-startup-toggle='{first}']")
    page.wait_for_function(f"!document.querySelector(`#d-procs [data-startup-toggle='{first}']`).classList.contains('on')", timeout=15000, polling=200)
    page.screenshot(path=str(OUT / "startup-open.png"))
    page.click(f"#d-procs [data-startup-toggle='{first}']")
    page.wait_for_function(f"document.querySelector(`#d-procs [data-startup-toggle='{first}']`).classList.contains('on')", timeout=15000, polling=200)
    page.click("#d-procs [data-startup-close]")
    page.wait_for_timeout(300)
    if not page.is_visible("#d-procs .rows"):
        raise SystemExit("> PROGRAM LIST DID NOT COME BACK AFTER CLOSING STARTUP")
    print(f"> CHECK STARTUP LISTS {len(st)}, SWITCHES {first} OFF AND BACK ON, CLOSES")
    pname = page.locator("#d-procs [data-kill]").nth(1).get_attribute("data-kill")
    right_click(page, f"#d-procs [data-kill='{pname}']")
    page.wait_for_timeout(300)
    if not page.is_visible("#pmenu") or page.eval_on_selector_all("#pmenu [data-mode]", "bs => bs.map((b) => b.dataset.mode)") != ["eco", "low", "normal"]:
        raise SystemExit("> RIGHT-CLICK MENU DID NOT OPEN WITH THREE MODES")
    page.screenshot(path=str(OUT / "proc-menu.png"))
    page.click("#pmenu [data-mode='eco']")
    page.wait_for_function(f"lastStats?.procs?.modes?.[{pname!r}] === 'eco'", timeout=5000)
    page.wait_for_timeout(1500)
    if not page.evaluate("!!document.querySelector('#d-procs .mtag')"):
        raise SystemExit("> ECO TAG DID NOT SHOW IN THE LIST")
    right_click(page, f"#d-procs [data-kill='{pname}']")
    page.click("#pmenu [data-mode='normal']")
    page.wait_for_function(f"!lastStats?.procs?.modes?.[{pname!r}]", timeout=5000)
    right_click(page, f"#d-procs [data-kill='{pname}']")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    if page.is_visible("#pmenu") or not page.evaluate("detailOpen()"):
        raise SystemExit("> ESCAPE DID NOT CLOSE ONLY THE MENU")
    print(f"> CHECK RIGHT-CLICK PUTS {pname} IN EFFICIENCY MODE, TAGS IT, SETS IT BACK, ESCAPE CLOSES THE MENU")
    page.keyboard.press("Escape")
    page.keyboard.press("a")
    page.wait_for_timeout(1200)
    if page.is_visible("#d-info"):
        raise SystemExit("> ALERT LOG SHOWS A SPECS BUTTON")
    print("> CHECK ALERT LOG HAS NO SPECS BUTTON")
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
    try:
        page.wait_for_function("getComputedStyle(document.querySelector('#detail')).display === 'none'", timeout=3000, polling=100)
    except Exception:
        pass
    left = page.evaluate("[getComputedStyle(document.querySelector('#detail')).display, document.querySelector('#detail').className]")
    if left[0] != "none":
        raise SystemExit(f"> POP-OUT STILL ON SCREEN AFTER CLOSING {left}")
    print("> CHECK POP-OUT FOLDS AWAY")
    page.close()
    print("> PREVIEW pop-outs")
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.on("requestfailed", lambda r: print(f"> REQUEST FAILED {r.url} {r.failure}"))
    page.goto(URL)
    page.wait_for_function("document.querySelector('#boot').classList.contains('done')", timeout=20000, polling=50)
    started = page.evaluate("[document.querySelectorAll('.panel.power-on').length, document.querySelector('#cpu')._sweepAt > 0]")
    if not started[0] or not started[1]:
        raise SystemExit(f"> START SEQUENCE DID NOT RUN {started}")
    page.screenshot(path=str(OUT / "start-power-on.png"))
    page.wait_for_timeout(3000)
    page.screenshot(path=str(OUT / "start-settled.png"))
    after = page.evaluate("[document.querySelectorAll('.panel.power-on').length, Math.min(...[...document.querySelectorAll('#screen .panel')].map((p) => +getComputedStyle(p).opacity)), document.querySelector('#cpu')._sweepAt]")
    if after[0] or after[1] < 1 or after[2]:
        raise SystemExit(f"> START SEQUENCE DID NOT SETTLE {after}")
    print(f"> CHECK {started[0]} PANELS POWERED ON AND THE DIALS SWEPT")
    page.wait_for_function("document.body.classList.contains('bloom') && +document.querySelector('#gpu .gauge g.tips').style.opacity > 0.05", timeout=10000, polling=200)
    glow = page.evaluate("['#cpu', '#gpu'].map((s) => { const p = document.querySelector(s), g = p.querySelector('.gauge g.tips'); return [Math.round(p._gCur), +g.style.opacity, [...g.querySelectorAll('line')].filter((l) => l.getAttribute('stroke') !== 'none').length]; })")
    bars = page.evaluate("[...document.querySelectorAll('.bar')].filter((b) => b.offsetParent).map((b) => [parseFloat(b.querySelector('i').style.width) || 0, +getComputedStyle(b).getPropertyValue('--tip'), +(b._tip || 0)])")
    page.screenshot(path=str(OUT / "neon-bloom.png"))
    print(f"> CHECK TIP GLOW DIALS [LOAD, GLOW, LIT TIPS] {glow}")
    for load, strength, tips in glow:
        if 50 < load < 56:
            continue
        if (load > 53) != (strength > 0.05) or (strength > 0.05 and not 2 <= tips <= 14):
            raise SystemExit(f"> DIAL TIP GLOW DOES NOT FOLLOW LOAD {glow}")
    wrong = [b for b in bars if (b[0] <= 50 and b[2] > 0) or (b[0] >= 52 and b[2] == 0)]
    if wrong or not any(b[1] > 0.05 for b in bars):
        raise SystemExit(f"> BAR TIP GLOW DOES NOT FOLLOW THE BAR {wrong or bars}")
    print(f"> CHECK {sum(b[1] > 0.05 for b in bars)} OF {len(bars)} BARS GLOW AT THE TIP, NONE UNDER HALF")
    page.evaluate("cfg.neon_bloom = false; applyCfg()")
    page.wait_for_timeout(300)
    off = page.evaluate("[document.body.classList.contains('bloom'), getComputedStyle(document.querySelector('#gpu .gauge g.tips')).display, getComputedStyle(document.querySelector('.bar i'), '::after').content]")
    if off[0] or off[1] != "none" or off[2] not in ("none", "normal"):
        raise SystemExit(f"> NEON BLOOM STAYED ON AFTER SWITCHING IT OFF {off}")
    page.evaluate("cfg.neon_bloom = true; applyCfg()")
    print("> CHECK NEON BLOOM SWITCHES OFF")
    tank = page.evaluate("[!!liquid.cv && !liquid.cv.hidden, liquid.cv?.width || 0, +liquid.level.toFixed(3), lastStats.ram.load / 100, liquid.bubbles.length]")
    if not tank[0] or tank[1] < 100 or abs(tank[2] - tank[3]) > 0.08:
        raise SystemExit(f"> LIQUID RAM NOT FILLING TO THE LOAD {tank}")
    page.screenshot(path=str(OUT / "liquid-ram.png"), clip={"x": 0, "y": 700, "width": 960, "height": 380})
    page.evaluate("cfg.warp_stars = true; applyCfg()")
    page.wait_for_timeout(1500)
    stars = page.evaluate("[!!warp.cv && !warp.cv.hidden, warp.stars.length, +warp.speed.toFixed(2), document.body.classList.contains('warp'), getComputedStyle(document.querySelector('#cpu')).backgroundColor]")
    if not stars[0] or stars[1] < 100 or not stars[3] or "0.74" not in stars[4]:
        raise SystemExit(f"> WARP STARS NOT RUNNING {stars}")
    page.screenshot(path=str(OUT / "warp-stars.png"))
    print(f"> CHECK WARP STARS {stars[1]} STARS AT SPEED {stars[2]}, PANELS {stars[4]}")
    print(f"> CHECK LIQUID RAM LEVEL {tank[2]} FOR LOAD {tank[3]:.2f}, {tank[4]} BUBBLES")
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
    page.evaluate("cfg.anim_fps = 0")
    page.wait_for_timeout(1500)
    still = page.evaluate("['#cpu', '#gpu'].map((s) => { const p = document.querySelector(s); return [+p._gTarget.toFixed(1), document.querySelector(s + ' .g-val').textContent]; })")
    if any(not v.replace('.', '').isdigit() or abs(t - float(v)) > 0.6 for t, v in still):
        raise SystemExit(f"> DIALS STOP UPDATING WITH NO MOTION {still}")
    print(f"> CHECK DIALS FOLLOW READINGS WITH NO MOTION {still}")
    page.close()
    print("> PREVIEW start and motion")
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, permissions=["clipboard-read", "clipboard-write"])
    page.on("requestfailed", lambda r: print(f"> REQUEST FAILED {r.url} {r.failure}"))
    page.goto(f"{URL}?noboot")
    page.wait_for_timeout(8000)
    page.evaluate("openDetail('cpu', null)")
    page.wait_for_timeout(1500)
    page.wait_for_function("(() => { const c = document.querySelector('#d-grid canvas'); return c && c.getBoundingClientRect().width > 100; })()", timeout=10000)
    page.wait_for_timeout(600)
    box = page.eval_on_selector("#d-grid canvas", "c => { const r = c.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }")
    page.mouse.move(box[0] + box[2] * 0.6, box[1] + box[3] * 0.5)
    try:
        page.wait_for_function("graphHover !== null && graphHover !== undefined", timeout=5000, polling=50)
    except Exception:
        pass
    hov = page.evaluate("graphHover")
    page.screenshot(path=str(OUT / "graph-hover.png"))
    if hov is None or abs(hov - 0.6) > 0.02:
        raise SystemExit(f"> GRAPH HOVER NOT FOLLOWING THE MOUSE {hov}")
    page.evaluate("cfg.anim_fps = 0")
    before = page.eval_on_selector_all("#d-grid canvas", "cs => cs.map((c) => c.toDataURL().length)")
    page.mouse.move(box[0] + box[2] * 0.25, box[1] + box[3] * 0.5)
    page.wait_for_timeout(300)
    after = page.eval_on_selector_all("#d-grid canvas", "cs => cs.map((c) => c.toDataURL().length)")
    moved = sum(a != b for a, b in zip(before, after))
    if moved < 2:
        raise SystemExit(f"> GRAPH HOVER DOES NOT REDRAW EVERY GRAPH WITH NO MOTION {moved} OF {len(after)}")
    page.evaluate("cfg.anim_fps = 25")
    page.mouse.move(5, 1075)
    page.wait_for_timeout(300)
    if page.evaluate("graphHover") is not None:
        raise SystemExit("> GRAPH HOVER STAYED AFTER THE MOUSE LEFT")
    print(f"> CHECK GRAPH HOVER FOLLOWS THE MOUSE ON {moved} LINKED GRAPHS, EVEN WITH NO MOTION")
    page.keyboard.press("r")
    page.wait_for_timeout(800)
    saved = page.evaluate("fetch('/api/config').then((r) => r.json()).then((c) => c.detail_range)")
    if saved != "10m":
        raise SystemExit(f"> PICKED GRAPH RANGE NOT SAVED {saved}")
    page.evaluate("cycleRange('1m')")
    page.wait_for_timeout(500)
    print("> CHECK PICKED GRAPH RANGE IS SAVED FOR THE NEXT START")
    page.click("#d-info")
    page.wait_for_timeout(1500)
    page.keyboard.press("c")
    page.wait_for_timeout(600)
    page.screenshot(path=str(OUT / "specs-copy.png"))
    clip = page.evaluate("navigator.clipboard.readText()")
    if not clip.startswith("MY PC // FROM SYSMON") or "CPU" not in clip or "192.168" in clip:
        raise SystemExit(f"> COPY ALL SPECS GAVE {clip[:200]!r}")
    print(f"> CHECK COPY ALL SPECS GIVES {len(clip.splitlines())} LINES")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    page.keyboard.press("s")
    page.wait_for_selector("#s-find", timeout=15000)
    page.keyboard.press("/")
    page.wait_for_function("document.activeElement && document.activeElement.id === 's-find'", timeout=5000)
    page.keyboard.type("temp")
    page.wait_for_function("document.querySelector('#s-found').textContent !== ''", timeout=5000)
    found = page.evaluate("[[...document.querySelectorAll('#s-groups .s-group.on')].length, [...document.querySelectorAll('#s-groups .s-group.on .s-row:not([hidden]) .s-lab')].map((l) => l.textContent), document.querySelector('#s-found').textContent]")
    page.screenshot(path=str(OUT / "settings-find.png"))
    if found[0] < 2 or len(found[1]) < 4 or any("TEMP" not in t and "\u00b0C" not in t for t in found[1]):
        raise SystemExit(f"> SETTINGS FIND WRONG {found}")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    if page.evaluate("[document.querySelector('#s-find').value, document.querySelectorAll('#s-groups .s-group.on').length, settingsOpen()]") != ["", 1, True]:
        raise SystemExit("> ESC DID NOT CLEAR THE SETTINGS FIND FIRST")
    print(f"> CHECK SETTINGS FIND SHOWS {len(found[1])} SETTINGS IN {found[0]} TABS, ESC CLEARS IT")
    page.evaluate("showTab(SETTINGS.findIndex((g) => g[0] === 'ALERTS'))")
    if not page.is_visible('#s-body [data-key="alert_toasts"]') or page.evaluate("document.querySelector('[data-key=\"alert_toasts\"]').classList.contains('on')"):
        raise SystemExit("> WINDOWS NOTIFICATION SETTING MISSING OR NOT OFF BY DEFAULT")
    acts = page.evaluate("['alert_run', 'alert_discord'].map((k) => document.querySelector(`#s-body [data-key=\"${k}\"]`)?.value) .concat([!!document.querySelector('[data-pick-program]'), !!document.querySelector('[data-send-test]'), !!document.querySelector('[data-export]'), document.querySelector('.s-privacy')?.textContent || ''])")
    if acts[:2] != ["", ""] or not all(acts[2:5]) or "NO TRACKING" not in acts[5]:
        raise SystemExit(f"> ALERT ACTION OR EXPORT ROWS MISSING {acts}")
    page.fill('#s-body [data-key="alert_discord"]', "https://discord.com/api/webhooks/1/test")
    page.click("[data-send-test]")
    page.wait_for_function("/TEST SENT/.test(document.querySelector('#s-status').textContent)", timeout=5000)
    page.click("[data-export]")
    page.wait_for_function("/SAVED \\d+ ROWS/.test(document.querySelector('#s-status').textContent)", timeout=8000)
    exported = page.evaluate("document.querySelector('#s-status').textContent")
    page.screenshot(path=str(OUT / "settings-alerts.png"))
    page.fill('#s-body [data-key="alert_discord"]', "")
    print(f"> CHECK ALERT ACTIONS, SEND TEST AND EXPORT ({exported}), NO-TRACKING NOTE SHOWS")
    page.fill('#s-body [data-key="alerts.cpu_temp"]', "80")
    page.click(".s-group.on .s-reset")
    armed = page.evaluate("(() => { const b = document.querySelector('.s-group.on .s-reset'), t = b.textContent; b.click(); return t; })()")
    page.wait_for_timeout(200)
    back = page.evaluate("document.querySelector('[data-key=\"alerts.cpu_temp\"]').value")
    page.fill('#s-body [data-key="alerts.cpu_temp"]', "80")
    page.click(".s-group.on .s-reset")
    page.wait_for_timeout(200)
    page.screenshot(path=str(OUT / "settings-reset.png"))
    if "CLICK AGAIN" not in armed or "CPU TEMP" not in armed or back != "90":
        raise SystemExit(f"> RESET THIS TAB WRONG {armed} {back}")
    print(f"> CHECK RESET THIS TAB ASKS FIRST ({armed}) AND PUTS CPU TEMP BACK TO {back}")
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    page.keyboard.press("?")
    page.wait_for_timeout(500)
    keys = page.evaluate("[keysOpen(), document.querySelector('#keys-body').textContent]")
    page.screenshot(path=str(OUT / "keys.png"))
    if not keys[0] or "CTRL+ALT+M" not in keys[1] or "COPY ALL SPECS" not in keys[1]:
        raise SystemExit(f"> KEY LIST WRONG {keys}")
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    if page.evaluate("keysOpen()"):
        raise SystemExit("> ESC DID NOT CLOSE THE KEY LIST")
    print("> CHECK ? OPENS THE KEY LIST AND ESC CLOSES IT")
    page.keyboard.press("Control+Alt+p")
    page.keyboard.press("Alt+s")
    page.wait_for_timeout(600)
    if page.evaluate("detailOpen() || settingsOpen()"):
        raise SystemExit("> CTRL+ALT+P OR ALT+S OPENED A PAGE")
    print("> CHECK CTRL+ALT+P AND ALT+S DO NOT OPEN PARSEC OR SETTINGS")
    page.close()
    print("> PREVIEW quality of life")
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.on("requestfailed", lambda r: print(f"> REQUEST FAILED {r.url} {r.failure}"))
    page.goto(f"{URL}?theme=blue")
    page.evaluate("cfg.snow = true; cfg.snow_when = 'always'; window._keepSnow = setInterval(() => { cfg.snow = true; cfg.snow_when = 'always'; }, 100)")
    page.wait_for_function("/ALL SYSTEMS|READY/.test(document.querySelector('#boot-text').textContent)", timeout=20000, polling=50)
    page.wait_for_function("snow.cv && !snow.cv.hidden && snow.piles.length", timeout=5000, polling=50)
    lines = page.evaluate("""(() => {
      if (!snow.cv || snow.cv.hidden) return -1;
      const c = snow.ctx, w = snow.cv.width;
      let worst = 0;
      for (const p of snow.piles) {
        const d = c.getImageData(0, Math.max(0, Math.round(p.y) - 2), w, 4).data;
        let lit = 0;
        for (let x = Math.round(p.x); x < Math.round(p.x + p.w); x++) if (d[(w * 2 + x) * 4 + 3] > 40 || d[(w * 3 + x) * 4 + 3] > 40) lit++;
        worst = Math.max(worst, lit / p.w);
      }
      return worst;
    })()""")
    page.evaluate("clearInterval(window._keepSnow)")
    if lines < 0 or lines > 0.1:
        raise SystemExit(f"> SNOW DRAWS LINES ON THE BOOT SCREEN {lines}")
    print(f"> CHECK BOOT SCREEN HAS NO SNOW LINES ({lines:.2f} OF A PANEL TOP LIT)")
    for _ in range(3):
        typed = page.evaluate("[document.querySelector('#boot-logo').textContent, document.querySelector('#boot-mem').textContent, document.querySelector('#boot-text').textContent]")
        if "PROCESSOR" not in typed[2]:
            break
        page.reload()
        page.wait_for_function("/ALL SYSTEMS|READY/.test(document.querySelector('#boot-text').textContent)", timeout=20000, polling=50)
    page.screenshot(path=str(OUT / "boot.png"))
    if typed[0] != "SYSMON" or "MB" not in typed[1] or "RYZEN 9 5900X" not in typed[2] or "RX 6900 XT" not in typed[2]:
        raise SystemExit(f"> BOOT DOES NOT NAME THE REAL PARTS {typed}")
    page.wait_for_function("boot0.tube", timeout=5000, polling=20)
    page.wait_for_function("!document.body.classList.contains('tube') && document.querySelector('#boot').classList.contains('done')", timeout=5000)
    print(f"> CHECK BOOT TYPES {len(typed[2].splitlines())} REAL PART LINES, THEN THE TUBE SWITCHES ON")
    page.wait_for_timeout(5000)
    page.evaluate("cfg.snow = true; cfg.snow_when = 'always'")
    page.wait_for_timeout(4000)
    fell = page.evaluate("[!!snow.cv && !snow.cv.hidden, snow.flakes.length, snow.piles.length, Math.max(...snow.piles.map((p) => Math.max(...p.cols)))]")
    if not fell[0] or fell[1] < 100 or fell[2] < 6 or fell[3] <= 0:
        raise SystemExit(f"> SNOW NOT FALLING OR PILING {fell}")
    page.evaluate("snow.piles.forEach((p) => p.cols.fill(0)); snow.flakes.forEach((f) => { f.y = -10 - Math.random() * 60; f.v = 420; })")
    rows_js = "(() => { const top = Math.min(...snow.piles.map((p) => p.y)); const r = {}; for (const p of snow.piles) { const k = Math.round((p.y - top) / 100); r[k] = Math.max(r[k] || 0, Math.max(...p.cols)); } return r; })()"
    try:
        page.wait_for_function(f"Object.values({rows_js}).every((v) => v > 0)", timeout=25000, polling=250)
    except Exception:
        pass
    rows = page.evaluate(rows_js)
    if len(rows) < 3 or any(v <= 0 for v in rows.values()):
        raise SystemExit(f"> SNOW ONLY LANDS ON SOME ROWS {rows}")
    print(f"> CHECK SNOW FROM THE TOP LANDS ON EVERY ROW OF PANELS {rows}")
    page.evaluate("snow.piles.forEach((p) => p.cols.fill(10 * snow.k)); lastStats.gpu.temp = 95")
    page.wait_for_timeout(2500)
    melt = page.evaluate("snow.piles.map((p) => [p.kind, +p.heat.toFixed(2), +Math.max(...p.cols).toFixed(1)])")
    gpu = next(m for m in melt if m[0] == "gpu")
    cold = [m for m in melt if not m[0]]
    if gpu[1] < 0.3 or not cold or max(c[2] for c in cold) < 9:
        raise SystemExit(f"> HOT PANELS DO NOT MELT THEIR SNOW {melt}")
    page.screenshot(path=str(OUT / "snow.png"))
    print(f"> CHECK SNOW {fell[1]} FLAKES ON {fell[2]} PANELS, HOT GPU MELTS ITS PILE {gpu}")
    page.hover("#set-btn")
    page.wait_for_timeout(500)
    hole = page.evaluate("document.getElementById('snow').style.clipPath")
    page.screenshot(path=str(OUT / "snow-tip.png"))
    page.mouse.move(960, 700)
    page.wait_for_timeout(200)
    if "evenodd" not in hole or page.evaluate("document.getElementById('snow').style.clipPath"):
        raise SystemExit(f"> SNOW DOES NOT CLEAR UNDER THE SETTINGS TIP {hole!r}")
    print("> CHECK SNOW CLEARS UNDER A HOVERED TITLE BAR BUTTON AND COMES BACK AFTER")
    page.evaluate("cfg.snow = false; applyCfg()")
    page.wait_for_timeout(300)
    if not page.evaluate("snow.cv.hidden"):
        raise SystemExit("> SNOW STAYED AFTER SWITCHING IT OFF")
    page.evaluate("cfg.tilt = true; applyCfg()")
    page.mouse.move(1560, 260)
    page.wait_for_timeout(700)
    page.mouse.move(1570, 262)
    page.wait_for_timeout(500)
    leaned = page.evaluate("tilt.panels.map((p) => [+p.rx.toFixed(2), +p.ry.toFixed(2)])")
    if not page.evaluate("document.body.classList.contains('tilt')") or max(abs(a) + abs(b) for a, b in leaned) < 1 or max(max(abs(a), abs(b)) for a, b in leaned) > 6.01:
        raise SystemExit(f"> PANELS DO NOT TILT TOWARD THE MOUSE {leaned}")
    page.screenshot(path=str(OUT / "tilt.png"))
    page.evaluate("cfg.tilt = false; applyCfg()")
    page.wait_for_timeout(300)
    if page.evaluate("[...document.querySelectorAll('#screen .panel')].some((p) => p.style.transform) || document.querySelectorAll('.sheen').length"):
        raise SystemExit("> TILT STAYED AFTER SWITCHING IT OFF")
    print(f"> CHECK PANELS TILT UP TO {max(max(abs(a), abs(b)) for a, b in leaned)} DEGREES TOWARD THE MOUSE AND FLATTEN WHEN OFF")
    if page.evaluate("document.body.classList.contains('crt') || cfg.crt_tube"):
        raise SystemExit("> CRT TUBE IS NOT OFF BY DEFAULT")
    page.evaluate("cfg.crt_tube = true; cfg.crt_strength = 70; applyCfg()")
    page.wait_for_timeout(300)
    tube = page.evaluate("[document.body.classList.contains('crt'), getComputedStyle(document.documentElement).getPropertyValue('--crt').trim(), getComputedStyle(document.querySelector('#crt')).display]")
    page.screenshot(path=str(OUT / "crt.png"))
    if tube != [True, "0.70", "block"]:
        raise SystemExit(f"> CRT TUBE DID NOT SWITCH ON {tube}")
    page.evaluate("cfg.crt_tube = false; applyCfg()")
    print("> CHECK CRT TUBE IS OFF BY DEFAULT AND SWITCHES ON AT 70%")
    page.evaluate("awayGame = () => false")
    page.wait_for_function("(() => { cfg.away_min = 1; away.input = performance.now() - 61000; return document.body.classList.contains('away'); })()", timeout=12000, polling=250)
    page.wait_for_timeout(1800)
    shown = page.evaluate("[document.querySelector('#aw-time').textContent, getComputedStyle(document.querySelector('#screen')).opacity, holo.on && holo.cv === document.querySelector('#aw-holo')]")
    page.screenshot(path=str(OUT / "away.png"))
    if not shown[0][:2].isdigit() or float(shown[1]) > 0.05 or not shown[2]:
        raise SystemExit(f"> AWAY MODE DID NOT SHOW THE CLOCK AND CARD {shown}")
    page.mouse.move(400, 400)
    page.wait_for_timeout(300)
    if page.evaluate("away.on || holo.on"):
        raise SystemExit("> MOUSE DID NOT WAKE AWAY MODE")
    print(f"> CHECK AWAY MODE SHOWS {shown[0]} WITH THE TURNING CARD, MOUSE WAKES IT")
    page.close()
    print("> PREVIEW fun effects")
    browser.close()
