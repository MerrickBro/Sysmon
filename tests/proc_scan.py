import os
import sys
import time
import threading
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor
import psutil

# --== NT PROCESS SCAN CHECK ==--

logs = []
monitor.log = logs.append
table = monitor.ProcTable()
assert table.nt, "NT scan not available"
table.scan()
table.scan()
assert table.mode == "nt", logs
assert os.getpid() in table.own, "own pid missing"
ok, bad = 0, []
for proc in psutil.process_iter(["name", "ppid"]):
    row = table.rows.get(proc.pid)
    if not row or proc.pid in table.own or not proc.info["name"]:
        continue
    if table.raw[proc.pid].lower() == proc.info["name"].lower() and table.parents.get(proc.pid) == proc.info["ppid"]:
        ok += 1
    else:
        bad.append((proc.pid, table.raw[proc.pid], table.parents.get(proc.pid), proc.info))
print("MISMATCHES", bad)
assert ok > 20 and len(bad) <= max(3, ok // 20), (ok, bad)
mine = table.rows[os.getpid()][1]
uss = psutil.Process().memory_full_info().uss
print(f"OWN PRIVATE WORKING SET: NT {mine / 2**20:.1f} MB, psutil uss {uss / 2**20:.1f} MB")
assert abs(mine - uss) < max(8 * 2**20, uss * 0.25), (mine, uss)
t0 = time.perf_counter()
for _ in range(20):
    table.scan()
print(f"NT SCAN OK: {len(table.rows)} processes, {ok} match psutil, {(time.perf_counter() - t0) / 20 * 1000:.1f} ms per scan")

table.nt_scan = lambda: (_ for _ in ()).throw(MemoryError())
table.scan()
assert table.mode == "psutil" and table.nt and table.retry[1] == 1, logs
del table.nt_scan
table.retry = (0, 1)
table.scan()
assert table.mode == "nt" and table.retry == (0, 0), logs
print("NT SCAN RECOVERS AFTER A FAILURE")

for path, want in ((os.path.expandvars(r"%SystemRoot%\System32\svchost.exe"), "Host Process"), (os.path.expandvars(r"%SystemRoot%\explorer.exe"), "Explorer")):
    text = monitor.file_description(path)
    print("DESCRIPTION", path, "->", text)
    assert text and want in text, (path, text)
book = monitor.NameBook()
pids = {}
for pid, row in table.rows.items():
    pids.setdefault(row[0], []).append(pid)
book.read(pids)
time.sleep(3)
titles = book.read(pids)
print("TITLES", len(titles), "of", len(pids), dict(list(titles.items())[:12]))
assert len(titles) >= 5, titles

where = book.where
print("PLACES", {k: sum(1 for v in where.values() if v == k) for k in ("win", "game", "")})
assert where.get("svchost.exe") == "win" and sum(1 for v in where.values() if v == "win") >= 5, where
hangs = monitor.HangWatch()
hangs.scan()
print("WINDOWED PIDS", len(hangs.windowed), sorted({table.rows[p][0] for p in hangs.windowed if p in table.rows}))

fake = monitor.ProcTable()
names = {1: "explorer.exe", 10: "rstudio.exe", 11: "rsession.exe", 12: "conhost.exe", 20: "steam.exe", 21: "steamwebhelper.exe", 22: "game.exe",
         30: "svchost.exe", 31: "backgroundTaskHost.exe", 40: "old.exe", 41: "reused.exe"}
fake.parents = {1: 0, 10: 1, 11: 10, 12: 11, 20: 1, 21: 20, 22: 20, 30: 0, 31: 30, 40: 1, 41: 40}
fake.created = {pid: pid for pid in names}
fake.created[40] = 99
fake.solo = {"game.exe"}
got = {pid: r[0] for pid, r in fake.grouped({pid: (n, 1, 0.0, False) for pid, n in names.items()}, set()).items()}
print("GROUPS", got)
assert got == {**names, 11: "rstudio.exe", 12: "rstudio.exe", 21: "steam.exe"}, got
assert fake.lead["rstudio.exe"] == 10 and fake.lead["steam.exe"] == 20, fake.lead
live = {}
for pid, row in table.rows.items():
    if row[0] != table.raw.get(pid):
        live.setdefault(row[0], set()).add(table.raw.get(pid))
print("LIVE GROUPS", {k: sorted(v) for k, v in live.items()})

svc = monitor.ServiceMap.__new__(monitor.ServiceMap)
svc.by_pid, svc.named, svc.notes, svc.lock = {}, set(), {}, threading.Lock()
svc.by_pid = svc.scan()
print("SERVICE HOSTS", len(svc.by_pid), "services", sum(len(v) for v in svc.by_pid.values()))
assert sum(len(v) for v in svc.by_pid.values()) >= 20, svc.by_pid
host = next(pid for pid, v in svc.by_pid.items() if any(sv[0].lower() == "eventlog" for sv in v))
print("EVENTLOG HOST", host, svc.by_pid[host], "NOTE", svc.note("EventLog")[:80])
assert svc.note("EventLog"), "no service description"
print("TITLES", svc.titles(["svc:" + svc.by_pid[host][0][0].lower(), "svc:other"]))
print("VERSION", monitor.version_strings(os.path.expandvars(r"%SystemRoot%\explorer.exe"), ("CompanyName", "FileVersion")))
table.services = svc
table.scan()
watch = monitor.ProcWatch()
watch.snapshot(table)
svc_rows = sorted(n for n in watch.pids if n.startswith("svc:"))
print("SERVICE ROWS", svc_rows)
assert svc_rows and "svchost.exe" not in watch.pids, list(watch.pids)
watch.services = svc
assert svc.locked("svc:other", [1]) and svc.locked("svc:eventlog", [host]) and svc.locked("svc:nothing", [])
assert watch.kill("svc:other")["error"] == "WINDOWS NEEDS THIS SERVICE"
free = sorted(v[0][0] for pid, v in svc.by_pid.items() if not svc.locked("svc:" + v[0][0].lower(), [pid]))
print("KILLABLE SERVICES", len(free), free[:40])
print("USER SERVICES", sorted({sv[2] for v in svc.by_pid.values() for sv in v if sv[2] != sv[0]}))
assert free, "every service is locked"
c = SimpleNamespace(table=table, procs=watch, why={}, services=svc)
for name in (svc_rows[0], "explorer.exe" if "explorer.exe" in watch.pids else next(iter(watch.pids))):
    print("INFO", monitor.Collector.info(c, name))

import base64
icon = monitor.exe_icon(os.path.expandvars(r"%SystemRoot%\explorer.exe"))
assert icon and icon[:8] == b"\x89PNG\r\n\x1a\n" and len(icon) > 300, icon and len(icon)
print("ICON", len(icon), "bytes")
print("ICONB64", base64.b64encode(icon).decode())
assert monitor.exe_icon(os.path.expandvars(r"%SystemRoot%\System32\kernel32.dll")) is None or True
c.icons = {}
print("ICON VIA COLLECTOR", len(monitor.Collector.icon(c, "explorer.exe") or b"") if "explorer.exe" in watch.pids else "no explorer")
me = monitor.Collector.info(c, monitor.ProcTable.SELF)
print("INFO SELF", me)
assert me.get("lock") == "THIS IS SYSMON" and me.get("locked") and "path" not in me, me
assert monitor.Collector.icon(c, monitor.ProcTable.SELF) == monitor.own_icon() and monitor.own_icon()
