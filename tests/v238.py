import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SYSMON_DATA"] = tempfile.mkdtemp()

import monitor
from parts import health

# --== RECORDING ==--

path = Path(tempfile.mkdtemp()) / "health.json"
h, cfg, t0 = health.Health(path), {"health_log": True}, time.mktime((2026, 6, 1, 12, 0, 0, 0, 0, -1))
idle = {"cpu": {"load": 4, "temp": 40}, "gpu": {"load": 2, "temp": 35}, "ram": {"used": 6 * 2**30, "total": 32 * 2**30, "procs": 200}, "fps": {"fps": None},
        "disks": [{"mount": "C:\\", "health": {"model": "Disk A", "life": 96, "hours": 100, "written": 5e12, "temp": 40}}, {"mount": "E:\\", "health": None}]}
busy = {**idle, "cpu": {"load": 80, "temp": 75}}
h.tick(idle, {"health_log": False}, t0)
assert not h.days, "off records nothing"
for i in range(59):
    h.tick(idle, cfg, t0 + i)
day = h.days[health.day_of(t0)]
assert "cpu" not in day and day["drives"]["C:"]["life"] == 96 and "E:" not in day["drives"], "idle figures wait for a minute of idle; drives are noted at once"
for i in range(60, 100):
    h.tick(idle, cfg, t0 + i)
assert day["cpu"] == [1600.0, 40] and day["gpu"][1] == 40 and day["ram"] == [240.0, 40] and day["ram_total"] == 32 and day["procs"] == [8000.0, 40], day
h.tick(busy, cfg, t0 + 100)
h.tick(idle, cfg, t0 + 101)
assert day["cpu"][1] == 40, "a busy moment restarts the idle minute"
h.tick({**idle, "fps": {"fps": 60}}, cfg, t0 + 200)
assert h.idle_from is None, "a game on screen is not idle"
h.boots([(t0 - 86400, 23.4), (t0, 25.0), (t0, 0.2), (t0, 99999)], 9, now=t0)
assert h.days[health.day_of(t0 - 86400)]["boot"] == 23.4 and day["boot"] == 25.0 and day["startups"] == 9
h.save()
again = health.Health(path)
assert again.days[health.day_of(t0)]["cpu"] == [1600.0, 40], "the days come back from the file"
print("RECORDING OK")


# --== TRENDS ==--

v = h.view(now=t0)
assert v["cpu"]["now"] == 40.0 and v["cpu"]["weeks"] == 1 and v["cpu"]["up"] is False and v["days"] == 2 and v["last_boot"] == [25.0, health.day_of(t0)] and v["drives"][0]["wear"] is None, v
thin = health.Health(Path(tempfile.mkdtemp()) / "h.json")
thin.days[health.day_of(t0)] = {"cpu": [400.0, 10]}
assert thin.view(now=t0)["cpu"]["now"] is None, "a day with few idle samples does not count"
f = health.Health(Path(tempfile.mkdtemp()) / "h.json")
f.fake(now=t0)
v = f.view(now=t0)
assert len(v["cpu"]["series"]) == 12 and v["cpu"]["up"] and v["boot"]["up"] and not v["ram"]["up"] and not v["gpu"]["up"] and v["days"] == 84, v
c = v["drives"][0]
assert c["letter"] == "C:" and c["life"] == 96.0 and 0.2 < c["wear"] < 0.5 and c["years"] > 10 and v["drives"][1]["life"] is None and v["startups"] == [14, 11]
told = f.drifted(now=t0)
assert len(told) == 2 and told[0].startswith("CPU IDLE TEMPERATURE +") and f.drifted(now=t0) == [] and len(f.drifted(now=t0 + 8 * 86400)) >= 1, "each figure is told once a week"
del f.days[health.day_of(t0 - 30 * 86400)]
assert len(f.view(now=t0)["cpu"]["series"]) == 12
f.days = {health.day_of(t0 - i * 86400): {"boot": 20} for i in range(500)}
f.save()
assert len(f.days) == health.KEEP_DAYS
print("TRENDS OK")


# --== BOOT LOG ==--

assert health.read_boots(lambda: "1797000000 23456\nnoise\n1797100000 31000\n\n1797 x\n") == [(1797000000, 23.456), (1797100000, 31.0)]
assert health.read_boots(lambda: 1 / 0) == []
real = health.read_boots()
assert isinstance(real, list) and all(len(r) == 2 for r in real)
print(f"BOOT LOG OK, {len(real)} STARTS ON THIS MACHINE {real[:3]}")


# --== SWITCHES ==--

assert monitor.DEFAULT_CONFIG["health_log"] is True and monitor.DEFAULT_CONFIG["alert_health"] is False and {"health_log", "alert_health"} <= set(monitor.EDITABLE)
monitor.CFG["health_log"] = False
assert monitor.health_view() == {"off": True}
monitor.CFG["health_log"] = True
assert "cpu" in monitor.health_view()
print("SWITCHES OK")
