import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor
from parts import startup
from parts.hardware import pick_name
from parts.programs import MODES

# --== SENSOR NAMES ==--

sensors = [{"group": "Temperatures", "name": "Core (Tctl/Tdie)", "value": 61}, {"group": "Clocks", "name": "Core #1", "value": 4100},
           {"group": "Clocks", "name": "Core #2", "value": 4300}, {"group": "Fans", "name": "Fan #1", "value": None}]
assert pick_name(sensors, "temp", r"tctl", r".") == "CORE (TCTL/TDIE)"
assert pick_name(sensors, "clock", agg=r"core #") == "2 CORES, FASTEST"
assert pick_name(sensors, "fan", r".") is None, "no reading, no name"
print("SENSOR NAMES OK")

# --== ALERT ACTIONS ==--

assert monitor.alert_line("GPU THROTTLE", 80.4, "°C", "Game.exe") == "GPU THROTTLE // 80°C // GAME"
assert monitor.alert_line("RAM LOAD", 93, "%", None) == "RAM LOAD // 93%"
for url, ok in [("https://discord.com/api/webhooks/1/abc", True), ("https://canary.discord.com/api/webhooks/1/abc", True),
                ("http://discord.com/api/webhooks/1/abc", False), ("https://discord.com.evil.io/api/webhooks/1", False),
                ("https://discord.com/channels/1", False), ("", False)]:
    assert monitor.discord_hook(url) is ok, url
try:
    monitor.clean_value("alert_discord", "https://example.com/hook", "")
    raise AssertionError("bad webhook saved")
except ValueError as err:
    assert "DISCORD" in str(err)
assert monitor.clean_value("alert_discord", "", "") == ""
assert monitor.clean_value("alert_run", '"C:\\Tools\\beep.bat"', "") == "C:\\Tools\\beep.bat"
for key in ("alert_run", "alert_discord", "tray_temps"):
    assert key in monitor.EDITABLE and key in monitor.DEFAULT_CONFIG, key
assert monitor.DEFAULT_CONFIG["tray_temps"] is False and monitor.DEFAULT_CONFIG["alert_discord"] == ""

posted, ran = [], []
monitor.discord_post = lambda url, line: posted.append(line)
monitor.subprocess.Popen = lambda cmd, env=None, cwd=None: ran.append((cmd, env["SYSMON_LINE"], env["SYSMON_APP"]))
monitor.TOAST["send"] = lambda title, body: None
monitor.TOAST["last"].clear()
cfg = {"alert_toasts": False, "alert_run": "beep.ps1", "alert_discord": "https://discord.com/api/webhooks/1/abc"}
assert monitor.alert_toast("CPU TEMP", 92, 90, "°C", "game.exe", 5000, cfg) is None, "no toast when only actions are on"
time.sleep(0.3)
assert posted == ["CPU TEMP // 92°C // GAME"], posted
assert ran and ran[0][0][:3] == ["powershell", "-NoProfile", "-File"] and ran[0][1] == posted[0] and ran[0][2] == "game.exe", ran
assert monitor.alert_toast("CPU TEMP", 95, 90, "°C", "game.exe", 5100, cfg) is None
time.sleep(0.2)
assert len(posted) == 1, "not twice in ten minutes"
print("ALERT ACTIONS OK")

# --== EFFICIENCY MODE ==--

assert MODES.set(None, "chrome.exe", "eco")["ok"] and MODES.view()["chrome.exe"] == "eco"
assert MODES.set(None, "chrome.exe", "normal")["ok"] and "chrome.exe" not in MODES.view()
assert MODES.set(None, "csrss.exe", "eco")["error"] == "WINDOWS NEEDS THIS ONE AS IT IS"
assert MODES.set(None, "svc:Spooler", "low")["ok"] is False
assert MODES.set(None, "x.exe", "turbo")["ok"] is False
print("EFFICIENCY MODE OK")

# --== STARTUP LIST ==--

assert startup.rate(None, 0) is None
assert startup.rate(1500, 0) == "HIGH" and startup.rate(10, 4 * 2**20) == "HIGH"
assert startup.rate(400, 0) == "MEDIUM" and startup.rate(10, 400 * 2**10) == "MEDIUM" and startup.rate(10, 1000) == "LOW"
assert startup.is_on({}, "x") and startup.is_on({"x": bytes([2] + [0] * 11)}, "x") and not startup.is_on({"x": bytes([3] + [0] * 11)}, "x")
assert startup.exe_of('"C:\\Program Files\\Steam\\steam.exe" -silent').lower().endswith("steam.exe")
got = startup.items(demo=True)
ons = [r["on"] for r in got["items"]]
assert got["ok"] and ons == sorted(ons, reverse=True), "on first"
first = got["items"][0]["id"]
assert startup.toggle(first, False, demo=True)["on"] is False
assert next(r for r in startup.items(demo=True)["items"] if r["id"] == first)["on"] is False
startup.toggle(first, True, demo=True)
assert startup.toggle("nope|x", False, demo=True)["ok"] is False
print("STARTUP LIST OK")
