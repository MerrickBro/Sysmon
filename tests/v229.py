import os
import sys
import tempfile
import json
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SYSMON_DATA"] = tempfile.mkdtemp()

import monitor
from parts import fps as fpsmod

# --== FRAME TIME ==--

steady = [(i * 0.01, 10.0) for i in range(1, 400)]
assert fpsmod.find_stutters(steady) == [], "steady frames have no stutter"
hitch = steady[:200] + [(2.05, 45.0), (2.06, 30.0)] + [(2.1 + i * 0.01, 10.0) for i in range(200)] + [(4.5, 60.0)]
got = fpsmod.find_stutters(hitch)
assert got == [(2.05, 45.0), (4.5, 60.0)], got
assert fpsmod.find_stutters([(0.1, 50.0), (0.2, 10.0)]) == [], "not enough frames to judge"
slow = [(i * 0.05, 50.0) for i in range(1, 100)]
assert fpsmod.find_stutters(slow) == [], "a steady 20 fps is slow, not stuttering"
tr = fpsmod.FrameTrace()
tr.take("game.exe", hitch)
v = tr.view()
assert v["app"] == "game.exe" and len(v["cols"]) == 240 and v["worst"] == 60.0 and v["now"] == 60.0, v
assert len(v["stutters"]) == 2 and v["stutters"][-1] == {"ago": 0.0, "ms": 60.0}
assert 90 < v["avg"] < 100 and v["low01"] < 20 <= v["low1"] <= 100, v
assert max(c for c in v["cols"] if c is not None) == 60.0, "a column keeps its worst frame"
tr.take("game.exe", hitch)
assert len(tr.q) == len(hitch), "the same frames are not taken twice"
tr.take("game.exe", [(70.0, 9.0)])
assert len(tr.q) == 1, "frames older than a minute are dropped"
tr.take("other.exe", [(1.0, 9.0)])
assert tr.app == "other.exe" and len(tr.q) == 1, "a new app starts a new trace"
assert fpsmod.FrameTrace().view() == {"app": None, "cols": [], "stutters": []}
print("FRAME TRACE OK")

# --== FOLLOWED APP ==--

r = fpsmod.FpsReader.__new__(fpsmod.FpsReader)
import threading
r.lock, r.trace, r.seen = threading.Lock(), fpsmod.FrameTrace(), {7: ("game.exe", 0)}
r.frames = {(7, "a"): deque(steady[:50]), (7, "b"): deque(steady[:300]), (9, "a"): deque([(1.0, 99.0)])}
r.follow(7)
assert len(r.trace.q) == 300 and r.trace.app == "game.exe"
r.frames[(7, "b")].extend(steady[300:310])
r.follow(7)
assert len(r.trace.q) == 310, "only new frames are added"
print("FOLLOW OK")

# --== VIEW AND SETTING ==--

assert monitor.DEFAULT_CONFIG["frame_time"] is True and "frame_time" in monitor.EDITABLE and "frame_time" in monitor.UI_KEYS
monitor.STATE["demo"] = True
monitor.STATE.pop("fps", None)
demo = monitor.frames_view()
assert len(demo["cols"]) == 240 and 1 <= len(demo["stutters"]) <= 3 and demo["app"] == "game.exe", demo["stutters"]
monitor.CFG["frame_time"] = False
assert monitor.frames_view() == {"cols": [], "stutters": []}
monitor.CFG["frame_time"] = True
print("FRAMES VIEW OK")

# --== ALL READINGS ==--

tally = monitor.Tally()
tally.reset(now=500)
tally.add({"cpu.temp": 60, "fps": 100})
tally.add({"cpu.temp": 80, "fps": 140})
tally.add({"cpu.temp": 70})
rows = {r["key"]: r for r in tally.view()["rows"]}
assert rows["cpu.temp"] == {"key": "cpu.temp", "min": 60, "max": 80, "avg": 70, "now": 70}, rows
assert rows["fps"]["now"] is None and rows["fps"]["max"] == 140, "a reading that stops keeps its numbers"
assert tally.view()["since"] == 500
tally.reset(now=900)
assert tally.view() == {"since": 900, "rows": []}
print("ALL READINGS OK")

# --== CORE TEMPERATURES ==--

sens = lambda name, value, group="Temperatures": {"group": group, "name": name, "value": value, "raw": ""}
intel = [sens("CPU Core #2", 61.24), sens("CPU Core #1", 58), sens("CPU Core #1 Distance to TjMax", 42), sens("Core Max", 70), sens("CPU Package", 66), sens("P-Core #3", 64), sens("CPU Core #4", 99, "Load"), sens("CPU Core #5", None)]
assert monitor.core_temps(intel) == [58, 61.2, 64], monitor.core_temps(intel)
ryzen = [sens("Core (Tctl/Tdie)", 62), sens("CCD1 (Tdie)", 60)]
assert monitor.core_temps(ryzen) == [], "one temperature is not a per-core list"
assert monitor.DEFAULT_CONFIG["cores_card"] is True and "cores_card" in monitor.UI_KEYS
print("CORE TEMPERATURES OK")

# --== GAME HISTORY ==--

from parts import games as gamesmod
from parts import battery as battmod

gpath = Path(os.environ["SYSMON_DATA"]) / "games.json"
gm = gamesmod.Games(gpath)
snap = lambda fps, kinds=None, gpu=70: {"kinds": kinds if kinds is not None else {"game.exe": "game", "chrome.exe": "app"}, "fps": {"apps": [{"name": "game.exe", "fps": fps}, {"name": "chrome.exe", "fps": 60}]}, "gpu": {"temp": gpu}, "titles": {"game.exe": "My Game"}}
t = 10000.0
gm.tick(snap(100), t)
for i in range(1, 201):
    gm.tick(snap(20 if i <= 10 else 100, gpu=70 + (i == 50) * 9), t + i)
v = gm.view(30, now=t + 200)
assert len(v["games"]) == 1 and v["games"][0]["name"] == "game.exe" and v["games"][0]["live"] and v["games"][0]["title"] == "My Game", v
assert v["games"][0]["secs"] == 200 and v["games"][0]["avg"] == 96 and v["games"][0]["under30"] == 5.0 and v["games"][0]["gpu"] == 79, v["games"][0]
assert v["games"][0]["low1"] == 20, "1% low comes from the slowest seconds"
gm.tick(snap(0, kinds={}), t + 230)
assert "game.exe" in gm.open, "a short gap keeps the session open"
gm.tick(snap(0, kinds={}), t + 300)
assert not gm.open and len(gm.sessions) == 1 and json.loads(gpath.read_text())[0]["secs"] == 200
gm.tick(snap(100), t + 400)
gm.tick(snap(100), t + 404)
gm.tick(snap(0, kinds={}), t + 500)
assert len(gm.sessions) == 1, "a session under a minute is not kept"
gm.tick(snap(100), t + 9000)
assert gm.open["game.exe"]["secs"] == 5.0, "a long pause between readings adds at most 5 seconds"
again = gamesmod.Games(gpath)
v = again.view(30, name="game.exe", now=t + 600)
assert v["count"] == 1 and len(v["sessions"]) == 1 and v["sessions"][0]["avg"] == 96.0
assert again.view(30, now=t + 86400 * 40)["games"] == [], "outside the range"
demo = gamesmod.Games(gpath)
demo.fake()
assert [g["title"] for g in demo.view(30)["games"]][0] == "Roblox" and len(demo.view(7)["games"]) >= 1
assert monitor.DEFAULT_CONFIG["game_history"] is True and "game_history" in monitor.EDITABLE
print("GAME HISTORY OK")

# --== BATTERIES ==--

text = '﻿[{"name":"Xbox Wireless Controller","pct":80},{"name":"Headset","pct":130},{"name":"","pct":5},{"name":"Mouse","pct":"9"},{"name":"Mouse","pct":40},{"oops":1}]'
assert battmod.parse_devices(text) == [{"name": "Mouse", "pct": 9}, {"name": "Xbox Wireless Controller", "pct": 80}], battmod.parse_devices(text)
assert battmod.parse_devices("not json") == [] and battmod.parse_devices('{"name":"x","pct":5}') == [] and battmod.parse_devices("") == []
asked = []
b = battmod.Batteries(ask=lambda: asked.append(1) or [{"name": "Pad", "pct": 50}])
b.laptop = lambda: []
assert b.read(now=1000, wait=True) == [{"name": "Pad", "pct": 50}]
b.read(now=1100, wait=True)
assert len(asked) == 1, "asked every five minutes, not every reading"
b.read(now=1400, wait=True)
assert len(asked) == 2
boom = battmod.Batteries(ask=lambda: 1 / 0)
boom.laptop = lambda: []
assert boom.read(now=1, wait=True) == [] and boom.busy is False, "a failed read is not fatal"

hist2 = monitor.History.__new__(monitor.History)
hist2.alerts, hist2.lock = [], threading.Lock()
cfg = {"alerts": {"battery_low": 15}, "alert_toasts": False}
low = lambda pct, plugged=False: {"batteries": [{"name": "Mouse", "pct": pct, "plugged": plugged}]}
monitor.LOW_BATT.clear()
assert monitor.battery_watch(low(40), cfg, 1, hist2) == []
assert monitor.battery_watch(low(12), cfg, 2, hist2) == ["Mouse"] and monitor.battery_watch(low(11), cfg, 3, hist2) == [], "told once"
assert monitor.battery_watch(low(18), cfg, 4, hist2) == [] and monitor.battery_watch(low(12), cfg, 5, hist2) == [], "not again until it is charged"
assert monitor.battery_watch(low(60), cfg, 6, hist2) == [] and monitor.battery_watch(low(10), cfg, 7, hist2) == ["Mouse"]
monitor.LOW_BATT.clear()
assert monitor.battery_watch(low(5, plugged=True), cfg, 8, hist2) == [] and monitor.battery_watch(low(5), {"alerts": {"battery_low": 0}}, 9, hist2) == []
assert [a["name"] for a in hist2.alerts] == ["BATTERY LOW", "BATTERY LOW"]
assert monitor.DEFAULT_CONFIG["alerts"]["battery_low"] == 15 and monitor.DEFAULT_CONFIG["batteries"] is True
print("BATTERIES OK")

# --== PANELS ==--

every = monitor.DEFAULT_CONFIG["panels"]
assert every == ["clock", "fps", "procs", "cpu", "gpu", "ram", "net", "storage"] and "panels" in monitor.EDITABLE and "panels" in monitor.UI_KEYS
assert monitor.clean_value("panels", "gpu, CPU , nope", every) == ["cpu", "gpu"], "known names, in screen order"
assert monitor.clean_value("panels", ["ram"], every) == ["ram"]
assert monitor.clean_value("panels", "", every) == every and monitor.clean_value("panels", ["x"], every) == every, "never an empty screen"
print("PANELS OK")


# --== FANS ==--

from parts import hardware
hw = [{"kind": "board", "sensors": [{"group": "Fans", "name": "Fan #1", "value": 980.4}, {"group": "Fans", "name": "Fan #2", "value": 0.0}, {"group": "Fans", "name": "Fan #3", "value": None},
                                    {"group": "Controls", "name": "Fan Control #1", "value": 41.6, "id": "/lpc/x/control/0"}, {"group": "Temperatures", "name": "Fan #1", "value": 30}]},
      {"kind": "gpu", "sensors": [{"group": "Fans", "name": "Fan", "value": 1200}, {"group": "Controls", "name": "GPU Fan", "value": 55}]}]
assert hardware.all_fans(hw) == [{"name": "Fan #1", "rpm": 980, "pct": 42, "ctl": "/lpc/x/control/0"}, {"name": "Fan #2", "rpm": 0, "pct": None, "ctl": None}, {"name": "GPU Fan", "rpm": 1200, "pct": 55, "ctl": None}], hardware.all_fans(hw)
hist3 = monitor.History.__new__(monitor.History)
hist3.alerts, hist3.lock = [], threading.Lock()
on = {"alert_fan": True, "alert_toasts": False}
fan = lambda rpm, temp: {"cpu": {"temp": temp}, "gpu": {"temp": 40}, "fans": [{"name": "Fan #1", "rpm": rpm, "pct": None}]}
monitor.FAN_SEEN.clear()
assert monitor.fan_watch(fan(0, 90), on, 0, hist3) == [] and monitor.fan_watch(fan(0, 90), on, 60, hist3) == [], "a fan never seen spinning is left alone"
assert monitor.fan_watch(fan(900, 90), on, 70, hist3) == [] and monitor.fan_watch(fan(0, 50), on, 80, hist3) == [] and monitor.fan_watch(fan(0, 50), on, 200, hist3) == [], "resting while cool is fine"
assert monitor.fan_watch(fan(0, 75), on, 210, hist3) == [] and monitor.fan_watch(fan(0, 75), on, 225, hist3) == [] and monitor.fan_watch(fan(0, 75), on, 231, hist3) == ["Fan #1"]
assert monitor.fan_watch(fan(0, 75), on, 300, hist3) == [], "told once"
assert monitor.fan_watch(fan(800, 75), on, 310, hist3) == [] and monitor.fan_watch(fan(0, 75), on, 320, hist3) == [] and monitor.fan_watch(fan(0, 75), on, 341, hist3) == ["Fan #1"]
assert monitor.fan_watch(fan(0, 95), {"alert_fan": False}, 400, hist3) == [] and not monitor.FAN_SEEN
assert [a["name"] for a in hist3.alerts] == ["FAN STOPPED", "FAN STOPPED"] and monitor.DEFAULT_CONFIG["alert_fan"] is False
print("FANS OK")


# --== FAN CONTROL ==--

import tempfile
from parts.fans import FanControl
FanControl.FILE = Path(tempfile.mkdtemp()) / "fans_set.json"
fc, sent = FanControl(), []
fc.send = lambda url, sid, value: sent.append((sid, value)) or True
known, lhm = {"/a/control/0", "/a/control/1"}, "http://localhost:8085/data.json"
locked, free = {"fan_control": False, "lhm_url": lhm}, {"fan_control": True, "lhm_url": lhm}
assert monitor.DEFAULT_CONFIG["fan_control"] is False and "fan_control" not in monitor.EDITABLE, "only the unlock question turns it on"
assert fc.apply("/a/control/0", 50, locked, known)["ok"] is False and sent == [], "locked means nothing is sent"
assert fc.apply("/other/sensor", 50, free, known)["ok"] is False and sent == [], "only fans from the last reading"
assert fc.apply("/a/control/0", 5, free, known) == {"ok": True, "pct": 30} and sent[-1] == ("/a/control/0", 30), "never under the floor"
assert fc.apply("/a/control/1", 250, free, known)["pct"] == 100
assert json.loads(FanControl.FILE.read_text()) == ["/a/control/0", "/a/control/1"]
assert fc.apply("/a/control/1", None, free, known)["ok"] and sent[-1] == ("/a/control/1", None) and list(fc.set) == ["/a/control/0"]
fc.checked = True
cool = {"lhm": True, "cpu": {"temp": 60}, "gpu": {"temp": 70}}
assert fc.tick(cool, free) is None and fc.set
assert fc.tick({**cool, "gpu": {"temp": 86}}, free) == "hot" and not fc.set and sent[-1] == ("/a/control/0", None), "heat hands the fans back"
fc.apply("/a/control/0", 40, free, known)
assert fc.tick(cool, locked) == "locked" and not fc.set
fc.apply("/a/control/0", 40, free, known)
assert fc.release(free, "CLOSING") == ["/a/control/0"] and json.loads(FanControl.FILE.read_text()) == []
fc.apply("/a/control/0", 40, free, known)
fc.send = lambda url, sid, value: False
assert fc.release(free) == ["/a/control/0"] and fc.set, "a fan LHM did not take back stays on the list"
again, sent2 = FanControl(), []
again.send = lambda url, sid, value: sent2.append((sid, value)) or True
assert again.tick({"lhm": False}, free) is None and sent2 == [], "waits for LHM"
assert again.tick(cool, free) == "left" and sent2 == [("/a/control/0", None)] and json.loads(FanControl.FILE.read_text()) == [], "a crash is undone at the next start"
monitor.STATE["demo"], monitor.STATE["stats"] = True, {"fans": [{"ctl": "/demo/control/0"}]}
saved = []
monitor.save_key = lambda k, v: (saved.append((k, v)), monitor.CFG.__setitem__(k, v))
assert monitor.fans_post({"act": "unlock"})["ok"] is False and saved == [], "no unlock without the agreed words"
assert monitor.fans_post({"act": "set", "id": "/demo/control/0", "pct": 60})["ok"] is False
assert monitor.fans_post({"act": "unlock", "agree": "I UNDERSTAND"})["ok"] and saved == [("fan_control", True)]
assert monitor.fans_post({"act": "set", "id": "/demo/control/0", "pct": 60}) == {"ok": True, "pct": 60} and monitor.FANS.set == {"/demo/control/0": 60}
assert monitor.fans_post({"act": "lock"})["on"] is False and not monitor.FANS.set and monitor.CFG["fan_control"] is False
monitor.STATE["demo"] = False
print("FAN CONTROL OK")


# --== KEEP AWAY, MACHINE SWITCHES ==--

from parts import bloat


class FakeReg:
    HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, REG_DWORD, REG_BINARY, KEY_SET_VALUE = "HKCU", "HKLM", 4, 3, 2
    store = {}

    class Key:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    @classmethod
    def CreateKeyEx(cls, hive, path, res=0, access=0):
        cls.store.setdefault((hive, path), {})
        return cls.Key((hive, path))

    @classmethod
    def OpenKey(cls, hive, path):
        if (hive, path) not in cls.store:
            raise OSError("no key")
        return cls.Key((hive, path))

    @classmethod
    def SetValueEx(cls, h, name, res, kind, value):
        cls.store[h.path][name] = (value, kind)

    @classmethod
    def QueryValueEx(cls, h, name):
        if name not in cls.store[h.path]:
            raise OSError("no value")
        return cls.store[h.path][name]

    @classmethod
    def DeleteValue(cls, h, name):
        if name not in cls.store[h.path]:
            raise FileNotFoundError(name)
        del cls.store[h.path][name]

    @staticmethod
    def EnumKey(h, i):
        raise OSError("no more")


bloat.winreg, saved_kept = FakeReg, {}
bloat.SAVE[0] = lambda key, value: (saved_kept.update({key: value}), bloat.CFG.__setitem__(key, value))
DSH = ("HKLM", "SOFTWARE\\Policies\\Microsoft\\Dsh")
assert bloat.hive_of("HKLM\\SOFTWARE\\X") == ("HKLM", "SOFTWARE\\X") and bloat.hive_of("Software\\X") == ("HKCU", "Software\\X")
done = bloat.keep_away(bloat.BY_KEY["widgets"], [])
assert FakeReg.store[DSH]["AllowNewsAndInterests"] == (0, 4) and done[-1] == ["HKLM\\SOFTWARE\\Policies\\Microsoft\\Dsh", "AllowNewsAndInterests", 4, None], done
assert bloat.keep_away(bloat.BY_KEY["widgets"], []) == [], "nothing to do twice"
bloat.CFG["bloat_kept"] = {"widgets": done}
assert bloat.let_back("widgets")["ok"] and "AllowNewsAndInterests" not in FakeReg.store[DSH] and saved_kept["bloat_kept"] == {}
FakeReg.store[DSH]["AllowNewsAndInterests"] = (1, 4)
bloat.CFG["bloat_kept"] = {"widgets": [], "nope": []}
assert bloat.refresh_kept() and FakeReg.store[DSH]["AllowNewsAndInterests"] == (0, 4) and saved_kept["bloat_kept"]["widgets"][0][3] == 1, "an older keep away gains the new switch"
assert not bloat.refresh_kept()
assert bloat.let_back("widgets")["ok"] and FakeReg.store[DSH]["AllowNewsAndInterests"] == (1, 4), "let back restores what was there"
bloat.CFG["bloat_kept"] = {}
print("KEEP AWAY MACHINE SWITCHES OK")


# --== SLEEP WHILE HIDDEN ==--

loads = []
sl = monitor.Sleeper(load=loads.append, url="http://127.0.0.1:8790/")
off, on = {"sleep_hidden": False}, {"sleep_hidden": True, "sleep_after_s": 30}
assert monitor.DEFAULT_CONFIG["sleep_hidden"] is False and monitor.LIMITS["sleep_after_s"] == (10, 600)
assert sl.tick(off, False, 0) is False and sl.tick(off, False, 500) is False and loads == [], "off means never"
assert sl.tick(on, False, 1000) is False and sl.tick(on, False, 1029) is False and loads == []
assert sl.tick(on, True, 1030) is False and sl.tick(on, False, 1040) is False and sl.tick(on, False, 1069) is False, "being seen starts the wait again"
assert sl.tick(on, False, 1070) is True and loads == ["http://127.0.0.1:8790/sleep.html"]
assert sl.tick(on, False, 5000) is True and len(loads) == 1, "sleeps once"
assert sl.tick(on, True, 5002) is False and loads[-1] == "http://127.0.0.1:8790/?noboot"
sl.tick(on, False, 6000); sl.tick(on, False, 6031)
assert sl.asleep and sl.tick(off, False, 6033) is False and loads[-1].endswith("?noboot"), "turning the setting off wakes it"
sl.url = "http://127.0.0.1:8790/?nolive"
sl.set(True)
assert loads[-1] == "http://127.0.0.1:8790/sleep.html" and sl.wake() and loads[-1] == "http://127.0.0.1:8790/?nolive&noboot"
def broken(url):
    raise RuntimeError("window gone")
bad = monitor.Sleeper(load=broken, url="http://x/")
assert bad.set(True) is False and bad.asleep is False
assert monitor.sleep_post(True)["ok"] is False, "no window, no sleep"
assert (Path(monitor.UI_DIR) / "sleep.html").exists() and "<script" not in (Path(monitor.UI_DIR) / "sleep.html").read_text()
assert monitor.window_seen() is True
print("SLEEP WHILE HIDDEN OK")


# --== CASE FANS OFF ==--

assert FanControl.can_stop("System Fan #2") and FanControl.can_stop("Fan #3") and not FanControl.can_stop("CPU Fan") and not FanControl.can_stop("Pump Fan") and not FanControl.can_stop("GPU Fan 1")
assert not FanControl.can_stop("Fan #1", cpu_fan="FAN #1") and not FanControl.can_stop("") and not FanControl.can_stop("AIO Pump") and not FanControl.can_stop("CPU OPT")
off, orders = FanControl(), []
off.checked = True
off.send = lambda url, sid, value: orders.append((sid, value)) or True
ok = {"fan_control": True, "lhm_url": "http://127.0.0.1:1/data.json"}
assert off.apply("/c/1", 0, ok, {"/c/1"}) == {"ok": True, "pct": 30}, "0 is the floor unless the fan may stop"
assert off.apply("/c/1", 0, ok, {"/c/1"}, stop=True) == {"ok": True, "pct": 0} and orders[-1] == ("/c/1", 0) and off.apply("/c/1", 10, ok, {"/c/1"}, stop=True)["pct"] == 30
off.apply("/c/1", 0, ok, {"/c/1"}, stop=True)
warm = {"lhm": True, "cpu": {"temp": 70}, "gpu": {"temp": 60}}
assert off.tick(warm, ok) is None and off.tick({**warm, "cpu": {"temp": 76}}, ok) == "hot" and not off.set and orders[-1] == ("/c/1", None), "a stopped fan is handed back at 75"
off.apply("/c/1", 40, ok, {"/c/1"})
assert off.tick({**warm, "cpu": {"temp": 80}}, ok) is None, "running fans keep the 85 limit"
off.release(ok)
monitor.STATE["demo"], monitor.CFG["fan_control"] = True, True
monitor.STATE["stats"] = {"fans": [{"ctl": "/demo/control/0", "name": "CPU Fan", "stop": False}, {"ctl": "/demo/control/1", "name": "Fan #2", "stop": True}]}
assert monitor.fans_post({"act": "set", "id": "/demo/control/0", "pct": 0})["pct"] == 30 and monitor.fans_post({"act": "set", "id": "/demo/control/1", "pct": 0})["pct"] == 0
assert monitor.fans_post({"act": "set", "id": "/nope", "pct": 0})["ok"] is False
monitor.FANS.release(monitor.CFG, demo=True)
monitor.CFG["fan_control"] = False
seen = monitor.DemoCollector(monitor.CFG).collect()["fans"]
assert [f["stop"] for f in seen] == [False, True, False, False, False], seen
watch_cfg = {"alert_fan": True}
monitor.FAN_SEEN.clear()
told = []
class Quiet:
    def event(self, *a):
        told.append(a)
spin = {"cpu": {"temp": 72}, "gpu": {"temp": 40}, "fans": [{"name": "Fan #2", "rpm": 900, "manual": None}]}
stop = {"cpu": {"temp": 72}, "gpu": {"temp": 40}, "fans": [{"name": "Fan #2", "rpm": 0, "manual": 0}]}
monitor.fan_watch(spin, watch_cfg, 0, Quiet())
assert monitor.fan_watch(stop, watch_cfg, 10, Quiet()) == [] and monitor.fan_watch(stop, watch_cfg, 100, Quiet()) == [] and not told, "a fan switched off on purpose is not a stopped-fan alert"
print("CASE FANS OFF OK")
