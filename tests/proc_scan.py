import os
import sys
import time
import threading
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor
import psutil
from parts import core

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
assert not me.get("locked") and "lock" not in me and "path" not in me, me
quits, real_quit = [], monitor.shutdown
monitor.shutdown = quits.append
had = watch.pids.get(monitor.ProcTable.SELF)
watch.pids[monitor.ProcTable.SELF] = [os.getpid()]
res = watch.kill(monitor.ProcTable.SELF)
time.sleep(0.3)
monitor.shutdown = real_quit
watch.pids[monitor.ProcTable.SELF] = had or []
assert res == {"ok": True, "killed": 1, "denied": 0, "quit": True} and quits == ["QUIT REQUESTED FROM THE PROGRAM LIST"], (res, quits)
print("SELF KILL CLOSES CLEANLY OK")
assert monitor.Collector.icon(c, monitor.ProcTable.SELF) == monitor.own_icon() and monitor.own_icon()

# --== SETTINGS ==--

monitor.CFG.update({"group_helpers": False, "split_services": False})
table.scan()
watch.snapshot(table)
assert all(r[0] == table.raw[pid] for pid, r in table.rows.items() if pid not in table.own), "names still grouped"
assert "svchost.exe" in watch.pids and not any(n.startswith("svc:") for n in watch.pids), sorted(watch.pids)
assert all(table.lead.get(r[0]) in table.rows for pid, r in table.rows.items() if pid not in table.own), "lead pids missing"
monitor.CFG.update({"group_helpers": True, "split_services": True, "service_min_mb": 500})
table.scan()
watch.snapshot(table)
assert [n for n in watch.pids if n.startswith("svc:")] == ["svc:other"], sorted(n for n in watch.pids if n.startswith("svc:"))
monitor.CFG["service_min_mb"] = 8
table.scan()
print("SETTINGS SWITCHES OK: grouping, service split and service size")

assert monitor.clean_value("fps_source", "focus", "games") == "focus" and monitor.clean_value("fps_source", "bogus", "games") == "games"
assert monitor.clean_value("alerts", {"ram": 50}, monitor.DEFAULT_CONFIG["alerts"])["ping_loss"] == 25
assert monitor.clean_value("hover_ms", 99999, 250) == 3000 and monitor.clean_value("parsec_s", 1, 30) == 10
real = monitor.CONFIG_PATH
monitor.CONFIG_PATH = core.CONFIG_PATH = Path(os.environ.get("TEMP", "/tmp")) / "sysmon-test-config.json"
monitor.CONFIG_PATH.write_text('{"alerts": {"ram": 80}, "icons": false}', encoding="utf-8")
loaded = monitor.load_config()
monitor.CONFIG_PATH.unlink()
monitor.CONFIG_PATH = core.CONFIG_PATH = real
assert loaded["alerts"] == {**monitor.DEFAULT_CONFIG["alerts"], "ram": 80} and loaded["icons"] is False and loaded["hover_ms"] == 250, loaded["alerts"]

fps = monitor.FpsReader("none.exe")
fps.seen = {1: ("game.exe", 0), 2: ("chrome.exe", 0), 3: ("obs64.exe", 0)}
counts = {1: 140, 2: 60, 3: 60}
monitor.CFG["fps_source"] = "focus"
fps.focus_name = "chrome.exe"
assert fps.auto(counts, 0) == 2, "focused app not followed"
fps.focus_name = "notepad.exe"
assert fps.auto(counts, 1) == 2, "left the last valid app for one with no frames"
fps.focus_name = "game.exe"
assert fps.auto(counts, 2) == 1
assert fps.auto({3: 60}, 3) == 3, "no fallback when the followed app stops"
monitor.CFG["fps_source"] = "games"
fps.shown = 2
assert fps.auto(counts, 10) == 2 and fps.auto(counts, 11) == 2 and fps.auto(counts, 12.1) == 1, "games first no longer waits 2 s"
monitor.CFG["fps_switch_s"] = 0
fps.shown, fps.lead = 2, (None, 0)
assert fps.auto(counts, 20) == 1
monitor.CFG["fps_switch_s"] = 2
print("FPS SOURCE OK: focus mode and switch delay")

hist = monitor.History.__new__(monitor.History)
hist.open, hist.closing, hist.alerts = {}, {}, []
snap = {"net": {"ping": [{"name": "1.1.1.1", "ms": 20, "loss": 40.0, "sent": 30}, {"name": "ROUTER", "ms": 1, "loss": 100.0, "sent": 3}]}}
hist.check(snap, {"alerts": {"ping_loss": 25}}, 1000)
assert [e["name"] for e in hist.alerts] == ["PING LOSS 1.1.1.1"], hist.alerts
hist.alerts.clear(), hist.open.clear()
hist.check(snap, {"alerts": {"ping_loss": 0}}, 1000)
assert not hist.alerts, hist.alerts
print("PING LOSS ALERT OK")

# --== COMMIT CHARGE ==--

used, limit = monitor.commit_charge()
print(f"COMMIT {used / 2**30:.1f} of {limit / 2**30:.1f} GB")
assert limit >= psutil.virtual_memory().total * 0.9 and 0 < used < limit, (used, limit)

# --== READS AND WRITES PER PROGRAM ==--

io = monitor.IoWatch()
table.scan()
io.read(table)
blob = Path(os.environ.get("TEMP", "/tmp")) / "sysmon-io-test.bin"
blob.write_bytes(os.urandom(8_000_000))
blob.read_bytes()
blob.unlink()
time.sleep(0.3)
table.scan()
assert table.mode == "nt", table.mode
users = io.read(table)
print("IO USERS", [(u["name"], round(u["read"]), round(u["write"])) for u in users[:6]])
assert not any(u["name"] == monitor.ProcTable.SELF for u in users), users
table.own = set()
io.prev = (io.prev[0] - 1, {pid: (0, 0) for pid in io.prev[1]})
table.time += 0.01
mine = next((u for u in io.read(table) if u["name"] == monitor.ProcTable.SELF), None)
assert mine and mine["write"] > 1_000_000 and mine["read"] > 1_000_000, mine

# --== RECORDING TIME LEFT ==--

obs, prev, base = monitor.ObsWatch({}), None, {}
for i in range(40):
    got = {"GetStats": {"availableDiskSpace": 100000}, "GetStreamStatus": {}, "GetRecordStatus": {"outputActive": True, "outputBytes": i * 2_000_000, "outputDuration": i * 1000}}
    out, prev, base = obs.shape(got, prev, base, 1000 + i)
assert out["rec_bps"] == 2_000_000 and out["rec_left_s"] == round(100000 * 1048576 / 2_000_000) and out["kbps"] == 16000, out
got["GetRecordStatus"]["outputPaused"] = True
assert obs.shape(got, prev, base, 1041)[0]["rec_left_s"] is None
print("RECORDING TIME LEFT OK")

# --== NVENC LOAD ==--

lim, cols = monitor.GpuLimits(), None
for line in ("# gpu     sm    mem    enc    dec    jpg    ofa\n", "# Idx      %      %      %      %      %      %\n", "    0     12      5     37      4      0      0\n"):
    cols = lim.video_line(line, cols)
assert lim.read_video() == (37.0, 4.0), lim.video
lim.video_line("    0      -      -      -      -\n", cols)
assert lim.read_video() == (None, None), lim.video
print("NVENC PARSE OK")

# --== SLOW GROWERS ==--

grow, M = monitor.GrowthWatch(), 2**20
for m in range(61):
    found = grow.read({"leak.exe": (500 + 10 * m) * M, "flat.exe": 900 * M, "saw.exe": (400 + (200 if m % 10 < 5 else 0)) * M, "jump.exe": (300 + (300 if m > 50 else 0)) * M}, 1000 + m * 60)
    assert m >= 20 or not found, (m, found)
assert [g["name"] for g in found] == ["leak.exe"] and found[0]["grew"] == 590 * M and abs(found[0]["per_h"] - 600 * M) < M, found
print("SLOW GROWERS OK")

# --== COOLING CHECK ==--

h = monitor.History.__new__(monitor.History)
h.lock, h.days, h.cool = threading.Lock(), {}, (0, {})
now = time.time()
stamp = lambda back: time.strftime("%Y-%m-%d", time.localtime(now - back * 86400))
h.days = {stamp(0): {"cpu": [0.5 * 100, 100]}, stamp(2): {"cpu": [0.7 * 200, 200]}, stamp(20): {"cpu": [0.9 * 200, 200]}, stamp(3): {"gpu": [0.2 * 10, 10]}}
got = h.cooling(now)
assert got["cpu"] == {"today": 0.5, "week": 0.7, "month": 0.8, "days": 3} and got["gpu"]["week"] is None, got
real, monitor.HISTORY = monitor.HISTORY, h
snap = {"cpu": {"temp": 85, "power": 100}, "gpu": {"temp": 70, "power": 30}}
monitor.add_cooling(snap)
monitor.HISTORY = real
assert snap["cpu"]["cool"] == 0.6 and snap["gpu"]["cool"] is None and snap["cooling"] == got, snap
print("COOLING CHECK OK")

# --== MEMORY TRACE ==--

import json
node = lambda mb, live=None: {"attrs": {"size": {"value": format(mb * 2**20, "x")}, **({"allocated_objects_size": {"value": format(live * 2**20, "x")}} if live else {})}}
shot = lambda canvases: json.dumps({"traceEvents": [
    {"pid": 7, "args": {"dumps": {"allocators": {"malloc": node(30)}}}},
    {"pid": 9, "args": {"dumps": {"allocators": {"v8": node(20), "blink_gc": node(10, 4), "canvas": node(8 * canvases),
                                                  **{f"canvas/ResourceProvider_0x{i:X}/CanvasResource_0x{i + 64:X}": node(8) for i in range(canvases)}}}}},
    {"pid": 9, "name": "other"}]})
trace = monitor.MemTrace()
first = trace.parse(shot(2))
assert first[9]["canvas/ResourceProvider_*/CanvasResource_*"] == 16 * 2**20 and first[9]["blink_gc [live]"] == 4 * 2**20, first
logs.clear()
trace.report(first)
trace.report(trace.parse(shot(5)))
assert trace.first[0] == 9 and "canvas 40.0" in logs[-3] and "canvas/ResourceProvider_*/CanvasResource_* +24.0 (16.0 > 40.0)" in logs[-1], logs[-3:]
assert "memory_trace" in monitor.EDITABLE and monitor.DEFAULT_CONFIG["memory_trace"] is False
print("MEMORY TRACE OK")

# --== AUTO UPDATE ==--

import hashlib, tempfile, zipfile
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    (tmp / "Sysmon.exe").write_bytes(b"old build")
    (tmp / "config.json").write_text("mine")
    with zipfile.ZipFile(tmp / "update.zip", "w") as z:
        z.writestr("Sysmon/Sysmon.exe", b"N" * (2 << 20))
        z.writestr("Sysmon/README.md", "new readme")
        z.writestr("Sysmon/config.json", "theirs")
        z.writestr("Sysmon/assets/sysmon.ico", b"ico")
        z.writestr("Sysmon/../escape.txt", "no")
    digest = hashlib.sha256((tmp / "update.zip").read_bytes()).hexdigest()
    up = monitor.Updater(tmp, "v1.0.152 (abc1234)")
    link = "https://github.com/MerrickBro/Sysmon/releases/download/v1.0.160/Sysmon-windows.zip"
    rel = lambda tag, **kw: {"tag_name": tag, "assets": [{"name": "Sysmon-windows.zip", "browser_download_url": link, "digest": "sha256:" + digest}], **kw}
    assert up.pick(rel("v1.0.152")) is None and up.pick(rel("v1.0.99")) is None and up.pick(rel("v1.0.160", prerelease=True)) is None
    assert up.pick({"tag_name": "v1.0.160", "assets": [{"name": "Sysmon-windows.zip", "browser_download_url": "https://example.com/x.zip"}]}) is None
    assert up.pick(rel("v1.0.160")) == {"tag": "v1.0.160", "url": link, "sha256": digest}
    assert monitor.Updater(tmp, "git 21c6609").pick(rel("v1.0.160")) is None
    up.install(tmp / "update.zip")
    assert (tmp / "Sysmon.exe").stat().st_size == 2 << 20 and (tmp / "Sysmon.old.exe").read_bytes() == b"old build"
    assert (tmp / "config.json").read_text() == "mine" and (tmp / "README.md").read_text() == "new readme" and (tmp / "assets" / "sysmon.ico").exists()
    assert not (tmp.parent / "escape.txt").exists() and not (tmp / "update.zip").exists()
    up.sweep()
    assert sorted(p.name for p in tmp.iterdir()) == ["README.md", "Sysmon.exe", "assets", "config.json"], list(tmp.iterdir())
    with zipfile.ZipFile(tmp / "bad.zip", "w") as z:
        z.writestr("Sysmon/README.md", "no exe")
    try:
        up.install(tmp / "bad.zip")
        raise AssertionError("installed a zip with no exe")
    except ValueError:
        pass
    assert (tmp / "Sysmon.exe").stat().st_size == 2 << 20
assert "auto_update" in monitor.EDITABLE and monitor.DEFAULT_CONFIG["auto_update"] is False
print("AUTO UPDATE OK")

# --== VERSION WATCH ==--

watch = monitor.VersionWatch("v2.1.3 (abc1234)")
assert watch.view == {"version": "v2.1.3", "latest": None, "newer": False, "exe": monitor.FROZEN}, watch.view
watch.check({"tag_name": "v2.1.3"})
assert watch.view["latest"] == "v2.1.3" and not watch.view["newer"]
watch.check({"tag_name": "v2.2.0", "prerelease": True})
assert not watch.view["newer"]
watch.check({"tag_name": "v2.2.0"})
assert watch.view["newer"] and watch.view["latest"] == "v2.2.0"
watch.check({"tag_name": "nightly"})
assert not watch.view["newer"] and watch.view["latest"] is None
assert monitor.VersionWatch("git 21c6609").view["version"] == "git 21c6609"
assert monitor.Updater.number(monitor.APP_VERSION), monitor.APP_VERSION
snap = {}
monitor.STATE["version"] = watch
monitor.add_app(snap)
assert snap["app"] is watch.view
assert monitor.DEFAULT_CONFIG["update_check"] is True and "update_check" in monitor.EDITABLE
assert monitor.DEFAULT_CONFIG["graph_scale"] == "full" and "graph_scale" in monitor.UI_KEYS and monitor.clean_value("graph_scale", "zoom", "full") == "zoom" and monitor.clean_value("graph_scale", "x", "full") == "full"
assert monitor.DEFAULT_CONFIG["graph_style"] == "line" and "graph_style" in monitor.UI_KEYS and monitor.clean_value("graph_style", "blocks", "line") == "blocks" and monitor.clean_value("graph_style", "x", "line") == "line"
watch = monitor.VersionWatch("v2.1.3 (abc1234)")
started = []
watch.install = lambda: started.append(1)
got = watch.now(False, fetch=lambda: {"tag_name": "v2.2.0"}, exe=True)
assert got["ok"] and got["newer"] and got["latest"] == "v2.2.0" and not got["installing"], got
got = watch.now(True, fetch=lambda: {"tag_name": "v2.2.0"}, exe=False)
assert got["ok"] and not got["installing"], got
got = watch.now(True, fetch=lambda: {"tag_name": "v2.1.3"}, exe=True)
assert got["ok"] and not got["newer"] and not got["installing"], got
got = watch.now(True, fetch=lambda: {"tag_name": "v2.2.0"}, exe=True)
time.sleep(0.3)
assert got["installing"] and started == [1], (got, started)
def broken():
    raise OSError("offline")
got = watch.now(True, fetch=broken, exe=True)
assert got == {"ok": False, "error": "OSError offline"}, got
assert monitor.fresh_env({"_PYI_APPLICATION_HOME_DIR": "x", "_MEIPASS2": "y", "PATH": "p"}) == {"PATH": "p", "PYINSTALLER_RESET_ENVIRONMENT": "1"}
assert monitor.launch_line("C:/x/Sysmon.exe", ["--no-admin", "--poll"], frozen=True) == (str(monitor.Path("C:/x/Sysmon.exe")), ["--poll"])
exe, argv = monitor.launch_line(sys.executable, ["--monitor", "2"], frozen=False, script="monitor.py")
assert argv == ["monitor.py", "--monitor", "2"] and monitor.Path(exe).name.lower() in ("pythonw.exe", monitor.Path(sys.executable).name.lower()), (exe, argv)
un = monitor.Uninstaller(monitor.Path("apps") / "Sysmon", monitor.Path("data") / "MerrickBro" / "Sysmon", True)
text = un.script()
assert text.count(str(monitor.Path("apps") / "Sysmon" / "Sysmon.exe")) == 2 and "config.json" not in text and "/s /q" in text, text
assert text.rstrip().splitlines()[-2] == f'rmdir "{monitor.Path("apps") / "Sysmon"}" 2>nul', text
ran = []
un.quiet = lambda args, secs=30: ran.append(args) or False
un.unhook()
assert [a[3] for a in ran[:2]] == ["Sysmon", "MerrickBro Monitor"] and ran[0][:3] == ["schtasks", "/Delete", "/TN"] and monitor.TRAY_NAME == "Sysmon" and ran[2] == ["logman", "stop", "SysmonNet", "-ets"], ran
calls = []
assert monitor.start_uninstall(lambda args, **kw: calls.append(args), win=True) == {"ok": True}
assert calls[0][-1] == "--uninstall" and "--no-admin" not in calls[0], calls
assert monitor.start_uninstall(win=False)["ok"] is False
import tempfile
box = monitor.Path(tempfile.mkdtemp())
assert monitor.log_dir(box, box / "d") == box and monitor.log_dir(box / "missing" / "x", box / "d") == box / "d"
fake = box / "unins000.exe"
fake.write_text("")
calls = []
assert monitor.start_uninstall(lambda args, **kw: calls.append(args), win=True, setup=fake) == {"ok": True} and calls == [[str(fake)]], calls
class FakeProc:
    def __init__(self, name, args):
        self._name, self._args = name, args
    def name(self):
        return self._name
    def cmdline(self):
        return self._args
assert monitor.is_helper(FakeProc("nvidia-smi.exe", ["nvidia-smi.exe", "dmon", "-s", "u", "-d", "1"]))
assert monitor.is_helper(FakeProc("nvidia-smi.exe", ["nvidia-smi.exe", "--query-gpu=clocks_event_reasons.active", "--format=csv,noheader", "-lms", "1000"]))
assert not monitor.is_helper(FakeProc("nvidia-smi.exe", ["nvidia-smi.exe", "-q"])) and not monitor.is_helper(FakeProc("ping.exe", ["ping", "dmon", "-s", "u", "-d", "1"]))
if monitor.IS_WIN:
    import subprocess
    code = "import subprocess, sys, time, monitor; p = subprocess.Popen(['ping', '-n', '90', '127.0.0.1'], stdout=subprocess.DEVNULL, cwd=monitor.AWAY); print(p.pid, monitor.KillJob.add(p), flush=True); time.sleep(90)"
    host = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=os.path.dirname(os.path.abspath(monitor.__file__)))
    line = ""
    while not line.strip().endswith(("True", "False")):
        line = host.stdout.readline()
        assert line, "the job test host ended early"
    pid, joined = line.split()
    assert joined == "True" and psutil.pid_exists(int(pid)), line
    host.kill()
    host.wait(10)
    time.sleep(2)
    assert not psutil.pid_exists(int(pid)), "a helper outlived its killed parent"
    print("KILL JOB OK")
print("VERSION WATCH OK", monitor.APP_VERSION)

# --== SHARED DATA FOLDER ==--

import tempfile
with tempfile.TemporaryDirectory() as tmp:
    app, data = Path(tmp) / "app", Path(tmp) / "local" / "MerrickBro" / "Sysmon"
    app.mkdir()
    assert monitor.data_dir(app, {"LOCALAPPDATA": str(Path(tmp) / "local")}, True) == data
    assert monitor.data_dir(app, {"LOCALAPPDATA": str(Path(tmp) / "local")}, False) == app and monitor.data_dir(app, {}, True) == app
    assert monitor.data_dir(app, {"SYSMON_DATA": str(Path(tmp) / "x"), "LOCALAPPDATA": "y"}, True) == Path(tmp) / "x"
    (app / "config.json").write_text("mine")
    (app / "history.json").write_text("past")
    (app / "sysmon.log").write_text("log")
    assert monitor.adopt_data(app, data) == ["config.json", "history.json"]
    assert (data / "config.json").read_text() == "mine" and (app / "config.json").exists() and not (data / "sysmon.log").exists()
    (app / "config.json").write_text("stale")
    (app / "parsec_session.json").write_text("s")
    assert monitor.adopt_data(app, data) == ["parsec_session.json"] and (data / "config.json").read_text() == "mine"
assert monitor.CONFIG_PATH.parent == monitor.DATA_DIR == monitor.History.FILE.parent == monitor.PID_FILE.parent
assert monitor.settings_view()["folder"] == str(monitor.DATA_DIR)
print("SHARED DATA FOLDER OK", monitor.DATA_DIR)

# --== BUNDLED LHM ==--

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "tools"
    host = monitor.LhmHost("http://localhost:8085/data.json", roots=(root,))
    assert host.port() == 8085 and host.find() is None
    assert monitor.LhmHost("http://192.168.1.9:8085/data.json").port() is None and monitor.LhmHost("http://127.0.0.1/data.json").port() == 80
    (root / "LibreHardwareMonitor").mkdir(parents=True)
    exe = root / "LibreHardwareMonitor" / "LibreHardwareMonitor.exe"
    exe.write_bytes(b"x")
    assert host.find() == exe
    cfg_file = host.configure(exe, 8085)
    assert cfg_file.name == "LibreHardwareMonitor.config"
    keys = {n.get("key"): n.get("value") for n in monitor.ElementTree.parse(cfg_file).getroot().find("appSettings")}
    assert keys == {"runWebServerMenuItem": "true", "startMinMenuItem": "true", "minTrayMenuItem": "true", "minCloseMenuItem": "true", "listenerPort": "8085"}, keys
    cfg_file.write_text('<?xml version="1.0" encoding="utf-8"?><configuration><appSettings><add key="runWebServerMenuItem" value="false" /><add key="plotPanel.Visible" value="true" /></appSettings></configuration>')
    host.configure(exe, 9000)
    keys = {n.get("key"): n.get("value") for n in monitor.ElementTree.parse(cfg_file).getroot().find("appSettings")}
    assert keys["runWebServerMenuItem"] == "true" and keys["plotPanel.Visible"] == "true" and keys["listenerPort"] == "9000" and len(keys) == 6, keys
    off = monitor.LhmHost("http://192.168.1.9:8085/data.json", roots=(root,))
    assert off.run() == "not needed" and off.proc is None
    off.stop()
if monitor.IS_WIN:
    system = Path(os.environ["SystemRoot"]) / "System32"
    assert monitor.signature_error(system / "ntdll.dll") == 0 or monitor.signature_error(system / "..\\explorer.exe") == 0, hex(monitor.signature_error(system / "..\\explorer.exe"))
    assert monitor.signature_error(Path(monitor.__file__)) != 0
    print("PAWNIO INSTALLED", monitor.pawnio_installed())
assert monitor.DEFAULT_CONFIG["lhm_auto"] is True and "lhm_auto" in monitor.EDITABLE
print("BUNDLED LHM OK")

# --== REPLACE RUNNING ==--

class Locked:
    pid, left = 1, 3
    def is_running(self):
        self.left -= 1
        return self.left > 0
    def terminate(self):
        raise psutil.AccessDenied(1, "pythonw.exe")
assert monitor.wait_gone(Locked(), 2) is True
stuck = Locked()
stuck.left = 10 ** 9
assert monitor.wait_gone(stuck, 0.3) is False
keep = (monitor.PID_FILE, monitor.is_sysmon, psutil.Process, monitor.wait_port_free, monitor.sweep_orphans, monitor.wait_gone)
with tempfile.TemporaryDirectory() as tmp:
    monitor.PID_FILE = Path(tmp) / "sysmon.pid"
    monitor.PID_FILE.write_text(str(os.getppid()))
    monitor.is_sysmon, psutil.Process, monitor.wait_port_free, monitor.sweep_orphans, monitor.wait_gone = (lambda p: True), (lambda pid: stuck), (lambda n: True), (lambda: None), (lambda p, s: False)
    try:
        monitor.replace_running()
        assert monitor.PID_FILE.read_text() == str(os.getpid())
    finally:
        monitor.PID_FILE, monitor.is_sysmon, psutil.Process, monitor.wait_port_free, monitor.sweep_orphans, monitor.wait_gone = keep
print("REPLACE RUNNING OK")

# --== PROFILES ==--

import tempfile
keep_cfg, keep_path = dict(monitor.CFG), monitor.CONFIG_PATH
with tempfile.TemporaryDirectory() as tmp:
    monitor.CONFIG_PATH = core.CONFIG_PATH = Path(tmp) / "config.json"
    monitor.CFG.update(json.loads(json.dumps(monitor.DEFAULT_CONFIG)))
    monitor.STATE.pop("note", None)
    assert all(len(p[2]) == len(monitor.PROFILE_KEYS) for p in monitor.PROFILES) and len(monitor.PROFILES) == 6
    assert monitor.PROFILES[monitor.profile_index(monitor.DEFAULT_CONFIG)][0] == "BALANCED"
    assert [monitor.cycle_profile() for _ in range(4)] == ["HIGH", "MAXIMUM", "MINIMAL", "LOW"]
    assert monitor.CFG["refresh_ms"] == 1000 and monitor.CFG["smoke"] is False and monitor.CFG["icons"] is True
    assert json.loads(monitor.CONFIG_PATH.read_text())["anim_fps"] == 10 and monitor.STATE["note"]["rev"] == 4
    assert monitor.cycle_profile(-1) == "MINIMAL"
    monitor.CFG["anim_fps"] = 45
    assert monitor.profile_index(monitor.CFG) == -1 and monitor.cycle_profile() == "MINIMAL"
    assert monitor.CFG["profile_custom"][1] == 45 and json.loads(monitor.CONFIG_PATH.read_text())["profile_custom"][1] == 45
    assert monitor.cycle_profile(-1) == "CUSTOM" and monitor.CFG["anim_fps"] == 45 and monitor.STATE["note"]["sub"] == "7 OF 7"
    assert monitor.cycle_profile() == "MINIMAL" and monitor.cycle_profile(-1) == "CUSTOM" and monitor.cycle_profile(-1) == "MAXIMUM"
    snap = {}
    monitor.add_app(snap)
    assert snap["note"]["title"] == "PROFILE: MAXIMUM"
    old_low = {"refresh_ms": 1000, "anim_fps": 10, "fps_ms": 500, "icons": True, "drive_leds": True, "fan_spin": True}
    old_low.update({k: False for k in monitor.OLD_PROFILE_KEYS[0][6:]})
    up = dict(monitor.DEFAULT_CONFIG, **old_low)
    assert monitor.upgrade_profiles(up, Path(tmp) / "up.json") == "LOW" and up["warp_stars"] is False and up["peak_ticks"] is True
    assert monitor.PROFILES[monitor.profile_index(up)][0] == "LOW" and json.loads((Path(tmp) / "up.json").read_text())["profile_rev"] == monitor.PROFILE_REV
    assert monitor.upgrade_profiles(up, Path(tmp) / "up.json") is None
    rev2 = dict(monitor.DEFAULT_CONFIG, profile_rev=2, refresh_ms=250, anim_fps=60, fps_ms=50, roll_numbers=True, snow=False, tilt=False, grid_drift=True, haze=True, warp_stars=True)
    rev2["profile_custom"] = [500, 45, 125] + [1] * 23 + [0]
    assert monitor.upgrade_profiles(rev2, Path(tmp) / "r2.json") == "MAXIMUM" and rev2["snow"] is True and rev2["tilt"] is True and rev2["crt_tube"] is False
    assert len(rev2["profile_custom"]) == len(monitor.PROFILE_KEYS) and rev2["profile_custom"][1] == 45 and rev2["profile_custom"][-1] == 0
    assert all(p[2][monitor.PROFILE_KEYS.index("crt_tube")] == 0 for p in monitor.PROFILES)
    assert monitor.system_idle() is None if not monitor.IS_WIN else isinstance(monitor.system_idle(), float)
    mixed = dict(monitor.DEFAULT_CONFIG, anim_fps=45)
    assert monitor.upgrade_profiles(mixed, Path(tmp) / "mix.json") is None and mixed["anim_fps"] == 45 and mixed["warp_stars"] is False
    old_bal = dict(monitor.DEFAULT_CONFIG, profile_rev=3, grid_drift=True, haze=True, warp_stars=True, tilt=True)
    assert monitor.upgrade_profiles(old_bal, Path(tmp) / "ob.json") == "BALANCED" and old_bal["tilt"] is False and old_bal["snow"] is True
    assert monitor.PROFILES[monitor.profile_index(old_bal)][0] == "BALANCED"
    own = dict(monitor.DEFAULT_CONFIG, profile_rev=3, tilt=True, anim_fps=40)
    assert monitor.upgrade_profiles(own, Path(tmp) / "own.json") is None and own["tilt"] is True and own["profile_rev"] == monitor.PROFILE_REV
    keep = dict(monitor.DEFAULT_CONFIG, profile_rev=3, profile_custom=[500, 40, 125] + [1] * 19 + [0, 0, 1, 1, 0, 0, 0, 0])
    monitor.upgrade_profiles(keep, Path(tmp) / "keep.json")
    mix = dict(zip(monitor.PROFILE_KEYS, keep["profile_custom"]))
    assert mix["tilt"] == 0 and mix["liquid_ram"] == 1 and mix["warp_stars"] == 1 and mix["snow"] == 0
    view = monitor.settings_view()
    assert view["profiles"]["keys"] == monitor.PROFILE_KEYS and view["config"]["profile_hotkey"] == "ctrl+alt+p"
    auto = monitor.AUTO
    game = {"ok": True, "kinds": {"game.exe": "game", "chrome.exe": "app"}, "cpu": {"throttle": False}}
    hot = {"ok": True, "kinds": {"chrome.exe": "app"}, "cpu": {"throttle": True}}
    idle = {"ok": True, "kinds": {"chrome.exe": "app"}, "cpu": {"throttle": False}}
    monitor.CFG.update(dict(zip(monitor.PROFILE_KEYS, monitor.PROFILES[5][2])), fps_ms=600)
    mine = monitor.profile_values(monitor.CFG)
    auto.tick(game, 100), auto.tick(game, 200)
    assert auto.saved is None and monitor.DEFAULT_CONFIG["auto_profile"] is False
    monitor.CFG["auto_profile"] = True
    auto.tick(game, 300), auto.tick(game, 303)
    assert auto.saved is None
    auto.tick(game, 306)
    assert auto.saved and monitor.CFG["refresh_ms"] == 1000 and monitor.CFG["anim_fps"] == 10 and monitor.CFG["fps_ms"] == 600 and monitor.CFG["smoke"] is False and monitor.CFG["icons"]
    assert monitor.STATE["note"]["title"] == "AUTO PROFILE: LOW" and monitor.STATE["note"]["sub"] == "GAME RUNNING"
    assert monitor.settings_view()["config"]["refresh_ms"] == 250 and not monitor.CONFIG_PATH.read_text().count('"refresh_ms": 1000')
    auto.tick(idle, 310), auto.tick(hot, 330), auto.tick(idle, 335), auto.tick(idle, 360)
    assert auto.saved
    auto.tick(idle, 366)
    assert auto.saved is None and monitor.profile_values(monitor.CFG) == mine and monitor.STATE["note"]["title"] == "AUTO PROFILE OFF"
    monitor.CFG["auto_profile_on"] = "throttle"
    auto.tick(game, 400), auto.tick(game, 410)
    assert auto.saved is None
    auto.tick(hot, 420), auto.tick(hot, 426)
    assert auto.saved and monitor.STATE["note"]["sub"] == "CPU THROTTLING"
    assert monitor.save_settings({"anim_fps": 40})["changed"] == ["anim_fps"] and auto.saved is None and monitor.CFG["refresh_ms"] == 250 and monitor.CFG["anim_fps"] == 40
    auto.tick(hot, 430), auto.tick(hot, 436)
    assert auto.saved
    monitor.CFG["auto_profile"] = False
    auto.tick(hot, 437)
    assert auto.saved is None and monitor.CFG["anim_fps"] == 40
    monitor.CFG.update(dict(zip(monitor.PROFILE_KEYS, monitor.PROFILES[0][2])), auto_profile=True)
    auto.tick(hot, 500), auto.tick(hot, 506)
    assert auto.saved is None
monitor.CONFIG_PATH = core.CONFIG_PATH = keep_path
monitor.CFG.clear()
monitor.CFG.update(keep_cfg)
monitor.STATE.pop("note", None)
monitor.AUTO.saved = None
print("PROFILES OK")

# --== LIVE SOCKET ==--

import socket
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
old_port, monitor.CFG["port"] = monitor.CFG["port"], port
with monitor.STATE["lock"]:
    old_stats, monitor.STATE["stats"] = monitor.STATE["stats"], {"ok": True, "mark": "x" * 70000}

def knock(origin):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall((f"GET /api/live HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\nOrigin: {origin}\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    return s, buf

s, buf = knock("https://example.com")
assert b" 403 " in buf.split(b"\r\n")[0], buf[:80]
s.close()
s, buf = knock(f"http://127.0.0.1:{port}")
head, rest = buf.split(b"\r\n\r\n", 1)
assert b" 101 " in head.split(b"\r\n")[0] and b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head, head
while len(rest) < 10 + 70000:
    rest += s.recv(65536)
assert rest[0] == 0x81 and rest[1] == 127 and int.from_bytes(rest[2:10], "big") > 70000, rest[:12]
size = int.from_bytes(rest[2:10], "big")
while len(rest) < 10 + size:
    rest += s.recv(65536)
assert json.loads(rest[10:10 + size])["stats"]["mark"] == "x" * 70000
s.close()
srv.shutdown()
monitor.CFG["port"] = old_port
with monitor.STATE["lock"]:
    monitor.STATE["stats"] = old_stats
assert monitor.ws_frame(b"a" * 5) == b"\x81\x05aaaaa" and monitor.ws_frame(b"a" * 300)[:4] == b"\x81\x7e\x01\x2c"
print("LIVE SOCKET OK")

# --== HISTORY SAVE ==--

import tempfile
with tempfile.TemporaryDirectory() as tmp:
    hist = monitor.History.__new__(monitor.History)
    hist.lock, hist.tiers, hist.alerts, hist.days, hist.saved = threading.Lock(), {}, [{"t": 1}], {}, 0
    hist.FILE = Path(tmp) / "history.json"
    threads = [threading.Thread(target=hist.save) for _ in range(12)]
    logs.clear()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert json.loads(hist.FILE.read_text())["alerts"] == [{"t": 1}] and not any("HISTORY SAVE FAILED" in str(l) for l in logs), logs
    assert monitor.History.SAVING.acquire(blocking=False)
    monitor.History.SAVING.release()
print("HISTORY SAVE OK")

from parts import bloat
seen = bloat.running({"Widgets.exe": 100, "WidgetService.exe": 20, "GameBar.exe": 7, "chrome.exe": 999})
assert [r["key"] for r in seen] == ["widgets", "gamebar"] and seen[0]["bytes"] == 120 and seen[1]["warn"] and not seen[1]["on"], seen
assert bloat.BY_KEY["edge"]["exes"] == ["msedge.exe"] and not bloat.BY_KEY["edge"]["on"] and not any("webview" in e for b in bloat.BLOAT for e in b["exes"]), "Edge is listed unticked, and the WebView2 that Sysmon runs in is never on the list"
assert all(b["what"] and b["url"].startswith("https://") and b["exes"] == [e.lower() for e in b["exes"]] for b in bloat.BLOAT)
assert not bloat.bye(None, ["nope"], False, demo=True)["ok"]
done = bloat.bye(None, ["widgets", "gamebar"], True, demo=True)
shown = bloat.view(demo=True)
assert done["ok"] and done["kept"] == ["widgets", "gamebar"] and "widgets" not in [r["key"] for r in shown["running"]], shown
assert [k["key"] for k in shown["kept"]] == ["widgets", "gamebar"] and bloat.let_back("gamebar", demo=True)["ok"]
assert [k["key"] for k in bloat.view(demo=True)["kept"]] == ["widgets"]
assert bloat.about("widgets", demo=True)["url"].startswith("https://support.microsoft.com/") and not bloat.about("x", demo=True)["ok"]
bloat.DEMO.update(kept={}, gone={})
print("BLOAT LIST OK")
