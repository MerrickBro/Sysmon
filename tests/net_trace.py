# --== NET TRACE TEST ==--
import sys, time, urllib.request
from pathlib import Path
import psutil
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

n = monitor.NetWatch()
c = psutil.net_io_counters(pernic=True)
n.set_nic(max(c, key=lambda k: c[k].bytes_recv))
print("NIC IPS", len(n.nic_ips))
n.start()
time.sleep(3)
print("STATUS", n.status)
rows, st = [], n.status
# -= The trace delivers events in batches, so keep making traffic until some arrive =-
for attempt in range(10):
    urllib.request.urlopen("https://github.com").read()
    time.sleep(2)
    names = dict((p.pid, p.name()) for p in psutil.process_iter())
    rows, st = n.read(names, every=0), n.status
    print("TRY", attempt + 1, rows[:5])
    if any(r["down"] > 0 for r in rows):
        break
n.stop()
assert st == "on" and any(r["down"] > 0 for r in rows), rows
print("NET TRACE OK")
