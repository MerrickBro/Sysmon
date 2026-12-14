import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import monitor

# --== VARIABLES ==--

CSS = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
THEMES = monitor.CHOICES["theme"]
NEEDED = ["--panel", "--frame", "--track", "--text", "--bright", "--muted", "--dim", "--ok", "--warn", "--hot",
          "--glow-rgb", "--accent-rgb", "--panel-rgb", "--field", "--frame-hi", "--line"]

# --== SETTING ==--

assert monitor.DEFAULT_CONFIG["theme"] == "blue"
assert "theme" in monitor.EDITABLE and "theme" in monitor.UI_KEYS
assert monitor.clean_value("theme", "amber", "blue") == "amber"
assert monitor.clean_value("theme", "orange", "blue") == "blue", "unknown theme falls back"
assert monitor.clean_value("theme", "custom", "blue") == "custom"
for key in ("theme_main", "theme_accent"):
    assert key in monitor.EDITABLE and key in monitor.UI_KEYS, key
    assert monitor.DEFAULT_CONFIG[key].startswith("#")
assert monitor.clean_value("theme_main", " #FF8800 ", "#b0e0ff") == "#ff8800"
assert monitor.clean_value("theme_main", "red", "#b0e0ff") == "#b0e0ff", "only #rrggbb is kept"
assert monitor.clean_value("theme_main", "#fff", "#b0e0ff") == "#b0e0ff"

# --== PALETTES ==--

js_list = re.search(r"const THEMES = \[([^\]]*)\]", (ROOT / "ui" / "app.js").read_text(encoding="utf-8")).group(1)
assert [t.strip(' "') for t in js_list.split(",")] == list(THEMES), js_list
for name in [t for t in THEMES[1:] if t != "custom"]:
    block = re.search(r':root\[data-theme="%s"\] \{([^}]*)\}' % name, CSS)
    assert block, f"no palette for {name}"
    missing = [v for v in NEEDED if v + ":" not in block.group(1)]
    assert not missing, f"{name} misses {missing}"

# --== NO FIXED BLUE LEFT ==--

for f in ["app.js", "detail.js", "fx.js", "fun.js", "style.css"]:
    text = (ROOT / "ui" / f).read_text(encoding="utf-8")
    left = re.findall(r"rgba\(176, (?:224, 255|255, 224)", text)
    assert not left, f"{f} still has fixed theme colors"

print("THEMES OK", ", ".join(THEMES))
