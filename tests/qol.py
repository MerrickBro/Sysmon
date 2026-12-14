import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

# --== WINDOWS NOTIFICATIONS ==--

sent = []
monitor.TOAST["send"] = lambda title, body: sent.append((title, body))
monitor.TOAST["last"].clear()
cfg = {"alert_toasts": False}
assert monitor.DEFAULT_CONFIG["alert_toasts"] is False and "alert_toasts" in monitor.EDITABLE
assert monitor.alert_toast("CPU TEMP", 92, 90, "°C", "game.exe", 1000, cfg) is None, "off by default"
cfg["alert_toasts"] = True
got = monitor.alert_toast("CPU TEMP", 92.4, 90, "°C", "game.exe", 1000, cfg)
assert got == ("CPU AT 92°C", "Over your 90°C alert. Top user: GAME."), got
assert monitor.alert_toast("CPU TEMP", 95, 90, "°C", "game.exe", 1300, cfg) is None, "not twice in ten minutes"
assert monitor.alert_toast("CPU TEMP", 95, 90, "°C", None, 1700, cfg)[1] == "Over your 90°C alert.", "again after ten minutes"
assert monitor.toast_text("CPU THROTTLE", 95, 0, "°C TCTL", "x.exe")[0] == "CPU THROTTLING"
assert monitor.toast_text("DRIVE C: FULL", 98, 97, "%", None) == ("DRIVE C: 98% FULL", "Over your 97% alert.")
assert monitor.toast_text("RAM LOAD", 93, 90, "%", None)[0] == "RAM AT 93%"
time.sleep(0.2)
assert len(sent) == 2, sent
print("WINDOWS NOTIFICATIONS OK")

# --== ONE PER ALERT ==--

sent.clear()
monitor.TOAST["last"].clear()
hist = monitor.History.__new__(monitor.History)
hist.alerts, hist.open, hist.closing = [], {}, {}
snap = {"cpu": {"temp": 93, "users": [{"name": "game.exe"}]}, "gpu": {}, "ram": {}}
for t in range(0, 20, 2):
    hist.check(snap, {"alerts": {"cpu_temp": 90}, "alert_toasts": True}, 5000 + t)
time.sleep(0.2)
assert [x[0] for x in sent] == ["CPU AT 93°C"], sent
print("ONE NOTIFICATION PER ALERT OK")

# --== SETTINGS VIEW AND RANGE ==--

monitor.list_monitors = lambda: []
view = monitor.settings_view()
assert view["defaults"]["detail_range"] == "1m" and view["defaults"]["alerts"]["cpu_temp"] == 90, "defaults for reset a tab"
assert set(view["defaults"]) == set(monitor.EDITABLE)
assert "hotkey" in monitor.UI_KEYS and "profile_hotkey" in monitor.UI_KEYS, "key list shows the real hotkeys"
print("SETTINGS DEFAULTS OK")
