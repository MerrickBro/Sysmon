import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from parts import focus

# --== REPORT ==--

MB = 1048576
a = {"procs": {1: ("Sysmon.exe", 0, 100), 2: ("msedgewebview2.exe", 0, 1000), 9: ("MsMpEng.exe", 0, 5), 10: ("gone.exe", 0, 0)}, "disk": 0}
b = {"procs": {1: ("Sysmon.exe", MB, 300), 2: ("msedgewebview2.exe", MB // 2, 5000), 9: ("MsMpEng.exe", 200 * MB, 9), 11: ("new.exe", 9 * MB, 0)}, "disk": 400 * MB}
line = focus.report(a, b, {1, 2}, 25600, 3)
assert "SYSMON READ 1.5 MB, 4200 PAGE FAULTS (msedgewebview2 4000, sysmon 200)" in line, line
assert "PC PAGED IN 300 MB" in line and "ALL DISK READS 400 MB" in line and "OTHER READERS msmpeng 200.0 MB" in line, line
assert "new" not in line and "NOT MEASURED" in focus.report(a, b, {1, 2}, None, 3)
print("PASS report")

# --== WATCH ==--

lines, now, front, slept = [], [1000.0], [50], []
watch = focus.FocusWatch(lines.append, front=lambda: front[0], own=lambda: {1, 2}, take=lambda: b, sleep=slept.append, clock=lambda: now[0])
assert watch.tick() is None and not lines, "already in front at start counts as a click"
front[0] = 2
assert watch.tick() and len(lines) == 1 and slept == [3.0], lines
assert watch.tick() is None, "measured again while still in front"
front[0] = 50
watch.tick()
front[0] = 1
now[0] += 10
assert watch.tick() is None and len(lines) == 1, "measured twice within a minute"
front[0] = 50
watch.tick()
front[0] = 1
now[0] += 60
assert watch.tick() and len(lines) == 2
print("PASS watch")

# --== THIS PC ==--

snap = focus.sample()
assert os.getpid() in snap["procs"] and os.getpid() in focus.own_pids(), "own process missing from the sample"
if focus.IS_WIN:
    pages = focus.PagesIn()
    pages.mark()
    time.sleep(1)
    rate = pages.rate()
    assert rate is not None and rate >= 0, f"pages input counter gave {rate}"
    assert isinstance(focus.front_pid(), int)
    print(f"PASS live // pages in {rate:.0f} per s, {len(snap['procs'])} programs")
print("FOCUS TEST PASSED")
