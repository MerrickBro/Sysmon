import os
import sys
import tempfile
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
