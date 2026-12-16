import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SCRATCH = Path(tempfile.mkdtemp())
os.environ["SYSMON_DATA"] = str(SCRATCH)

import monitor

sent = []
monitor.TOAST["send"] = lambda title, body: sent.append((title, body))
monitor.list_monitors = lambda: []

# --== SETTINGS ==--

for key, default in (("alert_offline", True), ("alert_ip", False), ("alert_new_net", False)):
    assert monitor.DEFAULT_CONFIG[key] is default and key in monitor.EDITABLE, key
print("ALERT SWITCHES OK")

# --== CONNECTION LOST ==--

ping = lambda router, far: [{"name": "ROUTER", "fails": router}, {"name": "1.1.1.1", "fails": far}]
assert monitor.offline_for(ping(0, 0)) is None
assert monitor.offline_for(ping(9, 0)) is None, "router alone does not count"
assert monitor.offline_for(ping(0, 3)) is None, "not yet"
assert monitor.offline_for(ping(0, 6)) == 6, "modem down, router up"
assert monitor.offline_for([{"name": "ROUTER", "fails": 5}]) == 5, "router is all there is"
assert monitor.offline_for([{"name": "1.1.1.1"}]) is None and monitor.offline_for([]) is None, "demo has no count"
hist = monitor.History.__new__(monitor.History)
hist.alerts, hist.open, hist.closing = [], {}, {}
snap = lambda far: {"cpu": {}, "gpu": {}, "ram": {}, "net": {"ping": ping(0, far)}}
cfg = {"alerts": {}, "alert_toasts": True, "alert_offline": True}
for t in range(8):
    hist.check(snap(t), cfg, 9000 + t)
assert [a["name"] for a in hist.alerts] == ["CONNECTION LOST"] and hist.alerts[0]["peak"] == 7, hist.alerts
hist.check(snap(0), cfg, 9020)
assert hist.alerts[0]["end"], "ends when a ping answers"
hist.alerts, hist.open, hist.closing = [], {}, {}
hist.check(snap(30), {**cfg, "alert_offline": False}, 9100)
assert not hist.alerts, "switch off means no alert"
time.sleep(0.2)
assert sent == [("CONNECTION LOST", "No reply from the internet for 4 seconds.")], sent
print("CONNECTION LOST OK")

# --== PUBLIC IP ==--

assert monitor.trace_ip("fl=1\nip=203.0.113.9\nts=1") == "203.0.113.9"
assert monitor.trace_ip("ip=<b>nope</b>") is None and monitor.trace_ip("") is None
import threading
hist.lock = threading.Lock()
logged = []
monitor.log = lambda line: logged.append(line)
answers = iter(["203.0.113.9", "203.0.113.9", None, "198.51.100.7"])
watch = monitor.IpWatch(fetch=lambda: next(answers))
sent.clear()
on = {"alert_ip": True, "alert_toasts": True, "alert_discord": ""}
assert watch.tick({"alert_ip": False}, 1000, hist) is None and watch.at == 0, "off never asks"
assert watch.tick(on, 1000, hist) is None, "first answer is only learned"
assert watch.tick(on, 1010, hist) is None and watch.at == 1000, "waits ten minutes"
assert watch.tick(on, 1700, hist) is None and watch.tick(on, 2400, hist) is None, "same address, then no answer"
assert watch.tick(on, 3100, hist) == "198.51.100.7"
time.sleep(0.2)
assert hist.alerts[-1]["name"] == "PUBLIC IP CHANGED" and hist.alerts[-1]["app"] is None and hist.alerts[-1]["end"]
assert sent == [("PUBLIC IP CHANGED", "Your internet address is new. Was 203.0.113.9, now 198.51.100.7.")], sent
assert not any("203.0" in x or "198.51" in x for x in logged), "the address never reaches the log"
assert monitor.alert_line("PUBLIC IP CHANGED", None, "", None) == "PUBLIC IP CHANGED", "nor Discord"
print("PUBLIC IP OK")

# --== NEW PROGRAM ONLINE ==--

seen = monitor.NetSeen(SCRATCH / "net_seen.json")
users = lambda *names: [{"name": n, "down": 10, "up": 0} for n in names]
on = {"alert_new_net": True, "alert_toasts": False}
before = len(hist.alerts)
assert seen.tick(users("chrome.exe"), {"alert_new_net": False}, 1, hist) == [] and not seen.loaded, "off reads nothing"
assert seen.tick(users("chrome.exe", "SYSTEM", "PID 44", "svc:Dnscache"), on, 2, hist) == [] and len(hist.alerts) == before, "first run only learns"
assert json.loads((SCRATCH / "net_seen.json").read_text()) == ["chrome.exe"]
assert seen.tick(users("chrome.exe") + [{"name": "idle.exe", "down": 0, "up": 0}], on, 3, hist) == [], "no traffic, no alert"
assert seen.tick(users("Chrome.exe", "odd.exe"), on, 4, hist) == ["odd.exe"]
assert hist.alerts[-1]["name"] == "NEW PROGRAM ONLINE" and hist.alerts[-1]["app"] == "odd.exe"
again = monitor.NetSeen(SCRATCH / "net_seen.json")
assert again.tick(users("odd.exe", "chrome.exe"), on, 5, hist) == [], "remembered after a restart"
assert again.tick(users("third.exe"), on, 6, hist) == ["third.exe"]
print("NEW PROGRAM ONLINE OK")

# --== SETTINGS FILE ==--

monitor.downloads_dir = lambda: SCRATCH / "dl"
monitor.CFG.update({"obs_password": "hunter2", "parsec_watch": "someone", "alert_discord": "https://discord.com/api/webhooks/1/abc", "snow": False})
out = monitor.export_settings()
body = json.loads((SCRATCH / "dl" / out["file"]).read_text())
assert out["ok"] and body["sysmon_settings"] == 1 and body["config"]["snow"] is False
assert not set(body["config"]) & monitor.LOCAL_KEYS and "hunter2" not in json.dumps(body) and "someone" not in json.dumps(body), "private values stay out"
assert monitor.LOCAL_KEYS <= set(monitor.EDITABLE)
monitor.CFG.update({"snow": True, "alert_run": "", "phone_view": False})
body["config"].update({"alert_run": "C:\\evil.exe", "phone_view": True, "presentmon": "C:\\evil.exe", "anim_fps": "fast", "made_up": 1, "theme": "amber"})
path = SCRATCH / "in.json"
path.write_text(json.dumps(body))
got = monitor.import_settings(path)
assert got["ok"] and "snow" in got["changed"] and "theme" in got["changed"], got
assert monitor.CFG["snow"] is False and monitor.CFG["theme"] == "amber"
assert monitor.CFG["alert_run"] == "" and monitor.CFG["phone_view"] is False and "evil" not in str(monitor.CFG["presentmon"]), "a file cannot set a program or open the phone view"
assert {"alert_run", "phone_view", "presentmon", "anim_fps", "made_up"} <= set(got["skipped"]), got["skipped"]
path.write_text("{}")
assert monitor.import_settings(path)["error"] == "NOT A SYSMON SETTINGS FILE"
path.write_text("not json")
assert monitor.import_settings(path)["error"] == "COULD NOT READ THAT FILE"
assert monitor.pick_settings()["ok"] is False, "no window, no pick"
print("SETTINGS FILE OK")
