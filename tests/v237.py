import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ["SYSMON_DATA"] = tempfile.mkdtemp()

import monitor
import perf

# --== WHO IS WATCHING ==--

W, cfg = monitor.WATCH, {"refresh_ms": 250, "rest_unwatched": True, "rest_hidden": True, "overlay": False, "panels": ["cpu", "gpu", "ram"]}
assert monitor.DEFAULT_CONFIG["rest_unwatched"] is True and monitor.DEFAULT_CONFIG["rest_hidden"] is True and {"rest_unwatched", "rest_hidden"} <= set(monitor.EDITABLE)
assert not monitor.watched(cfg), "nothing is watching at the start"
W["live"] = 1
assert monitor.watched(cfg)
W["live"] = 0
assert monitor.watched({**cfg, "overlay": True}), "the overlay counts as a viewer"
W["asked"] = time.time()
assert monitor.watched(cfg) and not monitor.watched(cfg, now=time.time() + 11), "a page that polls counts for 10 seconds"
W["asked"] = 0.0
monitor.FANS.set["x"] = 50
assert monitor.watched(cfg), "a held fan keeps the full pace"
monitor.FANS.set.clear()
print("WATCHERS OK")


# --== THE REST BETWEEN READINGS ==--

# -= Seconds one rest takes =-
def timed(c, wake_after=None):
    if wake_after:
        threading.Timer(wake_after, monitor.now_watching).start()
    began = time.perf_counter()
    monitor.rest(c)
    return time.perf_counter() - began

assert 1.8 < timed(cfg) < 2.6, "unwatched: one reading every two seconds"
assert timed({**cfg, "rest_unwatched": False}) < 0.6, "the setting turns the rest off"
W["live"] = 1
assert timed(cfg) < 0.6, "watched: the set pace"
W["live"] = 0
assert timed(cfg, wake_after=0.2) < 1.0, "a viewer arriving cuts the rest short"
print("REST OK")


# --== HIDDEN PANELS ==--

assert monitor.slow_panels(cfg) == {"net", "storage"} and monitor.slow_panels({**cfg, "rest_hidden": False}) == set()
assert monitor.slow_panels({**cfg, "panels": ["net", "storage", "gpu"]}) == set() and monitor.slow_panels({**cfg, "panels": ["cpu"]}) == {"net", "storage", "gpu"}
W["look"] = "disk"
assert monitor.slow_panels(cfg) == {"net"}, "a panel open in the pop-out keeps its pace"
W["look"] = None
W["phone"] = 1
assert monitor.slow_panels(cfg) == set(), "a phone sees every panel"
W["phone"] = 0
W["asked"] = time.time()
assert monitor.slow_panels(cfg) == set(), "so does the mini window"
W["asked"] = 0.0
c, calls = monitor.Collector.__new__(monitor.Collector), []
read = lambda: calls.append(1) or len(calls)
assert [c.seldom("net", {"net"}, read), c.seldom("net", {"net"}, read), c.seldom("net", set(), read), c.seldom("net", {"net"}, read)] == [1, 1, 2, 2], "the first reading is always taken"
print("HIDDEN PANELS OK")


# --== SENSOR PROGRAM NOT RUNNING ==--

from parts import hardware
began = time.perf_counter()
assert hardware.fetch_lhm("http://127.0.0.1:9/data.json", wait_out=True) is None and hardware.LHM_MISS[1] == "http://127.0.0.1:9/data.json"
first = time.perf_counter() - began
began = time.perf_counter()
assert all(hardware.fetch_lhm("http://127.0.0.1:9/data.json", wait_out=True) is None for _ in range(50)) and time.perf_counter() - began < 0.05, "a miss is not retried at once"
hardware.LHM_MISS[0] = time.time() - 1
began = time.perf_counter()
assert hardware.fetch_lhm("http://127.0.0.1:9/data.json", wait_out=True) is None and time.perf_counter() - began < 0.05, "the retry runs in the background"
for _ in range(50):
    if not hardware.LHM_MISS[2] and hardware.LHM_MISS[0] > time.time() + 1:
        break
    time.sleep(0.1)
assert not hardware.LHM_MISS[2] and hardware.LHM_MISS[0] > time.time() + 1, "a failed retry sets the next wait"
import http.server
class Fake(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"Children": []}')
    def log_message(self, *a):
        pass
web = http.server.HTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=web.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{web.server_port}/data.json"
hardware.LHM_MISS[:] = [time.time() - 1, url, False]
assert hardware.fetch_lhm(url, wait_out=True) is None
for _ in range(50):
    if not hardware.LHM_MISS[0]:
        break
    time.sleep(0.1)
assert hardware.fetch_lhm(url, wait_out=True) == {"Children": []}, "readings come back once the sensor program answers"
web.shutdown()
print(f"SENSOR WAIT OK, ONE MISS TOOK {first * 1000:.0f} MS")


# --== THE LIVE FEED ==--

env = {**os.environ, "SYSMON_DATA": tempfile.mkdtemp()}
server = subprocess.Popen([sys.executable, "monitor.py", "--demo", "--server", "--no-admin"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    perf.wait_ready(time.perf_counter(), limit=30)
    frames = perf.watch(4)
    assert 5 <= frames <= 10, f"a reading is pushed every 500 ms, got {frames} in 4 s"
finally:
    server.kill()
print("LIVE FEED OK", frames)

# --== DRIVE ACTIVITY THAT STOPS MOVING ==--

from parts.hardware import DiskActivity


class FakePdh:
    def __init__(self):
        self.opened, self.closed, self.fail, self.vals = 0, 0, 0, [5.0, 100.0, 200.0]

    def PdhOpenQueryW(self, a, b, ref):
        self.opened += 1
        ref._obj.value = self.opened
        return 0

    def PdhAddEnglishCounterW(self, query, path, c, ref):
        ref._obj.value = {"% Idle Time": 1, "Disk Read Bytes/sec": 2, "Disk Write Bytes/sec": 3}[path.rsplit("\\", 1)[1]]
        return 0

    def PdhCollectQueryData(self, query):
        return self.fail

    def PdhCloseQuery(self, query):
        self.closed += 1

    def PdhGetFormattedCounterValue(self, handle, fmt, c, ref):
        ref._obj.doubleValue = self.vals[handle.value - 1]
        return 0


def look(act):
    act.at = 0
    return act.sample(["D:"])


act, fake = DiskActivity(), FakePdh()
act.pdh = fake
act.open()
assert look(act) == {} and look(act)["D:"] == {"active": 95.0, "read": 100.0, "write": 200.0}
for n in range(DiskActivity.STUCK - 1):
    assert look(act), n
assert look(act) == {} and fake.closed == 1 and fake.opened == 2 and not act.drives, "the same busy numbers 8 times in a row restart the reader"
assert look(act) == {} and look(act)["D:"]["read"] == 100.0, "and it reads again after the restart"
fake.vals = [100.0, 0.0, 0.0]
look(act)
assert all(look(act) for n in range(30)) and fake.closed == 1, "an idle drive at zero is not stuck"
fake.fail = 0x800007D5
assert look(act) == {} and fake.closed == 2, "a failed collect restarts the reader"
print("DRIVE ACTIVITY GUARD OK")
