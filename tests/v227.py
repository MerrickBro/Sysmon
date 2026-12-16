import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import monitor
from parts import overlay as ov

# --== SETTINGS KEYS ==--

KEYS = ("overlay", "overlay_show", "overlay_hotkey", "overlay_corner", "overlay_size", "overlay_items")
for key in KEYS:
    assert key in monitor.EDITABLE and key in monitor.DEFAULT_CONFIG, key
    assert key not in monitor.PROFILE_KEYS, f"{key} would change with profiles"
d = monitor.DEFAULT_CONFIG
assert d["overlay"] is False, "off until turned on"
assert d["overlay_show"] == "game" and d["overlay_hotkey"] == "ctrl+alt+o" and d["overlay_corner"] == "tl" and d["overlay_size"] == 100
assert d["overlay_items"] == ["fps", "cpu", "gpu", "ram"]
assert monitor.CHOICES["overlay_show"] == ("game", "hotkey") and monitor.CHOICES["overlay_corner"] == ("tl", "tr", "bl", "br")
assert monitor.LIMITS["overlay_size"] == (75, 150)
assert "overlay_hotkey" in monitor.RESTART_KEYS and not set(KEYS[:2] + KEYS[3:]) & monitor.RESTART_KEYS
assert monitor.clean_value("overlay_items", "ping, FPS ,junk,cpu,cpu", d["overlay_items"]) == ["fps", "cpu", "ping"]
assert monitor.clean_value("overlay_items", [], d["overlay_items"]) == []
assert monitor.clean_value("overlay_size", 400, 100) == 150 and monitor.clean_value("overlay_size", 10, 100) == 75
assert monitor.clean_value("overlay_corner", "middle", "tl") == "tl"
assert monitor.parse_combo(d["overlay_hotkey"]) == [0x11, 0x12, ord("O")]
assert "hotkey_loop(api, win, move, profile, overlay=None)" in (ROOT / "monitor.py").read_text(encoding="utf-8")
print("SETTINGS KEYS OK")

# --== WHEN IT SHOWS ==--

on = {"overlay": True, "overlay_show": "game"}
assert not ov.wanted({"overlay": False, "overlay_show": "game"}, True, False), "off means off"
assert ov.wanted(on, True, False) and not ov.wanted(on, False, False)
assert not ov.wanted(on, True, True), "the hotkey hides it during a game"
key = {"overlay": True, "overlay_show": "hotkey"}
assert not ov.wanted(key, True, False) and ov.wanted(key, False, True) and ov.wanted(key, True, True)
kinds = {"game.exe": "game", "chrome.exe": "app", "Sysmon.exe": "self"}
assert ov.is_game("GAME.EXE", kinds) and not ov.is_game("chrome.exe", kinds) and not ov.is_game(None, kinds) and not ov.is_game("game.exe", None)
print("WHEN IT SHOWS OK")

# --== READINGS ==--

snap = {"fps": {"fps": 143.6, "status": "on"}, "cpu": {"load": 23.4, "temp": 61}, "gpu": {"load": 97, "temp": 79}, "ram": {"load": 39.2},
        "net": {"ping": [{"name": "ROUTER", "ms": 1.2}, {"name": "1.1.1.1", "ms": 13.4}]}}
warn, hot = {"cpu": 70, "gpu": 75}, {"cpu": 85, "gpu": 85}
rows = ov.rows(snap, ov.ITEMS, warn, hot)
assert [r[0] for r in rows] == ["FPS", "CPU", "GPU", "RAM", "PING"]
assert rows[0][1] == [("144", "bright")] and rows[1][1] == [("23%", "bright"), ("61°", "text")]
assert rows[2][1][1] == ("79°", "warn") and rows[3][1] == [("39%", "bright")] and rows[4][1] == [("13 ms", "bright")]
gone = ov.rows({"fps": {"status": "off"}, "gpu": None, "net": {"ping": [{"name": "1.1.1.1", "ms": None}]}}, ov.ITEMS)
assert gone[0][1] == [("--", "bright")] and gone[2][1] == [("--", "bright")] and gone[4][1] == [("LOST", "hot")]
assert ov.rows({}, ["ram"]) == [("RAM", [("--%", "bright")])]
assert ov.heat("cpu", 90, warn, hot) == "hot" and ov.heat("cpu", None, warn, hot) == "text"
print("READINGS OK")

# --== LOOK ==--

css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
blue, amber = ov.palette(css, "blue"), ov.palette(css, "amber")
assert blue["text"] == (0xb0, 0xe0, 0xff) and amber["text"] == (0xff, 0xc4, 0x6b) and amber["hot"] == (0xff, 0x7a, 0x88)
assert ov.palette(css, "custom", "#40a0ff")["bright"] == (0x40, 0xa0, 0xff) and ov.palette(css, "nope")["text"] == blue["text"]
four = ov.rows(snap, ["fps", "cpu", "gpu", "ram"], warn, hot)
small, big = ov.image(four, 75, "tl", blue), ov.image(four, 150, "tl", blue)
assert small.mode == "RGBA" and big.size[0] > small.size[0] * 1.6 and big.size[1] > small.size[1] * 1.6
img = ov.image(four, 100, "tl", blue)
a = img.getchannel("A")
assert a.getpixel((0, 0)) == 0 and a.getpixel((img.size[0] - 1, img.size[1] - 1)) == 0, "see-through edges"
assert max(a.tobytes()) == 255, "solid text"
soft = sum(1 for v in a.tobytes() if 0 < v < 200)
assert soft > 200, "a soft shadow around the text"
assert ov.image([], 100, "tl", blue).size[0] >= 1
right = ov.image(four, 100, "tr", blue)


# -= Rightmost and leftmost columns with solid ink in a picture =-
def ink(pic):
    al = pic.getchannel("A")
    cols = [x for x in range(pic.size[0]) if any(al.getpixel((x, y)) == 255 for y in range(pic.size[1]))]
    return cols[0], cols[-1]


assert ink(right)[1] > ink(img)[1] - 4 and right.size == img.size, "right corners line the values up on the right"
raw = ov.bgra(img)
assert len(raw) == img.size[0] * img.size[1] * 4
print("LOOK OK")

# --== PLACE ==--

mon = {"x": 1920, "y": 0, "w": 2560, "h": 1440}
assert ov.spot(mon, "tl", 160, 120) == (1936, 16) and ov.spot(mon, "tr", 160, 120) == (1920 + 2560 - 176, 16)
assert ov.spot(mon, "bl", 160, 120) == (1936, 1440 - 136) and ov.spot(mon, "br", 160, 120) == (4480 - 176, 1304)
print("PLACE OK")

# --== STAYS ON THIS PC ==--

src = (ROOT / "parts" / "overlay.py").read_text(encoding="utf-8")
main = (ROOT / "monitor.py").read_text(encoding="utf-8")
part = main[main.index("# --== IN-GAME OVERLAY ==--"):main.index("# --== MINI STRIP ==--")]
for text in (src, part):
    assert not re.search(r"urllib|socket|http|requests|webhook", text), "the overlay must not go online"
assert "0x20" in part and "0x8000000" in part and "0x80000" in part, "click-through, no focus, layered"
assert "OVERLAY_KEYS & set(changed)" in main
print("NO NETWORK OK")

# --== SETTINGS SCREEN ==--

js = (ROOT / "ui" / "settings.js").read_text(encoding="utf-8")
display = js[js.index('["DISPLAY", ['):js.index('["SPEED", [')]
for key in KEYS:
    assert f'["{key}",' in display, key
assert display.index('["overlay",') < display.index('["phone_view",'), "overlay rows sit above the phone card"
assert 'overlay: "IN-GAME OVERLAY"' in js and "EXCLUSIVE FULLSCREEN" in js
assert '"ticks"' in display and 'kind === "ticks"' in js and "syncTicks" in js
for word in ("WHEN A GAME IS RUNNING", "ONLY WITH THE HOTKEY", "TOP LEFT", "TOP RIGHT", "BOTTOM LEFT", "BOTTOM RIGHT"):
    assert word in display, word
ex = (ROOT / "config.example.json").read_text(encoding="utf-8")
readme = (ROOT / "README.md").read_text(encoding="utf-8")
for key in KEYS:
    assert f'"{key}"' in ex and f"`{key}`" in readme, key
assert "Ctrl+Alt+O" in readme
print("SETTINGS SCREEN OK")
