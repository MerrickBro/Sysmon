import argparse
import atexit
import base64
import ctypes
import hashlib
import json
import math
import os
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

from parts.core import *
from parts.hardware import *
from parts.network import *
from parts.programs import *
from parts import bloat
from parts import startup
from parts import services
from parts import about
from parts import ranks
from parts import bench
from parts import health
from parts import win11
from parts import focus
from parts import drives
from parts.fps import *
from parts.apps import *
from parts.specs import Specs
from parts.games import Games
from parts.recorder import Recorder
from parts.history import HistoryStore, Tally, flatten

RECORDER = Recorder()
from parts.fans import FanControl
from parts.battery import Batteries
from parts.phone import Phones, cookie_token, COOKIE
from parts import overlay as ov

# --== WHO IS WATCHING ==--

WATCH = {"live": 0, "phone": 0, "asked": 0.0, "look": None, "tick": threading.Condition(), "wake": threading.Event()}
REST_MS = 2000
SLOW_EVERY = 4
LOOKS = {"net": "net", "disk": "storage", "gpu": "gpu"}


# -= True while a page, a phone, the mini window, the overlay or fan control needs fresh readings =-
def watched(cfg, now=None):
    return WATCH["live"] + WATCH["phone"] > 0 or (now or time.time()) - WATCH["asked"] < 10 or bool(cfg.get("overlay")) or bool(FANS.set)


# -= A viewer arrived: cut a long rest short =-
def now_watching(asked=False):
    if not watched(CFG):
        WATCH["wake"].set()
    if asked:
        WATCH["asked"] = time.time()


# -= Panels that are off the main screen and not open in the pop-out, so their readings can come less often =-
def slow_panels(cfg, now=None):
    if not cfg.get("rest_hidden", True) or WATCH["phone"] or (now or time.time()) - WATCH["asked"] < 10:
        return set()
    return set(LOOKS.values()) - set(cfg.get("panels") or LOOKS.values()) - {LOOKS.get(WATCH["look"])}


# -= Hand a new snapshot to everything that shows it =-
def live_body(snap):
    if not snap:
        return None
    if STATE.get("encoded_for") is not snap:
        STATE["encoded"] = json.dumps({"stats": snap}).encode()
        STATE["encoded_for"] = snap
    return STATE["encoded"]


def publish(snap):
    snap["sampleAt"] = time.time()
    snap["layoutProfile"] = profile_index(CFG)
    with STATE["lock"]:
        STATE["stats"] = snap
    with WATCH["tick"]:
        WATCH["tick"].notify_all()


# -= Wait for the next reading: the set pace, or a slower one while nothing is watching =-
def rest(cfg, spent=0.0):
    delay = max(cfg["refresh_ms"], 250) / 1000
    if cfg.get("rest_unwatched", True) and not watched(cfg):
        delay = max(delay, REST_MS / 1000)
    WATCH["wake"].wait(max(0.05, delay - spent))
    WATCH["wake"].clear()


# --== COLLECTOR ==--

class Collector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.names = machine_names()
        self.net_prev = None
        self.recent = deque(maxlen=20)
        self.fps = FpsReader(cfg["presentmon"])
        self.disk_act = DiskActivity()
        self.fill = DriveFill()
        self.procs = ProcWatch(3)
        STATE["procs"] = self.procs
        STATE["fps"] = self.fps
        self.table = ProcTable()
        self.fps.table = self.table
        self.book = NameBook()
        self.apps = set()
        self.services = ServiceMap()
        self.table.services = self.services
        self.procs.services = self.services
        services.MAP[0] = self.services
        STATE["table"] = self.table
        self.why = {}
        STATE["info"] = self.info
        STATE["icon"] = self.icon
        self.icons = {}
        self.nic_cache = (0, None, "-")
        self.cpu_users = CpuWatch()
        self.io_users = IoWatch()
        self.gpu_users = GpuWatch()
        self.gpu_limits = GpuLimits()
        self.net_users = NetWatch()
        STATE["net"] = self.net_users
        self.pinger = Pinger(cfg.get("ping_hosts") or [])
        self.last_ip = None
        self.sensors = {}
        self.disk_prev = None
        self.lhm_hw = []
        self.net_rate = (0.0, 0.0)
        self.cpu_throt = False
        self.obs = ObsWatch(cfg)
        self.hangs = HangWatch()
        self.parsec = ParsecWatch(cfg)
        STATE["parsec"] = self.parsec
        psutil.cpu_percent(None)

    # -= Choose network adapter =-
    def pick_nic(self, counters):
        if self.cfg["nic"] and self.cfg["nic"] in counters:
            return self.cfg["nic"]
        now = time.time()
        if now - self.nic_cache[0] < 10 and self.nic_cache[1] in counters:
            return self.nic_cache[1]
        stats = psutil.net_if_stats()
        live = {n: c for n, c in counters.items()
                if stats.get(n) and stats[n].isup and not re.search(r"loopback|^lo$|vethernet|virtual|vmware|bluetooth", n, re.I)}
        pool = live or counters
        nic = max(pool, key=lambda n: pool[n].bytes_recv + pool[n].bytes_sent) if pool else None
        ip = next((a.address for a in psutil.net_if_addrs().get(nic, []) if a.family == socket.AF_INET), "-") if nic else "-"
        self.nic_cache = (now, nic, ip)
        return nic

    # -= Network block =-
    def network(self):
        counters = psutil.net_io_counters(pernic=True)
        nic = self.pick_nic(counters)
        if not nic:
            return {}
        c = counters[nic]
        now = time.time()
        down, up = self.net_rate
        if not self.net_prev or self.net_prev[0] != nic:
            self.net_prev = (nic, now, c.bytes_recv, c.bytes_sent)
        elif now - self.net_prev[1] >= 0.97:
            dt = now - self.net_prev[1]
            down = max(c.bytes_recv - self.net_prev[2], 0) / dt
            up = max(c.bytes_sent - self.net_prev[3], 0) / dt
            self.net_rate = (down, up)
            self.net_prev = (nic, now, c.bytes_recv, c.bytes_sent)
        self.net_users.set_nic(nic)
        if self.nic_cache[1] != nic or time.time() - self.nic_cache[0] >= 10:
            ip = next((a.address for a in psutil.net_if_addrs().get(nic, []) if a.family == socket.AF_INET), "-")
            self.nic_cache = (time.time(), nic, ip)
        ip = self.nic_cache[2]
        self.last_ip = ip if ip != "-" else None
        return {"name": nic, "ip": ip, "down": down, "up": up,
                "down_total": c.bytes_recv, "up_total": c.bytes_sent}

    # -= Storage block =-
    def storage(self):
        out = []
        wanted = [d.upper().rstrip("\\") for d in self.cfg["drives"]]
        for part in psutil.disk_partitions(all=False):
            if IS_WIN and ("cdrom" in part.opts or not part.fstype):
                continue
            if part.fstype in ("squashfs", "overlay", "tmpfs"):
                continue
            mount = part.mountpoint
            if wanted and mount.upper().rstrip("\\") not in wanted:
                continue
            try:
                use = psutil.disk_usage(mount)
            except OSError:
                continue
            out.append({"mount": mount, "pct": use.percent, "used": use.used, "total": use.total,
                        "active": None, "read": None, "write": None})
        out = out[:4]
        self.attach_health(out)
        if IS_WIN:
            act = self.disk_act.sample([d["mount"][:2].upper() for d in out])
            for d in out:
                d.update(act.get(d["mount"][:2].upper(), {}))
        else:
            self.io_fallback(out)
        return self.fill.mark(out)

    # -= Match LHM storage devices to drive letters =-
    def attach_health(self, out):
        devs = [drive_health(h) for h in self.lhm_hw if h["kind"] == "disk"]
        for d in out:
            num = drive_number(d["mount"][:2].upper())
            hit = next((x for x in devs if num is not None and x["num"] == num), None)
            if hit is None and not IS_WIN:
                hit = min(devs, key=lambda x: abs((x["used_pct"] or -99) - d["pct"]), default=None)
                hit = hit if hit and hit["used_pct"] is not None and abs(hit["used_pct"] - d["pct"]) < 2 else None
            if hit:
                d["health"] = {k: v for k, v in hit.items() if k not in ("num", "used_pct")}

    # -= Whole-system IO rate when PDH is missing =-
    def io_fallback(self, out):
        io = psutil.disk_io_counters()
        now = time.time()
        if self.disk_prev and now - self.disk_prev[0] < 0.97:
            if out:
                out[0]["read"], out[0]["write"] = self.disk_prev[3:5]
            return
        if io and self.disk_prev and out:
            dt = max(now - self.disk_prev[0], 0.001)
            out[0]["read"] = (io.read_bytes - self.disk_prev[1]) / dt
            out[0]["write"] = (io.write_bytes - self.disk_prev[2]) / dt
        if io:
            rates = (out[0]["read"], out[0]["write"]) if out else (None, None)
            self.disk_prev = (now, io.read_bytes, io.write_bytes, *rates)

    # -= Build one snapshot =-
    def collect(self):
        cfg = self.cfg
        t0 = time.perf_counter()
        lap = {}
        mark = lambda name: lap.__setitem__(name, (time.perf_counter() - t0) * 1000 - sum(lap.values()))
        lhm = fetch_lhm(cfg["lhm_url"], wait_out=True)
        mark("lhm")
        hw = lhm_hardware(lhm) if lhm else []
        self.lhm_hw = hw
        cpu_hw = next((h for h in hw if h["kind"] == "cpu"), None)
        gpus = [h for h in hw if h["kind"] == "gpu"]
        gpus.sort(key=lambda h: (pick_mb(h["sensors"], r"memory total") or 0, "intel" not in h["img"]), reverse=True)
        gpu_hw = gpus[0] if gpus else None
        board_hw = next((h for h in hw if h["kind"] == "board"), None)
        self.sensors = {
            "cpu": [(s["group"], s["name"], s["raw"]) for s in (cpu_hw["sensors"] if cpu_hw else [])],
            "gpu": [(s["group"], s["name"], s["raw"]) for s in (gpu_hw["sensors"] if gpu_hw else [])],
            "board": [(s["group"], s["name"], s["raw"]) for s in (board_hw["sensors"] if board_hw else [])],
        }
        STATE["sensors"] = self.sensors

        self.table.scan()
        mark("scan")
        hw_t = time.perf_counter()
        hw_lap = {}
        hw_mark = lambda name: hw_lap.__setitem__(name, (time.perf_counter() - hw_t) * 1000 - sum(hw_lap.values()))
        mem = psutil.virtual_memory()
        cpu_load = psutil.cpu_percent(None)
        freq = psutil.cpu_freq()
        hw_mark("psutil")

        cpu = {"name": short_cpu(cpu_hw["name"] if cpu_hw else self.names["cpu"]),
               "load": cpu_load, "clock": freq.current if freq else None,
               "temp": None, "power": None, "fan": None, "cores": psutil.cpu_count()}
        if cpu_hw:
            s = cpu_hw["sensors"]
            cpu["load"] = pick(s, "load", r"cpu total") or cpu_load
            cpu["temp"] = pick(s, "temp", r"tdie", r"tctl", r"package", r"core \(", r"core max", r"core average", r".")
            cpu["clock"] = pick(s, "clock", agg=r"^core #\d+$") or pick(s, "clock", r"core") or cpu["clock"]
            cpu["power"] = pick(s, "power", r"package", r"cpu cores", r".")
            cpu["core_temps"] = core_temps(s)
            tctl = pick(s, "temp", r"tctl")
            limit = cfg.get("cpu_limit") or (100 if "intel" in (cpu_hw["name"] or "").lower() else 95)
            edge = tctl if tctl is not None else pick(s, "temp", r"core max", r"package")
            if edge is not None:
                self.cpu_throt = edge >= limit - (4 if self.cpu_throt else 1)
            cpu.update({"tctl": tctl, "limit": limit, "throttle": edge is not None and self.cpu_throt})
            cpu["src"] = {"temp": pick_name(s, "temp", r"tdie", r"tctl", r"package", r"core \(", r"core max", r"core average", r"."),
                          "clock": pick_name(s, "clock", agg=r"^core #\d+$") or pick_name(s, "clock", r"core")}

        board_temp = None
        if board_hw:
            s = board_hw["sensors"]
            board_temp = pick(s, "temp", r"system|motherboard|mainboard", r".")
            fan_pat = re.escape(cfg["cpu_fan"]) if cfg["cpu_fan"] else None
            cpu["fan"] = (pick(s, "fan", fan_pat) if fan_pat else None) or pick(s, "fan", r"cpu", r"#1|fan 1", r"pump") or None
            fan_name = ((pick_name(s, "fan", fan_pat) if fan_pat else None) or pick_name(s, "fan", r"cpu", r"#1|fan 1", r"pump")) if cpu["fan"] else None
            if not cpu["fan"]:
                hit = next((x for x in s if x["group"].lower().startswith("fan") and x["value"]), None)
                cpu["fan"], fan_name = (hit["value"], str(hit["name"]).upper()) if hit else (None, None)
            cpu.setdefault("src", {})["fan"] = fan_name

        gpu = None
        if gpu_hw:
            s = gpu_hw["sensors"]
            used = pick_mb(s, r"^gpu memory used", r"dedicated memory used", r"memory used")
            total = pick_mb(s, r"^gpu memory total", r"memory total")
            gpu = {"name": short_gpu(gpu_hw["name"]),
                   "load": pick(s, "load", r"gpu core", r"d3d 3d", r"."),
                   "temp": pick(s, "temp", r"gpu core", r"^gpu$", r"."),
                   "hotspot": pick(s, "temp", r"hot ?spot"),
                   "clock": pick(s, "clock", r"gpu core", r"core", r"."),
                   "power": pick(s, "power", r"gpu package", r"gpu power", r"board", r"gpu core", r"."),
                   "fan": pick(s, "fan", r"."),
                   "fan_pct": pick(s, "control", r"gpu fan", r"."),
                   "mem_clock": pick(s, "clock", r"gpu memory", r"memory"),
                   "vram_used": used, "vram_total": total}
            gpu["src"] = {"temp": pick_name(s, "temp", r"gpu core", r"^gpu$", r"."), "clock": pick_name(s, "clock", r"gpu core", r"core", r"."),
                          "fan": pick_name(s, "fan", r".")}
            gpu["limits"], gpu["throttle"] = self.gpu_limits.read()
            gpu["enc"], gpu["dec"] = self.gpu_limits.read_video()
        hw_mark("sensors")

        fps, fps_app = self.fps.read()
        hw_mark("fps")
        uptime = time.time() - psutil.boot_time()
        hz = refresh_rate()
        hw_mark("hz")
        mark("hw")
        self.hw_lap = hw_lap
        procs = self.procs.read(self.table)
        cpu_users = self.cpu_users.read(self.table)
        own = {"cpu": next((u["pct"] for u in cpu_users if u["name"] == ProcTable.SELF), 0.0),
               "mem": sum(self.table.rows[p][1] for p in self.table.own if p in self.table.rows)}
        self.turn = getattr(self, "turn", 0) + 1
        hidden = slow_panels(cfg)
        slow = set()
        for key in ("net", "storage", "gpu"):
            interval = cfg.get(key + "_every", 1)
            interval = max(1, min(20, interval)) if isinstance(interval, int) else 1
            if (self.turn - 1) % max(interval, SLOW_EVERY if key in hidden else 1):
                slow.add(key)
        gpu_users = self.seldom("gpu", slow, lambda: self.gpu_users.read(self.procs.pid_names(), every=0 if cfg.get("gpu_every", 1) != 1 else 3)) if gpu else None
        mark("procs")
        net = {**self.seldom("net", slow, lambda: {**self.network(), "users": self.net_users.read(self.procs.pid_names())}), "ping": self.pinger.read(), "users_status": self.net_users.status}
        mark("net")
        disks = self.seldom("storage", slow, self.storage)
        mark("disks")
        self.lap = lap

        snap = {
            "ok": True,
            "lhm": bool(lhm),
            "host": {"board": cfg["board_label"] or (board_hw["name"] if board_hw else self.names["board"]),
                     "board_temp": board_temp, "hostname": socket.gethostname(), "uptime": uptime},
            "fps": {"fps": fps, "app": fps_app, "hz": hz, "status": self.fps.status, "pin": self.fps.pin, "apps": self.fps.apps()},
            "cpu": {**cpu, "threads": psutil.cpu_percent(None, percpu=True), "users": cpu_users},
            "gpu": {**gpu, "users": gpu_users, "processMiB": getattr(self.gpu_users, "processMiB", None)} if gpu else None,
            "ram": {"load": mem.percent, "used": mem.used, "free": mem.available,
                    "total": mem.total, "label": cfg["ram_label"], **self.swap()},
            "procs": procs,
            "self": own,
            "net": net,
            "disks": disks,
            "io_users": self.io_users.read(self.table),
            "obs": self.obs.read(),
            "parsec": self.parsec.read(),
            "hung": self.hangs.read(self.procs.pid_names()),
            "titles": {**self.book.read(self.procs.pids, self.table.lead), **self.services.titles(self.procs.pids)},
            "kinds": self.kinds(),
            "admin": is_admin(),
            "batteries": BATTERIES.read() if cfg.get("batteries", True) else [],
            "fans": [{**f, "manual": FANS.set.get(f["ctl"]), "curve": curves.get(f["ctl"]), "stop": bool(f["ctl"]) and FANS.can_stop(f["name"], (cpu.get("src") or {}).get("fan"))} for curves in [FANS.curves(cfg)] for f in all_fans(hw)],
            "fan_control": bool(cfg.get("fan_control")),
        }

        mark("extras")
        return snap

    # -= Kind of each program: game, app with a window, Windows itself, or background =-
    def kinds(self):
        raw = self.table.raw
        self.apps.update(raw[pid].lower() for pid in self.hangs.windowed if pid in raw)
        self.table.solo = self.apps | {k for k, v in self.book.where.items() if v == "game"}
        out, why = {}, {}
        for name in self.procs.pids:
            key = name.lower()
            where = self.book.where.get(key, "")
            if key == ProcTable.SELF.lower():
                out[name], why[name] = "self", "SYSMON ITSELF"
            elif key.startswith("svc:"):
                out[name], why[name] = "win", "WINDOWS SERVICE"
            elif where == "game":
                out[name], why[name] = "game", "INSTALLED IN A GAME LIBRARY"
            elif key in self.fps.games and where != "win":
                out[name], why[name] = "game", "DRAWS FRAMES LIKE A GAME"
            elif key in NameBook.KNOWN or key in ProcWatch.PROTECTED or key in ProcWatch.SKIP:
                out[name], why[name] = "win", "CORE WINDOWS PROCESS"
            elif key in self.apps:
                out[name], why[name] = "app", "HAS AN OPEN WINDOW"
            elif where == "win":
                out[name], why[name] = "win", "IN THE WINDOWS FOLDER"
            else:
                out[name], why[name] = "bg", "NO WINDOW, NOT PART OF WINDOWS"
        self.why = why
        return out

    # -= PNG icon of a program's main exe, cached per path =-
    def icon(self, name):
        pids = self.procs.pids.get(name, [])
        if name == ProcTable.SELF:
            return own_icon()
        if not pids or name.startswith("svc:"):
            return None
        lead = self.table.lead.get(name)
        try:
            path = psutil.Process(lead if lead in pids else pids[0]).exe()
        except (psutil.Error, OSError):
            return None
        key = path.lower()
        if key not in self.icons:
            try:
                self.icons[key] = exe_icon(path)
            except Exception as err:
                log(f"ICON FAILED for {path}: {err!r}")
                self.icons[key] = None
        return self.icons[key]

    # -= Details for the hover card of one program row =-
    def info(self, name):
        table, pids = self.table, list(self.procs.pids.get(name, []))
        if not pids:
            return {"name": name, "gone": True}
        lead = table.lead.get(name)
        lead = lead if lead in pids else pids[0]
        out = {"name": name, "kind": self.why.get(name, ""), "count": len(pids), "locked": self.services.locked(name, pids) if name.startswith("svc:") else name.lower() in ProcWatch.PROTECTED}
        helpers = {}
        for pid in pids:
            raw = table.raw.get(pid, "")
            helpers[raw] = helpers.get(raw, 0) + 1
        out["parts"] = sorted(helpers.items(), key=lambda kv: -kv[1])[:8]
        born = [table.created.get(pid, 0) for pid in pids if table.created.get(pid)]
        if born:
            first = min(born)
            out["started"] = first / 1e7 - 11644473600 if table.mode == "nt" else first
        if name == ProcTable.SELF:
            out.update({"file": "MerSysmon" if FROZEN else "MerSysmon (Python script)", "folder": str(APP_DIR), "productname": "MerrickBro Sysmon",
                        "fileversion": APP_VERSION})
        else:
            try:
                proc = psutil.Process(lead)
                path = proc.exe()
                out["path"] = path
                out.update({k.lower(): v for k, v in version_strings(path, ("CompanyName", "ProductName", "FileVersion")).items()})
            except (psutil.Error, OSError):
                pass
            try:
                out["user"] = psutil.Process(lead).username().split("\\")[-1]
            except (psutil.Error, OSError):
                pass
        if name.startswith("svc:"):
            svcs = [sv for pid in pids for sv in self.services.by_pid.get(pid, [])]
            out["services"] = [{"name": n, "display": d, "note": self.services.note(full) if len(svcs) <= 4 else ""} for n, d, full in svcs[:12]]
            out["more"] = max(0, len(svcs) - 12)
        return out

    # -= A reading for one panel: fresh, or the last one while that panel is out of sight =-
    def seldom(self, panel, slow, read):
        kept = self.__dict__.setdefault("kept", {})
        if panel not in slow or panel not in kept:
            kept[panel] = read()
        return kept[panel]

    # -= Page file use and committed memory against the commit limit =-
    def swap(self):
        try:
            sw = psutil.swap_memory()
            out = {"swap_used": sw.used, "swap_total": sw.total, "procs": len(self.table.rows)}
        except Exception:
            out = {}
        used, limit = commit_charge()
        if limit:
            out.update({"commit_used": used, "commit_total": limit, "commit_pct": round(used * 100 / limit, 1)})
        return out

    # -= Loop forever =-
    def loop(self):
        self.fps.start()
        self.net_users.start()
        self.gpu_limits.start()
        self.obs.start()
        self.hangs.start()
        threading.Thread(target=self.parsec.loop, daemon=True).start()
        threading.Thread(target=self.pinger.loop, args=(lambda: self.last_ip,), daemon=True).start()
        threading.Thread(target=IP_WATCH.loop, args=(self.cfg,), daemon=True).start()
        threading.Thread(target=health_boots, daemon=True).start()
        diag = Diag()
        while True:
            t0 = time.perf_counter()
            try:
                snap = self.collect()
            except Exception as err:
                snap = {"ok": False, "error": str(err)}
                diag.error("COLLECT", err)
            ms = (time.perf_counter() - t0) * 1000
            if snap.get("ok"):
                self.recent.append(ms)
                snap["self"] = {**(snap.get("self") or {}), "ms": sum(self.recent) / len(self.recent)}
            add_cooling(snap)
            add_app(snap)
            publish(snap)
            if snap.get("ok"):
                try:
                    HISTORY.add(snap, self.cfg)
                    health_tick(snap, self.cfg, time.time())
                    NET_SEEN.tick((snap.get("net") or {}).get("users"), self.cfg, time.time())
                    battery_watch(snap, self.cfg, time.time())
                    fan_watch(snap, self.cfg, time.time())
                    FANS.tick(snap, self.cfg, HISTORY, demo=bool(STATE.get("demo")))
                    if self.cfg.get("game_history", True):
                        GAMES.tick(snap)
                    diag.tick(self, snap, ms)
                except Exception as err:
                    diag.error("HISTORY/DIAG", err)
            if snap.get("ok"):
                try:
                    trace = self.fps.trace
                    peak = trace.peakFor(snap["fps"]["app"])
                    RECORDER.tick(snap, {**self.lap, **{"hw." + k: v for k, v in self.hw_lap.items()}, "total": ms},
                                  peak if self.cfg.get("frame_time", True) else None)
                except Exception as err:
                    diag.error("RECORDER", err)
            rest(self.cfg, time.perf_counter() - t0)


# --== DEMO DATA ==--

class DemoCollector(Collector):
    def __init__(self, cfg):
        self.cfg = cfg
        self.t = 0
        self.tot = [59.5e9, 25.9e9]

    # -= Fake snapshot =-
    def collect(self):
        self.t += 1
        w = lambda base, amp: base + amp * (random.random() - 0.5)
        down, up = w(1.6e6, 8e5), w(3e5, 2e5)
        self.tot[0] += down
        self.tot[1] += up
        return {
            "ok": True, "lhm": True,
            "host": {"board": "ASUS ROG STRIX B550-XE", "board_temp": 42, "hostname": "MERRICK-PC", "uptime": 3600 * 5 + self.t},
            "fps": {"fps": int(w(119, 14)), "app": "game.exe", "hz": 240, "status": "on", "apps": [{"name": "game.exe", "fps": int(w(119, 14))}, {"name": "obs64.exe", "fps": int(w(60, 1))}, {"name": "Discord.exe", "fps": int(w(30, 2))}, {"name": "Spotify.exe", "fps": int(w(40, 60)) if self.t % 30 < 12 else 0}]},
            "cpu": {"name": "Ryzen 9 5900X", "load": w(27, 10), "temp": w(61, 3), "tctl": 71, "limit": 95, "throttle": self.t % 40 < 12, "clock": w(4675, 60), "power": w(92.9, 6), "fan": 1000, "cores": 24,
                    "src": {"temp": "CORE (TCTL/TDIE)", "clock": "12 CORES, FASTEST", "fan": "FAN #1"},
                    "threads": [max(0, w(25, 50)) for _ in range(16)], "core_temps": [round(w(62, 9), 1) for _ in range(8)],
                    "users": [{"name": "game.exe", "pct": w(14, 4)}, {"name": "chrome.exe", "pct": w(5, 3)}, {"name": "Discord.exe", "pct": 2.1}, {"name": "Spotify.exe", "pct": 1.2}, {"name": "explorer.exe", "pct": 0.4}, {"name": "svc:dps", "pct": 0.3}]},
            "gpu": {"name": "RX 6900 XT", "load": w(96, 4), "temp": w(79, 2), "hotspot": w(92, 2), "clock": w(2255, 30), "power": w(254, 8), "fan": 1074, "fan_pct": w(62, 4), "mem_clock": 2000,
                    "src": {"temp": "GPU CORE", "clock": "GPU CORE", "fan": "GPU FAN"},
                    "limits": ["POWER"] if self.t % 40 >= 12 else ["POWER", "THERMAL"], "throttle": self.t % 40 < 12, "processMiB": 5110, "vram_used": 5943, "vram_total": 16368, "enc": max(0, round(w(34, 16))), "dec": max(0, round(w(6, 8))),
                    "users": [{"name": "game.exe", "pct": w(88, 6), "vram": 4.1 * 2**30}, {"name": "dwm.exe", "pct": 3.2, "vram": 310 * 2**20}, {"name": "chrome.exe", "pct": 1.4, "vram": 520 * 2**20}, {"name": "Discord.exe", "pct": 0.6, "vram": 140 * 2**20}]},
            "ram": {"load": 39, "used": 12707 * 2**20, "free": 19972 * 2**20, "total": 32679 * 2**20, "label": "DDR4-3800", "swap_used": w(2.1, 0.2) * 2**30, "swap_total": 8 * 2**30, "procs": 214,
                    "commit_used": w(27.5, 0.4) * 2**30, "commit_total": 40 * 2**30, "commit_pct": 68.8},
            "self": {"cpu": w(1.6, 0.4), "mem": 412 * 2**20, "ms": w(62, 8)},
            "procs": {"top": "chrome.exe", "top_bytes": 3.4 * 2**30, "rise": "Discord.exe", "rise_bytes": w(60, 50) * 2**20, "rise_total": 1210 * 2**20,
                    "list": [{"name": n, "bytes": b * 2**20} for n, b in (("chrome.exe", 3480), ("Discord.exe", 1210), ("steamwebhelper.exe", 890), ("Spotify.exe", 640), ("explorer.exe", 310), ("MerSysmon.exe", 96))], "suspended": ["Spotify.exe"],
                    "growers": [{"name": "Discord.exe", "grew": 412 * 2**20, "per_h": 430 * 2**20, "now": 1210 * 2**20}, {"name": "chrome.exe", "grew": 655 * 2**20, "per_h": 655 * 2**20, "now": 3480 * 2**20}], "growers_mins": 58, "bloat": {**bloat.view(demo=True), "svc": services.view(demo=True)}, "modes": MODES.view(),
                    "all": [{"name": n, "bytes": b * 2**20, "delta": d * 2**20, "count": c} for n, b, d, c in (("chrome.exe", 3480, w(4, 6), 24), ("game.exe", 2950, w(20, 30), 1), ("Discord.exe", 1210, w(2, 3), 6), ("steamwebhelper.exe", 890, 0, 7), ("Spotify.exe", 640, 0, 5), ("MsMpEng.exe", 410, 0, 1), ("explorer.exe", 310, 0, 1), ("dwm.exe", 180, 0, 1), ("svc:dps", 96, 0, 1), ("svc:wuauserv", 61, 0, 1), ("svc:audiosrv", 24, 0, 1), ("svc:other", 410, 0, 52), ("MerSysmon.exe", 210, 0, 9))]},
            "net": {"name": "Ethernet", "ip": "192.168.178.179", "down": down, "up": up, "down_total": self.tot[0], "up_total": self.tot[1],
                    "ping": [{"name": "ROUTER", "addr": "192.168.178.1", "ms": w(1.5, 1), "loss": 0}, {"name": "1.1.1.1", "addr": "1.1.1.1", "ms": w(16, 8), "loss": 3.4 if self.t % 40 < 15 else 0}],
                    "users_status": "on",
                    "users": [{"name": n, "down": d, "up": u} for n, d, u in (("steam.exe", down * 0.7, w(4e4, 2e4)), ("game.exe", w(9e4, 3e4), w(6e4, 2e4)),
                              ("chrome.exe", w(2e5, 1e5), w(2e4, 1e4)), ("Discord.exe", w(3e4, 2e4), w(5e4, 3e4)), ("Spotify.exe", w(4e4, 3e4), 800), ("svchost.exe", 1200, 600))]},
            "admin": False,
            "hung": [{"name": "Discord.exe", "secs": int(self.t % 60 / 2)}] if self.t % 120 < 60 else [],
            "titles": {"chrome.exe": "Google Chrome", "explorer.exe": "Windows Explorer", "steamwebhelper.exe": "Steam Client WebHelper", "dwm.exe": "Desktop Window Manager", "MerSysmon.exe": "MerSysmon", "svc:dps": "Diagnostic Policy Service", "svc:wuauserv": "Windows Update",
                       "svc:audiosrv": "Windows Audio", "svc:other": "Other small services"},
            "fans": [{"name": n, "ctl": c, "manual": FANS.set.get(c), "curve": FANS.curves(self.cfg).get(c), "pct": FANS.set.get(c, p), "rpm": round(r * FANS.set.get(c, p) / p) if p else r, "stop": bool(c) and FANS.can_stop(n, "CPU FAN")}
                     for n, r, p, c in (("CPU Fan", 1000, 42, "/demo/control/0"), ("Fan #2", 870, 40, "/demo/control/1"), ("Fan #3", 0, 0, None), ("Pump", 2650, 100, None), ("GPU Fan", 1074, 62, "/demo/control/2"))],
            "fan_control": bool(self.cfg.get("fan_control")),
            "batteries": [{"name": "Xbox Wireless Controller", "pct": 80}, {"name": "Headset", "pct": 30}, {"name": "MX Master 3", "pct": 9}] if self.cfg.get("batteries", True) else [],
            "kinds": {"svc:dps": "win", "svc:wuauserv": "win", "svc:audiosrv": "win", "svc:other": "win", "game.exe": "game", "chrome.exe": "app", "Discord.exe": "app", "Spotify.exe": "app", "explorer.exe": "app", "steam.exe": "app", "steamwebhelper.exe": "bg",
                      "MsMpEng.exe": "bg", "dwm.exe": "win", "svchost.exe": "win", "MerSysmon.exe": "self"},
            "parsec": {"status": "on", "watch": ["Friend"], "checked": time.time() - 12,
                       "up": [{"user": "Friend", "host": "FRIEND-PC"}] if self.t % 80 < 50 else [],
                       "hosts": ([{"user": "Friend", "id": 1234, "host": "FRIEND-PC", "players": 0, "max": 4, "online": True, "watch": True}] if self.t % 80 < 50 else []) +
                                [{"user": "MerrickBro", "id": 99, "host": "MERRICK-PC", "players": 1, "max": 4, "online": True, "watch": False},
                                 {"user": "Pal", "id": 555, "host": "PAL-LAPTOP", "players": 0, "max": 2, "online": True, "watch": False}],
                       "events": [{"t": time.time() - 3600, "user": "Friend", "host": "FRIEND-PC", "up": True}]},
            "obs": {"status": "on", "live": self.t % 240 >= 120, "rec": self.t % 240 < 120, "paused": False, "reconnecting": False, "live_ms": 5025000 + self.t * 500, "rec_ms": 1825000 + self.t * 500,
                    "render": 12, "render_pct": 0.01, "encode": 0, "encode_pct": 0.0, "drop": 38 + self.t // 20, "drop_pct": 0.4,
                    "render_ps": max(0, w(0.2, 1)), "encode_ps": 0, "drop_ps": max(0, w(0.3, 1.2)), "kbps": w(6000, 400), "congestion": w(4, 4),
                    "cpu": w(3.2, 1), "fps": 60, "frame_ms": w(2.1, 0.6), "mem": 410 * 2**20, "disk_free": 380e9,
                    "rec_bps": 2.4e6, "rec_left_s": 380e9 / 2.4e6},
            "io_users": [{"name": n, "read": r, "write": wr} for n, r, wr in (("game.exe", w(28e6, 18e6), w(2e5, 1e5)), ("chrome.exe", w(1.6e6, 1e6), w(3e5, 2e5)),
                         ("MsMpEng.exe", w(8e5, 6e5), 0), ("Discord.exe", w(4e4, 3e4), w(9e4, 5e4)), ("svc:dps", 0, w(2e4, 1e4)))],
            "disks": [{"mount": "C:\\", "pct": 65, "used": 650e9, "total": 1e12, "active": w(12, 20), "read": w(2.4e6, 2e6), "write": w(5e5, 4e5),
                       "health": {"model": "Samsung SSD 980 PRO 1TB", "temp": w(48, 2), "life": 96, "hours": 6120, "starts": 1830, "written": 38.2e12, "read": 51.9e12}},
                      {"mount": "D:\\", "pct": 88, "used": 1.76e12, "total": 2e12, "full_in": 2 * 86400 + 5 * 3600, "active": w(48, 30), "read": w(31e6, 20e6), "write": 0,
                       "health": {"model": "WDC WD20EZRZ-00Z5HB0", "temp": 41, "life": None, "hours": 21844, "starts": 912, "written": None, "read": None}},
                      {"mount": "E:\\", "pct": 41, "used": 410e9, "total": 1e12, "active": 0, "read": 0, "write": 0},
                      {"mount": "F:\\", "pct": 0, "used": 2.6e6, "total": 3.6e9, "active": 0, "read": 0, "write": 0}],
        }

    # -= Loop forever =-
    def loop(self):
        HISTORY.save = lambda: None
        HISTORY.fake()
        HEALTH.save = lambda: None
        HEALTH.fake()
        GAMES.fake()
        FANS.checked = True
        while True:
            snap = self.collect()
            FANS.tick(snap, self.cfg, HISTORY, demo=True)
            add_cooling(snap)
            add_app(snap)
            publish(snap)
            HISTORY.add(snap, self.cfg)
            RECORDER.tick(snap, {"demo": snap["self"]["ms"]}, 85 if self.t % 40 == 15 else 8.4)
            rest(self.cfg)


# --== DIAGNOSTICS ==--

class Diag:
    BEAT = 600

    def __init__(self):
        self.state = {}
        self.times = deque(maxlen=1200)
        self.laps = {}
        self.debug_at = 0
        self.beat_at = time.time()
        self.err_at = {}
        self.slow_at = 0
        self.me = psutil.Process()
        self.mem_at = time.time() + 90
        self.roles = {}
        self.me.cpu_percent(None)

    # -= Values that are logged when they change =-
    def pairs(self, col, snap):
        c, g, f, n = snap.get("cpu") or {}, snap.get("gpu") or {}, snap.get("fps") or {}, snap.get("net") or {}
        return [("lhm", bool(snap.get("lhm")), f"LHM LINK {'UP' if snap.get('lhm') else 'DOWN'}"),
                ("presentmon", f.get("status"), f"PRESENTMON {str(f.get('status')).upper()}"),
                ("fps app", f.get("app"), f"FPS SOURCE -> {f.get('app') or 'NONE'}"),
                ("net trace", col.net_users.status, f"NET TRACE {col.net_users.status.upper()}"),
                ("nic", n.get("name"), f"NIC -> {n.get('name')}"),
                ("procs", getattr(col.table, "mode", None), f"PROCS VIA {getattr(col.table, 'mode', '?')}"),
                ("cpu throttle", bool(c.get("throttle")), f"CPU THROTTLE {'START' if c.get('throttle') else 'END'} (temp {c.get('temp')} tctl {c.get('tctl')})"),
                ("gpu throttle", bool(g.get("throttle")), f"GPU THROTTLE {'START' if g.get('throttle') else 'END'} ({' + '.join(g.get('limits') or []) or '-'}, temp {g.get('temp')})"),
                ("ip", n.get("ip"), f"IP -> {n.get('ip')}"),
                ("cpu temp src", c.get("temp") is not None, f"CPU TEMP {'BACK' if c.get('temp') is not None else 'MISSING FROM LHM'}"),
                ("gpu", g.get("name"), f"GPU -> {g.get('name') or 'NONE'}"),
                ("drives", tuple(d["mount"][:2] for d in snap.get("disks") or []), f"DRIVES -> {' '.join(d['mount'][:2] for d in snap.get('disks') or []) or 'NONE'}"),
                ("pings lost", tuple(p["name"] for p in n.get("ping") or [] if p.get("ms") is None), "PING LOST: " + (", ".join(p["name"] for p in n.get("ping") or [] if p.get("ms") is None) or "NONE (ALL BACK)")),
                ("obs", (snap.get("obs") or {}).get("status"), f"OBS STATUS {str((snap.get('obs') or {}).get('status')).upper()}"),
                ("obs live", bool((snap.get("obs") or {}).get("live")), self.obs_line(snap.get("obs") or {}, "LIVE")),
                ("obs rec", bool((snap.get("obs") or {}).get("rec")), self.obs_line(snap.get("obs") or {}, "REC")),
                ("parsec", (snap.get("parsec") or {}).get("status"), f"PARSEC STATUS {str((snap.get('parsec') or {}).get('status')).upper()}"),
                ("parsec hosts", len((snap.get("parsec") or {}).get("hosts") or []), f"PARSEC {len((snap.get('parsec') or {}).get('hosts') or [])} HOSTS VISIBLE"),
                ("admin", bool(snap.get("admin")), f"ADMIN {snap.get('admin')}")]

    # -= OBS output start or stop with its counters =-
    @staticmethod
    def obs_line(o, kind):
        on = o.get("live") if kind == "LIVE" else o.get("rec")
        stats = f"render {o.get('render')} ({o.get('render_pct')}%) encode {o.get('encode')} ({o.get('encode_pct')}%) dropped {o.get('drop')} ({o.get('drop_pct')}%)"
        return f"OBS {kind} {'START' if on else 'END'} // {stats} // cpu {o.get('cpu')}% fps {o.get('fps')} kbps {o.get('kbps')}"

    # -= Log an error at most once a minute per kind =-
    def error(self, kind, err):
        if time.time() - self.err_at.get(kind, 0) > 60:
            self.err_at[kind] = time.time()
            log(f"ERROR IN {kind}: {err!r}\n{traceback.format_exc().rstrip()}")

    # -= One-off summary once the first snapshot is in =-
    def startup(self, col, snap):
        hw = ", ".join(f"{h['kind']}={h['name'].strip()}" for h in col.lhm_hw if h["kind"] != "chip") or "NONE"
        log(f"DATA FOLDER {DATA_DIR}" + (f" // COPIED IN {', '.join(ADOPTED)}" if ADOPTED else ""))
        log(f"START {APP_VERSION} // PYTHON {platform.python_version()} // {'EXE' if FROZEN else 'SCRIPT'} // ADMIN {is_admin()}")
        log(f"CONFIG: monitor={CFG.get('monitor')} refresh_ms={CFG.get('refresh_ms')} fps_ms={CFG.get('fps_ms')} anim_fps={CFG.get('anim_fps')} smoke={CFG.get('smoke')} tray={CFG.get('tray')}")
        log(f"LHM {CFG.get('lhm_url')}: {'OK' if snap.get('lhm') else 'NO RESPONSE'} // {hw}")
        log(f"PROCS VIA {getattr(col.table, 'mode', '?')} // PRESENTMON {col.fps.status} // NET TRACE {col.net_users.status} // NVIDIA-SMI {col.gpu_limits.find() or 'NOT FOUND'}")
        n = snap.get("net") or {}
        log(f"NIC {n.get('name', '-')} {n.get('ip', '-')} // {len(col.net_users.nic_ips)} ADDRESSES")
        for d in snap.get("disks") or []:
            h = d.get("health") or {}
            log(f"DRIVE {d['mount'][:2]} -> PHYSICALDRIVE {drive_number(d['mount'][:2].upper())} -> {h.get('model', 'NO SMART MATCH')}")
        c, g = snap.get("cpu") or {}, snap.get("gpu") or {}
        log(f"CPU {c.get('name')} temp={c.get('temp')} tctl={c.get('tctl')} limit={c.get('limit')} // GPU {g.get('name')} temp={g.get('temp')} hot={g.get('hotspot')}")

    # -= Called after every snapshot =-
    def tick(self, col, snap, ms):
        self.times.append(ms)
        for k, v in (getattr(col, "lap", None) or {}).items():
            self.laps.setdefault(k, deque(maxlen=1200)).append(v)
        first = not self.state
        for key, value, text in self.pairs(col, snap):
            if not first and self.state.get(key) != value:
                log(text)
            self.state[key] = value
        if first:
            return self.startup(col, snap)
        limit = max(CFG.get("refresh_ms", 500), 250)
        if ms > limit and time.time() - self.slow_at > 300:
            self.slow_at = time.time()
            parts = " ".join(f"{k} {v:.0f}" for k, v in (getattr(col, "lap", None) or {}).items())
            hw = " ".join(f"{k} {v:.0f}" for k, v in (getattr(col, "hw_lap", None) or {}).items())
            log(f"SLOW SNAPSHOT {ms:.0f} ms (refresh {limit} ms) // {parts} // hw: {hw}")
        if CFG.get("debug_log") and time.time() - self.debug_at >= 60:
            self.debug_at = time.time()
            self.debug(col, snap)
        if time.time() - self.beat_at >= self.BEAT:
            self.beat_at = time.time()
            self.heartbeat(snap)
        if time.time() >= self.mem_at:
            self.mem_at = time.time() + self.BEAT
            self.tree_memory(col)

    # -= WebView2 process role from its command line =-
    @staticmethod
    def webview_role(proc):
        try:
            cmd = proc.cmdline()
        except psutil.Error:
            return "?"
        kind = next((a.split("=", 1)[1] for a in cmd if a.startswith("--type=")), None)
        if kind == "utility":
            kind = next((a.split("=", 1)[1].split(".")[0] for a in cmd if a.startswith("--utility-sub-type=")), "utility")
        return kind or "browser"

    # -= MerSysmon memory per process (working set / private working set), WebView2 split by role =-
    def tree_memory(self, col):
        own = set(getattr(col.table, "own", ()))
        self.roles = {pid: r for pid, r in self.roles.items() if pid in own}
        parts, ws, priv = [], 0, 0
        for pid in own:
            try:
                proc = psutil.Process(pid)
                name, mem = proc.name(), proc.memory_full_info()
            except psutil.Error:
                continue
            if "webview" in name.lower():
                if pid not in self.roles:
                    self.roles[pid] = self.webview_role(proc)
                name = f"webview2 {self.roles[pid]}"
            uss = getattr(mem, "uss", 0)
            ws, priv = ws + mem.rss, priv + uss
            parts.append((mem.rss, f"{name} {mem.rss / 2**20:.0f}/{uss / 2**20:.0f}"))
        log(f"MERSYSMON MEMORY ws/private MB // total {ws / 2**20:.0f}/{priv / 2**20:.0f} // " + ", ".join(t for _, t in sorted(parts, reverse=True)))

    # -= Periodic health line =-
    def heartbeat(self, snap):
        t = sorted(self.times)
        c, g, r, f = snap.get("cpu") or {}, snap.get("gpu") or {}, snap.get("ram") or {}, snap.get("fps") or {}
        try:
            mem, cpu, threads = self.me.memory_info().rss, self.me.cpu_percent(None), self.me.num_threads()
        except psutil.Error:
            mem, cpu, threads = 0, 0, 0
        pts = len(HISTORY.tiers["24h"]["series"].get("cpu.load", []))
        log(f"BEAT snapshot avg {sum(t) / max(1, len(t)):.0f} ms p95 {t[int(len(t) * 0.95) - 1] if t else 0:.0f} ms // "
            f"cpu {c.get('load')}% {c.get('temp')}C // gpu {g.get('load')}% {g.get('temp')}C // ram {r.get('load')}% // "
            f"fps {f.get('fps')} {f.get('app')} // sysmon {mem / 1048576:.0f} MB {cpu:.1f}% cpu {threads} threads // "
            f"history {pts} pts, {len(HISTORY.alerts)} alerts")
        avg = lambda q: sum(q) / max(1, len(q))
        log("BEAT sections avg ms // " + " ".join(f"{k} {avg(q):.0f} (max {max(q):.0f})" for k, q in self.laps.items()))

    # -= Extra detail once a minute when debug_log is on =-
    def debug(self, col, snap):
        c, g, r, n = snap.get("cpu") or {}, snap.get("gpu") or {}, snap.get("ram") or {}, snap.get("net") or {}
        log(f"DEBUG cpu load {c.get('load')} temp {c.get('temp')} tctl {c.get('tctl')} clock {c.get('clock')} power {c.get('power')} fan {c.get('fan')} throttle {c.get('throttle')}")
        log(f"DEBUG gpu load {g.get('load')} temp {g.get('temp')} hot {g.get('hotspot')} clock {g.get('clock')} power {g.get('power')} fan {g.get('fan')} limits {g.get('limits')} vram {g.get('vram_used')}/{g.get('vram_total')}")
        log(f"DEBUG ram {r.get('load')}% used {r.get('used')} swap {r.get('swap_used')} procs {r.get('procs')} // net {n.get('name')} down {n.get('down')} up {n.get('up')} ping {[(p['name'], p.get('ms')) for p in n.get('ping') or []]}")
        log(f"DEBUG disks {[(d['mount'][:2], d.get('pct'), d.get('active'), d.get('read'), d.get('write')) for d in snap.get('disks') or []]}")
        f = snap.get("fps") or {}
        log(f"DEBUG fps {f.get('fps')} app {f.get('app')} pin {f.get('pin')} status {f.get('status')} apps {col.fps.apps()[:5]} // net users {len(n.get('users') or [])} ({col.net_users.status})")
        o, pk = snap.get("obs") or {}, snap.get("parsec") or {}
        log(f"DEBUG obs {o.get('status')} live {o.get('live')} rec {o.get('rec')} // parsec {pk.get('status')} up {[u['user'] for u in pk.get('up') or []]} hosts {len(pk.get('hosts') or [])}")
        log("DEBUG sections ms // " + " ".join(f"{k} {v:.0f}" for k, v in (getattr(col, "lap", None) or {}).items()) + f" // threads {threading.active_count()}")


# --== COOLING CHECK ==--

COOL_ROOM = 25
COOL_MIN_W = {"cpu": 40, "gpu": 60}


# -= Degrees above a 25 C room per watt, only under real load; lower means better cooling =-
def add_cooling(snap):
    for part, floor in COOL_MIN_W.items():
        p = snap.get(part)
        if not p:
            continue
        temp, power = p.get("temp"), p.get("power")
        p["cool"] = round((temp - COOL_ROOM) / power, 3) if temp and power and power >= floor and temp > COOL_ROOM else None
    snap["cooling"] = HISTORY.cooling()


# --== LONG HISTORY + ALERT LOG ==--

TALLY = Tally()
GAMES = Games()
BATTERIES = Batteries()
LOW_BATT = set()


FANS = FanControl()
FAN_SEEN = {}
FAN_HOT = 70
FAN_WAIT = 20


# -= Store the fan curves; demo mode keeps them in memory =-
def keep_curves(curves, demo=False):
    if demo:
        CFG["fan_curves"] = curves
    else:
        save_key("fan_curves", curves)


# -= Unlock, lock or set a fan from the page. Unlock needs the page to send the words the user agreed to =-
def fans_post(data):
    demo = bool(STATE.get("demo"))
    act = data.get("act")
    if act == "unlock":
        if data.get("agree") != "I UNDERSTAND":
            return {"ok": False, "error": "NOT CONFIRMED"}
        save_key("fan_control", True)
        log("FAN CONTROL UNLOCKED BY THE USER")
        return {"ok": True, "on": True}
    if act == "lock":
        save_key("fan_control", False)
        FANS.release(CFG, "LOCKED", demo=demo)
        return {"ok": True, "on": False}
    with STATE["lock"]:
        fans = {f.get("ctl"): f for f in (STATE.get("stats") or {}).get("fans") or [] if f.get("ctl")}
    if act == "curve":
        ids, curve = data.get("ids"), FanControl.clean_curve(data)
        if not CFG.get("fan_control"):
            return {"ok": False, "error": "FAN CONTROL IS LOCKED"}
        if not curve or not isinstance(ids, list) or not ids or any(str(i) not in fans for i in ids):
            return {"ok": False, "error": "THIS CURVE CANNOT BE USED"}
        keep_curves({**FANS.curves(CFG), **{str(i): curve for i in ids}}, demo)
        FANS.renew([str(i) for i in ids])
        log(f"FAN CURVE SAVED FOR {', '.join(map(str, ids))}: {curve['src']} {curve['points']}")
        return {"ok": True, "curve": curve}
    if act == "set":
        pct, sid = data.get("pct"), str(data.get("id", ""))
        if CFG.get("fan_control") and sid in fans and sid in FANS.curves(CFG):
            keep_curves({k: v for k, v in FANS.curves(CFG).items() if k != sid}, demo)
            FANS.renew([sid])
        return FANS.apply(sid, None if pct is None else int(pct), CFG, set(fans), demo=demo, stop=bool((fans.get(sid) or {}).get("stop")))
    return {"ok": False, "error": "UNKNOWN"}


# -= Tell once when a fan that was spinning sits at 0 RPM for 20 s while the CPU or GPU is 70 C or more =-
def fan_watch(snap, cfg, now, hist=None):
    if not cfg.get("alert_fan"):
        FAN_SEEN.clear()
        return []
    hot = max((snap.get("cpu") or {}).get("temp") or 0, (snap.get("gpu") or {}).get("temp") or 0) >= FAN_HOT
    out = []
    for f in snap.get("fans") or []:
        st = FAN_SEEN.setdefault(f["name"], {"spun": False, "since": None, "told": False})
        if f["rpm"] > 0 or f.get("manual") == 0:
            st.update(spun=f["rpm"] > 0, since=None, told=False)
        elif st["spun"] and hot:
            st["since"] = st["since"] or now
            if not st["told"] and now - st["since"] >= FAN_WAIT:
                st["told"] = True
                (hist or HISTORY).event("FAN STOPPED", None, f"{f['name']} reads 0 RPM while the PC is hot.", cfg, now)
                out.append(f["name"])
        else:
            st["since"] = None
    return out


# -= Tell once when a battery drops to the alert level, and again only after it has been charged =-
def battery_watch(snap, cfg, now, hist=None):
    limit = (cfg.get("alerts") or {}).get("battery_low", 15)
    out = []
    for b in snap.get("batteries") or []:
        if limit and b["pct"] <= limit and not b.get("plugged"):
            if b["name"] not in LOW_BATT:
                LOW_BATT.add(b["name"])
                (hist or HISTORY).event("BATTERY LOW", None, f"{b['name']} is at {b['pct']}%.", cfg, now)
                out.append(b["name"])
        elif b["pct"] > limit + 5 or b.get("plugged"):
            LOW_BATT.discard(b["name"])
    return out


class History(HistoryStore):
    TIERS = {"1h": (5, 720), "24h": (30, 2880), "7d": (300, 2016)}
    FILE = DATA_DIR / "history.json"

    def __init__(self):
        self.lock = threading.Lock()
        self.tiers = {name: {"cur": None, "series": {}, "acc": {}} for name in self.TIERS}
        self.alerts = []
        self.open = {}
        self.closing = {}
        self.saved = time.time()
        self.days = {}
        self.cool = (0, {})
        self.load()

    # -= Add one snapshot =-
    def add(self, snap, cfg, now=None):
        now = now or time.time()
        flat = flatten(snap)
        TALLY.add(flat)
        with self.lock:
            for name, (step, n) in self.TIERS.items():
                t = self.tiers[name]
                self.roll(t, int(now // step), n)
                for k, v in flat.items():
                    acc = t["acc"].setdefault(k, [0, 0])
                    acc[0] += v
                    acc[1] += 1
            self.check(snap, cfg, now)
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            for part in COOL_MIN_W:
                v = flat.get(f"{part}.cool")
                if v:
                    acc = self.days.setdefault(today, {}).setdefault(part, [0.0, 0])
                    acc[0] += v
                    acc[1] += 1
        if now - self.saved > 300 and not self.SAVING.locked():
            threading.Thread(target=self.save, daemon=True).start()

    # -= Average cooling figure for today, the 7 days before and the 30 days before, refreshed once a minute =-
    def cooling(self, now=None):
        now = now or time.time()
        if now - self.cool[0] < 60:
            return self.cool[1]
        day = lambda back: time.strftime("%Y-%m-%d", time.localtime(now - back * 86400))
        out = {}
        with self.lock:
            for part in COOL_MIN_W:
                def avg(lo, hi):
                    got = [self.days[day(b)][part] for b in range(lo, hi) if part in self.days.get(day(b), {})]
                    n = sum(g[1] for g in got)
                    return round(sum(g[0] for g in got) / n, 3) if n >= 60 else None
                out[part] = {"today": avg(0, 1), "week": avg(1, 8), "month": avg(1, 31), "days": sum(1 for d in self.days.values() if part in d)}
        self.cool = (now, out)
        return out

    # -= One tier for the UI, current bucket included =-
    def get(self, name):
        src, keep = {"10m": ("1h", 120), "30m": ("1h", 360), "6h": ("24h", 720), "12h": ("24h", 1440)}.get(name, (None, 0))
        if keep:
            out = self.get(src)
            out["n"] = keep
            out["series"] = {k: v[-keep:] for k, v in out["series"].items()}
            return out
        step, n = self.TIERS.get(name, self.TIERS["24h"])
        with self.lock:
            t = self.tiers.get(name) or self.tiers["24h"]
            self.roll(t, int(time.time() // step), n)
            out = {}
            for k, arr in t["series"].items():
                acc = t["acc"].get(k)
                out[k] = arr[1:] + [round(acc[0] / acc[1], 2) if acc else None]
            cur = t["cur"]
        return {"step": step, "n": n, "end": (cur + 1) * step, "series": out}

    # -= Open, extend and close alert events =-
    def check(self, s, cfg, now):
        a = cfg.get("alerts") or {}
        c, g, r = s.get("cpu") or {}, s.get("gpu") or {}, s.get("ram") or {}
        fps = s.get("fps") or {}
        users = c.get("users") or []
        app = fps.get("app") if fps.get("fps") else (users[0]["name"] if users else None)
        tests = [("CPU TEMP", c.get("temp"), a.get("cpu_temp", 90), "°C"), ("GPU TEMP", g.get("temp"), a.get("gpu_temp", 85), "°C"),
                 ("RAM LOAD", r.get("load"), a.get("ram", 90), "%"),
                 ("COMMIT LIMIT", r.get("commit_pct") if a.get("commit", 90) else None, a.get("commit", 90), "%"),
                 ("CPU THROTTLE", c.get("tctl") if c.get("throttle") else None, 0, "°C TCTL"),
                 ("GPU THROTTLE", g.get("temp") if g.get("throttle") else None, 0, "°C")]
        for d in s.get("disks") or []:
            tests.append((f"DRIVE {d['mount'][:2]} FULL", d.get("pct"), a.get("disk_full", 97), "%"))
        loss = a.get("ping_loss", 25)
        for p in (s.get("net") or {}).get("ping") or []:
            if loss and p.get("sent", 10) >= 10:
                tests.append((f"PING LOSS {p['name']}", round(p.get("loss") or 0, 1), loss, "%"))
        down = offline_for((s.get("net") or {}).get("ping") or []) if cfg.get("alert_offline", True) else None
        tests.append(("CONNECTION LOST", down, 0, " S"))
        for name, value, limit, unit in tests:
            ev = self.open.get(name)
            margin = (1 if unit == "%" and name.startswith("DRIVE") else 2) if ev is not None and limit else 0
            hit = value is not None and value >= limit - margin and (limit or value)
            if hit:
                if ev is None:
                    last = next((x for x in reversed(self.alerts) if x["name"] == name), None)
                    if last and not last.get("interrupted") and last.get("end") and now - last["end"] < 30:
                        ev = last
                        ev["end"] = None
                        self.closing.pop(name, None)
                    else:
                        ev = {"name": name, "start": now, "end": None, "peak": value, "unit": unit, "app": app}
                        log(f"ALERT START {name} {value}{unit} ({app or '-'})")
                        alert_toast(name, value, limit, unit, app, now, cfg)
                        self.alerts.append(ev)
                        del self.alerts[:-300]
                    self.open[name] = ev
                ev["peak"] = max(ev["peak"] or 0, value)
                ev["seen"] = now
                if app and not ev.get("app"):
                    ev["app"] = app
            elif ev is not None and now - ev.get("seen", now) > 5:
                ev["end"] = ev.get("seen", now)
                del self.open[name]
                self.closing[name] = ev
        for name, ev in list(self.closing.items()):
            if now - ev["end"] >= 30:
                del self.closing[name]
                log(f"ALERT END {name} peak {ev['peak']}{ev['unit']} after {ev['end'] - ev['start']:.0f} s")

    # -= Log a one-off happening, such as a new public address, as an alert that has already ended =-
    def event(self, name, app, body, cfg, now=None, private=None):
        now = now or time.time()
        with self.lock:
            self.alerts.append({"name": name, "start": now, "end": now, "peak": None, "unit": "", "app": app})
            del self.alerts[:-300]
        log(f"ALERT EVENT {name} ({app or '-'})")
        return event_toast(name, app, body, cfg, now, private)

    # -= Newest first =-
    def alert_list(self):
        with self.lock:
            return [{k: v for k, v in e.items() if k != "seen"} for e in reversed(self.alerts)]

    # -= Fill a day and a week of fake data for --demo =-
    def fake(self):
        now = time.time()
        for name, (step, n) in self.TIERS.items():
            t = self.tiers[name]
            t["cur"] = int(now // step)
            for k, base, amp in (("cpu.load", 30, 25), ("cpu.temp", 62, 14), ("cpu.clock", 4200, 400), ("cpu.power", 70, 30),
                                 ("gpu.load", 55, 40), ("gpu.temp", 68, 12), ("gpu.hot", 80, 12), ("gpu.clock", 1900, 300),
                                 ("gpu.power", 160, 90), ("gpu.fan", 50, 20), ("ram.load", 45, 12), ("fps", 140, 60),
                                 ("net.down", 6e6, 5e6), ("net.up", 3e5, 2e5), ("ping.ROUTER", 20, 15), ("ping.1.1.1.1", 60, 40)):
                t["series"][k] = [None if (i // 90) % 7 == 3 else round(base + amp * math.sin(i / 37) * math.sin(i / 11 + 1), 2) for i in range(n)]
        self.days = {time.strftime("%Y-%m-%d", time.localtime(now - b * 86400)): {"cpu": [(0.4 + b * 0.006) * 500, 500], "gpu": [(0.21 + b * 0.001) * 500, 500]} for b in range(1, 31)}
        self.alerts = [{"name": "CPU TEMP", "start": now - 5400, "end": now - 4900, "peak": 93, "unit": "°C", "app": "game.exe"},
                       {"name": "CPU THROTTLE", "start": now - 5300, "end": now - 5000, "peak": 95, "unit": "°C TCTL", "app": "game.exe"},
                       {"name": "RAM LOAD", "start": now - 900, "end": now - 700, "peak": 92, "unit": "%", "app": "chrome.exe"}]


HISTORY = History()
HEALTH = health.Health()
HEALTH_TOLD = [0.0]


# --== WINDOWS NOTIFICATIONS ==--

TOAST = {"last": {}, "send": None}
TOAST_GAP = 600
OFFLINE_AFTER = 4


# -= Seconds with no reply from any internet ping target, or None while one still answers =-
def offline_for(pings):
    far = [p for p in pings if p.get("name") != "ROUTER"] or pings
    fails = [p.get("fails") for p in far]
    if not fails or any(f is None or f < OFFLINE_AFTER for f in fails):
        return None
    return min(fails)


# -= Title and line for an alert that just started =-
def toast_text(name, value, limit, unit, app):
    who = f" Top user: {re.sub(r'(?i)[.]exe$', '', app).upper()}." if app else ""
    shown = f"{round(value)}{unit}"
    if name == "CONNECTION LOST":
        return name, f"No reply from the internet for {round(value)} seconds."
    if name.endswith("THROTTLE"):
        return f"{name.split()[0]} THROTTLING", f"Windows is slowing it down to cool it ({shown}).{who}"
    if name.startswith("DRIVE"):
        return f"{name.replace(' FULL', '')} {shown} FULL", f"Over your {limit}{unit} alert."
    title = re.sub(r" (TEMP|LOAD)$", "", name)
    return f"{title} AT {shown}", f"Over your {limit}{unit} alert.{who}"


# -= One Windows notification when an alert starts, never twice in ten minutes for the same alert =-
def alert_toast(name, value, limit, unit, app, now, cfg):
    last = TOAST["last"].get(name)
    toast, acts = cfg.get("alert_toasts"), cfg.get("alert_run") or cfg.get("alert_discord")
    if not (toast or acts) or STATE.get("demo") or (last is not None and now - last < TOAST_GAP):
        return None
    TOAST["last"][name] = now
    title, body = toast_text(name, value, limit, unit, app)
    if acts:
        threading.Thread(target=alert_actions, args=(name, value, unit, app, cfg), daemon=True).start()
    if not toast:
        return None
    log(f"WINDOWS NOTIFICATION: {title}")
    threading.Thread(target=TOAST["send"] or send_toast, args=(title, body), daemon=True).start()
    return title, body


# -= Notification and actions for a one-off happening; private text stays on this PC =-
def event_toast(name, app, body, cfg, now, private=None):
    key = f"{name}:{app or ''}"
    last = TOAST["last"].get(key)
    toast, acts = cfg.get("alert_toasts"), cfg.get("alert_run") or cfg.get("alert_discord")
    if not (toast or acts) or STATE.get("demo") or (last is not None and now - last < TOAST_GAP):
        return None
    TOAST["last"][key] = now
    if acts:
        threading.Thread(target=alert_actions, args=(name, None, "", app, cfg), daemon=True).start()
    if not toast:
        return None
    text = f"{body} {private}" if private else body
    log(f"WINDOWS NOTIFICATION: {name}")
    threading.Thread(target=TOAST["send"] or send_toast, args=(name, text), daemon=True).start()
    return name, text


# --== NETWORK HAPPENINGS ==--

IP_URL = "https://1.1.1.1/cdn-cgi/trace"
IP_EVERY = 600


# -= The public address out of Cloudflare's trace text =-
def trace_ip(text):
    import ipaddress
    for line in str(text).splitlines():
        if line.startswith("ip="):
            try:
                return str(ipaddress.ip_address(line[3:].strip()))
            except ValueError:
                return None
    return None


# -= Ask Cloudflare which address the internet sees us as =-
def fetch_ip():
    req = urllib.request.Request(IP_URL, headers={"User-Agent": "Sysmon"})
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            return trace_ip(resp.read(4096).decode("ascii", "replace"))
    except (OSError, ValueError):
        return None


# -= Watches the public address and tells when it changes; the address is never logged or posted =-
class IpWatch:
    def __init__(self, fetch=fetch_ip):
        self.fetch, self.ip, self.at = fetch, None, 0

    def tick(self, cfg, now, hist=None):
        if not cfg.get("alert_ip"):
            self.ip = None
            return None
        if now - self.at < IP_EVERY:
            return None
        self.at = now
        ip = self.fetch()
        if not ip:
            return None
        old, self.ip = self.ip, ip
        if old and old != ip:
            (hist or HISTORY).event("PUBLIC IP CHANGED", None, "Your internet address is new.", cfg, now, private=f"Was {old}, now {ip}.")
            return ip
        return None

    def loop(self, cfg):
        while True:
            try:
                self.tick(cfg, time.time())
            except Exception as err:
                log(f"IP WATCH ERROR: {err}")
            time.sleep(30)


# -= Remembers every program that has used the network, and tells the first time a new one does =-
class NetSeen:
    SKIP = re.compile(r"^(SYSTEM|PID \d+|svc:.*)$")

    def __init__(self, path=None):
        self.path, self.names, self.loaded, self.fresh = path, set(), False, False

    def load(self):
        self.loaded = True
        try:
            self.names = set(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            self.names, self.fresh = set(), True

    def save(self):
        try:
            self.path.write_text(json.dumps(sorted(self.names)), encoding="utf-8")
        except OSError as err:
            log(f"NET SEEN SAVE FAILED: {err}")

    def tick(self, users, cfg, now, hist=None):
        if not cfg.get("alert_new_net"):
            return []
        if not self.loaded:
            self.load()
        live = {u["name"].lower() for u in users or [] if (u.get("down") or u.get("up")) and not self.SKIP.match(u["name"])}
        new = sorted(live - self.names)
        if not new:
            return []
        self.names |= live
        self.save()
        if self.fresh:
            self.fresh = False
            return []
        for name in new[:5]:
            (hist or HISTORY).event("NEW PROGRAM ONLINE", name, "First time this program has used the network.", cfg, now)
        return new


NET_SEEN = NetSeen(DATA_DIR / "net_seen.json")
IP_WATCH = IpWatch()


# -= The one line Discord and the program get, like GPU THROTTLE // 80°C // GAME =-
def alert_line(name, value, unit, app):
    parts = [name, f"{round(value)}{unit}" if value is not None else None, re.sub(r"(?i)[.]exe$", "", app).upper() if app else None]
    return " // ".join(p for p in parts if p)


# -= Run the user's program and post to their Discord channel when an alert starts =-
def alert_actions(name, value, unit, app, cfg):
    line = alert_line(name, value, unit, app)
    prog = str(cfg.get("alert_run") or "").strip()
    if prog:
        env = {**os.environ, "SYSMON_ALERT": name, "SYSMON_VALUE": "" if value is None else str(round(value, 1)), "SYSMON_UNIT": unit, "SYSMON_APP": app or "", "SYSMON_LINE": line}
        cmd = ["powershell", "-NoProfile", "-File", prog] if prog.lower().endswith(".ps1") else [prog]
        try:
            subprocess.Popen(cmd, env=env, cwd=str(Path(prog).parent) if Path(prog).parent.is_dir() else None)
            log(f"ALERT RAN {Path(prog).name}")
        except OSError as err:
            log(f"ALERT RUN FAILED {prog}: {err}")
    if cfg.get("alert_discord"):
        discord_post(cfg["alert_discord"], line)


# -= True for a Discord channel webhook link =-
def discord_hook(url):
    try:
        u = urllib.parse.urlsplit(str(url).strip())
    except ValueError:
        return False
    return u.scheme == "https" and u.hostname in ("discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com") and u.path.startswith("/api/webhooks/")


# -= Post one line to a Discord webhook =-
def discord_post(url, line):
    if not discord_hook(url):
        log("DISCORD POST SKIPPED: NOT A WEBHOOK LINK")
        return {"ok": False, "error": "NOT A DISCORD WEBHOOK LINK"}
    body = json.dumps({"content": f"**SYSMON** // {line}", "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(str(url).strip(), data=body, headers={"Content-Type": "application/json", "User-Agent": f"Sysmon/{APP_VERSION}"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            ok = 200 <= resp.status < 300
    except urllib.error.HTTPError as err:
        log(f"DISCORD POST FAILED: HTTP {err.code}")
        return {"ok": False, "error": f"DISCORD SAID {err.code}"}
    except (urllib.error.URLError, OSError) as err:
        log(f"DISCORD POST FAILED: {err}")
        return {"ok": False, "error": "COULD NOT REACH DISCORD"}
    log("DISCORD POST SENT")
    return {"ok": ok}


# -= Show it through the tray icon, which Windows lists as Sysmon =-
def send_toast(title, body):
    icon = TRAY.get("icon")
    if icon is None or not getattr(icon, "HAS_NOTIFICATION", False):
        log("WINDOWS NOTIFICATION SKIPPED: TRAY ICON IS OFF")
        return
    try:
        icon.notify(body, title)
    except Exception as err:
        log(f"WINDOWS NOTIFICATION FAILED: {err}")


# --== MEMORY TRACE ==--

# -= Asks the WebView2 debugger which allocators hold the page's memory =-
class MemTrace:
    PORT = 9229
    FIRST, EVERY = 120, 600
    TOP = ("malloc", "v8", "blink_gc", "partition_alloc", "canvas", "cc", "gpu", "skia", "shared_memory", "discardable", "web_cache", "font_caches")
    take, send_frame, recv = ObsWatch.take, ObsWatch.send_frame, ObsWatch.recv

    def __init__(self, port=None):
        self.port = port or self.PORT
        self.first = None
        self.n = 0

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        time.sleep(self.FIRST)
        while True:
            try:
                self.report(self.dump())
            except Exception as err:
                log(f"MEMORY TRACE FAILED: {type(err).__name__} {err}")
            time.sleep(self.EVERY)

    # -= Open the browser debugger socket =-
    def connect(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=3) as res:
            path = "/" + json.loads(res.read())["webSocketDebuggerUrl"].split("/", 3)[3]
        self.buf = b""
        self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("no websocket")

    # -= One command, returning its result and keeping events =-
    def call(self, method, **params):
        self.n += 1
        self.send_frame(json.dumps({"id": self.n, "method": method, "params": params}).encode())
        while True:
            msg = self.recv()
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result") or {}
            self.events.append(msg)

    # -= One detailed dump as {pid: {allocator: bytes}} =-
    def dump(self):
        self.events = []
        self.connect()
        try:
            self.call("Tracing.start", transferMode="ReturnAsStream", traceConfig={
                "includedCategories": ["disabled-by-default-memory-infra"], "excludedCategories": ["*"], "memoryDumpConfig": {"triggers": []}})
            self.call("Tracing.requestMemoryDump", levelOfDetail="detailed")
            self.call("Tracing.end")
            done = next((e for e in self.events if e.get("method") == "Tracing.tracingComplete"), None)
            while not done:
                msg = self.recv()
                done = msg if msg.get("method") == "Tracing.tracingComplete" else None
            parts = []
            while True:
                r = self.call("IO.read", handle=done["params"]["stream"])
                parts.append(base64.b64decode(r["data"]).decode("utf-8", "replace") if r.get("base64Encoded") else r["data"])
                if r.get("eof"):
                    break
        finally:
            self.sock.close()
        return self.parse("".join(parts))

    # -= Sum sizes per allocator name, with addresses folded together =-
    @staticmethod
    def parse(text):
        procs = {}
        for ev in json.loads(text).get("traceEvents", []):
            alloc = ((ev.get("args") or {}).get("dumps") or {}).get("allocators")
            if not alloc:
                continue
            sizes = procs.setdefault(ev.get("pid"), {})
            for name, node in alloc.items():
                attrs = node.get("attrs") or {}
                for field, tag in (("size", ""), ("allocated_objects_size", " [live]")):
                    value = (attrs.get(field) or {}).get("value")
                    if value:
                        key = re.sub(r"0x[0-9A-Fa-f]+|\b[0-9A-F]{32}\b|__[0-9a-f]{8,}", "*", name) + tag
                        sizes[key] = sizes.get(key, 0) + int(value, 16)
        return procs

    # -= Log the page's totals, its biggest entries and what grew since the first dump =-
    def report(self, procs):
        pages = [(sum(v for k, v in d.items() if k in self.TOP), pid, d) for pid, d in procs.items() if "blink_gc" in d and "v8" in d]
        if not pages:
            return log(f"MEMORY TRACE: no page among {len(procs)} processes")
        _, pid, d = max(pages)
        mb = lambda b: f"{b / 1048576:.1f}"
        log(f"MEMORY TRACE pid {pid} MB // " + ", ".join(f"{k} {mb(d[k])}" for k in sorted((k for k in self.TOP if k in d), key=lambda k: -d[k])))
        leaves = [k for k in d if not k.endswith(" [live]") and not any(o.startswith(k + "/") for o in d)]
        log("MEMORY TRACE BIGGEST // " + ", ".join(f"{k} {mb(d[k])}" for k in sorted(leaves, key=lambda k: -d[k])[:14]))
        if self.first is None or self.first[0] != pid:
            self.first = (pid, d)
            return
        base = self.first[1]
        grew = sorted(((d[k] - base.get(k, 0), k) for k in d), reverse=True)[:30]
        log("MEMORY TRACE GREW // " + ", ".join(f"{k} +{mb(g)} ({mb(base.get(k, 0))} > {mb(d[k])})" for g, k in grew if g > 262144))


# --== CSV EXPORT ==--

# -= The user's Downloads folder =-
def downloads_dir():
    if IS_WIN:
        try:
            shell = ctypes.windll.shell32
            out = ctypes.c_wchar_p()
            guid = (ctypes.c_byte * 16)(*bytes.fromhex("90e24d373f126545916439c4925e467b"))
            if shell.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out)) == 0:
                path = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except (OSError, AttributeError):
            pass
    return Path.home() / "Downloads"


# -= Write history and alerts as two CSV files in Downloads =-
def export_csv(span):
    import csv
    if span not in History.TIERS:
        return {"ok": False, "error": "UNKNOWN RANGE"}
    h = HISTORY.get(span)
    keys = sorted(k for k, v in h["series"].items() if any(x is not None for x in v))
    stamp = time.strftime("%Y-%m-%d %H%M")
    folder = downloads_dir()
    folder.mkdir(parents=True, exist_ok=True)
    hist_path, alert_path = folder / f"Sysmon history {span} {stamp}.csv", folder / f"Sysmon alerts {span} {stamp}.csv"
    first = h["end"] - h["n"] * h["step"]
    when = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    rows = 0
    with open(hist_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["time"] + keys)
        for i in range(h["n"]):
            vals = [h["series"][k][i] if i < len(h["series"][k]) else None for k in keys]
            if all(v is None for v in vals):
                continue
            w.writerow([when(first + i * h["step"])] + ["" if v is None else v for v in vals])
            rows += 1
    alerts = [a for a in HISTORY.alert_list() if a["start"] >= first]
    with open(alert_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["start", "end", "alert", "peak", "unit", "top program"])
        for a in reversed(alerts):
            w.writerow([when(a["start"]), when(a["end"]) if a.get("end") else "STILL ON", a["name"], None if a.get("peak") is None else round(a["peak"], 1), a.get("unit"), a.get("app") or ""])
    log(f"CSV EXPORT {span}: {rows} rows, {len(alerts)} alerts")
    return {"ok": True, "folder": str(folder), "files": [hist_path.name, alert_path.name], "rows": rows, "alerts": len(alerts)}


# --== SETTINGS ==--

LOCAL_KEYS = {"monitor", "port", "obs_url", "obs_password", "parsec_watch", "alert_run", "alert_discord", "phone_view", "phone_port", "lhm_url", "presentmon", "nic", "drives", "cpu_fan"}

EDITABLE = ["net_every", "gpu_every", "storage_every", "panel_layouts", "monitor", "theme", "theme_main", "theme_accent", "fullscreen", "fill_window", "on_top", "tray", "hotkey", "profile_hotkey", "auto_profile", "auto_profile_to", "auto_profile_on", "refresh_ms", "anim_fps", "fps_ms", "smoke", "sparks", "roll_numbers", "breathe", "spring_gauges", "peak_ticks", "dial_sweep", "power_on", "pop_open", "draw_in", "key_flash", "theme_fade", "typewriter", "debug_log", "memory_trace", "auto_update", "update_check", "cpu_limit",
            "haze", "packet_flow", "drive_leds", "fan_spin", "grid_drift", "icons", "kind_symbols", "group_helpers", "split_services", "service_min_mb",
            "hover_card", "hover_ms", "about_web", "rankings", "health_log", "alert_health", "rest_unwatched", "rest_hidden", "detail_range", "graph_scale", "graph_style", "parsec_s", "fps_source", "fps_switch_s", "frame_time", "cores_card", "game_history", "batteries", "panels", "show_throttle", "show_specs", "hologram", "holo_heat", "neon_bloom", "liquid_ram", "warp_stars", "warp_style", "snow", "snow_when", "tilt", "crt_tube", "crt_strength", "away_mode", "away_min", "show_frozen", "sleep_hidden", "sleep_after_s", "alert_toasts", "alert_offline", "alert_fan", "alert_ip", "alert_new_net", "alert_run", "alert_discord", "tray_temps", "small_screen", "phone_view", "phone_port",
            "overlay", "overlay_show", "overlay_hotkey", "overlay_corner", "overlay_size", "overlay_items",
            "temp_warn", "temp_hot", "alerts", "lhm_url", "lhm_auto", "presentmon", "ping_hosts",
            "cpu_fan", "nic", "drives", "board_label", "ram_label", "port", "obs_url", "obs_password", "parsec_watch"]
RESTART_KEYS = {"fullscreen", "tray", "hotkey", "profile_hotkey", "overlay_hotkey", "presentmon", "ping_hosts", "port"}
LIMITS = {"net_every": (1, 20), "storage_every": (1, 20), "gpu_every": (1, 20), "refresh_ms": (250, 5000), "anim_fps": (0, 60), "fps_ms": (50, 2000), "cpu_limit": (0, 115), "port": (1024, 65535), "monitor": (1, 16),
          "service_min_mb": (1, 500), "hover_ms": (0, 3000), "parsec_s": (10, 600), "fps_switch_s": (0, 30), "ping_loss": (0, 100), "battery_low": (0, 100),
          "crt_strength": (10, 100), "away_min": (1, 120), "phone_port": (1024, 65535), "overlay_size": (75, 150), "sleep_after_s": (10, 600)}
CHOICES = {"theme": ("blue", "amber", "green", "white", "red", "purple", "pink", "cyan", "custom"), "detail_range": ("1m", "10m", "30m", "1h", "6h", "12h", "24h", "7d"), "fps_source": ("games", "focus"), "warp_style": ("soft", "dust", "edge"), "snow_when": ("december", "always"), "graph_scale": ("full", "zoom"), "graph_style": ("line", "bars", "blocks"),
           "auto_profile_to": ("minimal", "low", "light"), "auto_profile_on": ("both", "game", "throttle"), "small_screen": ("scroll", "shrink"),
           "overlay_show": ("game", "hotkey"), "overlay_corner": ov.CORNERS}
UI_KEYS = ("panel_layouts", "theme", "hotkey", "profile_hotkey", "theme_main", "theme_accent", "fill_window", "peak_ticks", "dial_sweep", "power_on", "pop_open", "draw_in", "key_flash", "theme_fade", "refresh_ms", "anim_fps", "fps_ms", "auto_update", "smoke", "sparks", "roll_numbers", "breathe", "spring_gauges", "typewriter", "debug_log", "temp_warn", "temp_hot", "alerts",
           "haze", "packet_flow", "drive_leds", "fan_spin", "grid_drift", "icons", "kind_symbols", "hover_card", "hover_ms", "detail_range", "graph_scale", "graph_style", "frame_time", "cores_card", "game_history", "batteries", "panels", "show_throttle", "show_specs", "hologram", "holo_heat", "neon_bloom", "liquid_ram", "warp_stars", "warp_style", "snow", "snow_when", "tilt", "crt_tube", "crt_strength", "away_mode", "away_min", "show_frozen", "small_screen",
           "overlay", "overlay_corner", "overlay_size", "overlay_items")

HEX_KEYS = ("theme_main", "theme_accent")


# -= Coerce one value to the type of its default =-
def clean_value(key, value, default):
    if isinstance(default, bool):
        return bool(value)
    if isinstance(default, int):
        lo, hi = LIMITS.get(key, (0, 1000))
        return max(lo, min(hi, int(float(value))))
    if key in CHOICES:
        return value if value in CHOICES[key] else default
    if key in HEX_KEYS:
        value = str(value).strip().lower()
        return value if re.fullmatch(r"#[0-9a-f]{6}", value) else default
    if key == "alert_discord" and str(value).strip() and not discord_hook(value):
        raise ValueError("NOT A DISCORD WEBHOOK LINK")
    if key == "alert_run":
        return str(value).strip().strip('"')[:260]
    if isinstance(default, str):
        return str(value).strip()[:200]
    if key == "overlay_items":
        return ov.clean_items(value)
    if key == "panel_layouts":
        result = {}
        for profile in map(str, range(-1, len(PROFILES))):
            layout = value.get(profile)
            if isinstance(layout, dict):
                result[profile] = {k: [max(0, min(7, int(v[0]))), max(1, min(12, int(v[1])))]
                                   for k, v in layout.items() if k in DEFAULT_CONFIG["panels"] and isinstance(v, list) and len(v) == 2}
        return result
    if key == "panels":
        want = {str(x).strip().lower() for x in (value.split(",") if isinstance(value, str) else list(value))}
        return [p for p in default if p in want] or list(default)
    if isinstance(default, list):
        items = value.split(",") if isinstance(value, str) else list(value)
        return [str(x).strip() for x in items if str(x).strip()][:16]
    if isinstance(default, dict):
        return {k: clean_value(k, value.get(k, v), v) for k, v in default.items()}
    raise ValueError(key)


# -= Current editable settings and what the screen needs =-
def settings_view():
    mons = list_monitors()
    return {"config": {k: AUTO.saved.get(k, CFG[k]) if AUTO.saved else CFG[k] for k in EDITABLE}, "restart": sorted(RESTART_KEYS), "profiles": {"keys": PROFILE_KEYS, "list": PROFILES}, "folder": str(DATA_DIR),
            "defaults": {k: DEFAULT_CONFIG[k] for k in EDITABLE},
            "monitors": [{"num": m["num"], "label": f"DISPLAY {m['num']}  {m['w']}x{m['h']}" + ("  PRIMARY" if m["primary"] else "")} for m in mons]}


# -= Validate, apply live and write config.json =-
def save_settings(data):
    if set(data) != {"panel_layouts"}:
        AUTO.release(quiet=True)
    changed = {}
    for key in EDITABLE:
        if key in data:
            val = clean_value(key, data[key], DEFAULT_CONFIG[key])
            if val != CFG[key]:
                changed[key] = val
    if not changed:
        return {"ok": True, "changed": [], "restart": False}
    try:
        disk = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    except (OSError, ValueError):
        disk = {}
    disk.update(changed)
    CONFIG_PATH.write_text(json.dumps(disk, indent=2), encoding="utf-8")
    CFG.update(changed)
    log(f"SETTINGS SAVED: {', '.join(changed)}")
    if {"parsec_watch", "parsec_s"} & set(changed) and STATE.get("parsec"):
        STATE["parsec"].wake.set()
    if {"phone_view", "phone_port"} & set(changed):
        phone_sync()
    if OVERLAY_KEYS & set(changed):
        OVERLAY["wake"].set()
    api = WINDOW_API.get("api")
    if api and ("monitor" in changed or "on_top" in changed):
        mon = pick_monitor(list_monitors(), CFG["monitor"])
        if mon and CFG["fullscreen"]:
            api.place(mon)
    return {"ok": True, "changed": sorted(changed), "restart": bool(RESTART_KEYS & set(changed))}


# -= Write the settings that make sense on another PC to a file in Downloads =-
def export_settings():
    view = settings_view()["config"]
    body = {"sysmon_settings": 1, "version": APP_VERSION, "config": {k: v for k, v in view.items() if k not in LOCAL_KEYS}}
    folder = downloads_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Sysmon settings {time.strftime('%Y-%m-%d %H%M')}.json"
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    log(f"SETTINGS EXPORT: {len(body['config'])} settings")
    return {"ok": True, "folder": str(folder), "file": path.name, "count": len(body["config"])}


# -= Read a settings file; passwords, links, programs to run and this PC's hardware picks are never taken from it =-
def import_settings(path):
    try:
        if Path(path).stat().st_size > 1_000_000:
            return {"ok": False, "error": "NOT A SYSMON SETTINGS FILE"}
        body = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"ok": False, "error": "COULD NOT READ THAT FILE"}
    got = body.get("config") if isinstance(body, dict) and body.get("sysmon_settings") else None
    if not isinstance(got, dict):
        return {"ok": False, "error": "NOT A SYSMON SETTINGS FILE"}
    good, skipped = {}, []
    for key, value in got.items():
        if key not in EDITABLE or key in LOCAL_KEYS:
            skipped.append(key)
            continue
        try:
            good[key] = clean_value(key, value, DEFAULT_CONFIG[key])
        except (ValueError, TypeError, AttributeError):
            skipped.append(key)
    result = save_settings(good)
    log(f"SETTINGS IMPORT: {len(result['changed'])} changed, {len(skipped)} skipped")
    return {**result, "skipped": sorted(skipped), "read": len(good)}


# -= Ask for a settings file through the window's file picker, then take it in =-
def pick_settings():
    win = WINDOW_API.get("win")
    if not win:
        return {"ok": False, "error": "NO WINDOW TO PICK A FILE IN"}
    import webview
    kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
    got = win.create_file_dialog(kind, file_types=("Sysmon settings (*.json)", "All files (*.*)"))
    if not got:
        return {"ok": False, "error": "NOTHING PICKED"}
    return import_settings(str(got[0] if isinstance(got, (list, tuple)) else got))


# --== PROFILES ==--

PROFILE_KEYS = ["refresh_ms", "anim_fps", "fps_ms",
                "icons", "drive_leds", "fan_spin", "peak_ticks", "key_flash",
                "packet_flow", "typewriter", "spring_gauges", "smoke", "sparks", "dial_sweep", "power_on", "pop_open", "draw_in", "theme_fade", "hologram",
                "neon_bloom", "holo_heat", "breathe", "liquid_ram", "snow", "grid_drift", "haze", "warp_stars", "tilt",
                "roll_numbers", "crt_tube"]
PROFILES = [
    ["MINIMAL", "READINGS EVERY 2 S // NO MOTION // NO ICONS", [2000, 0, 1000] + [0] * 27],
    ["LOW", "READINGS EVERY 1 S // 10 FPS // ICONS, DRIVE LIGHTS, FAN, PEAK MARKS, KEY FLASH", [1000, 10, 500] + [1] * 5 + [0] * 22],
    ["LIGHT", "READINGS EVERY 750 MS // 15 FPS // LOW PLUS PANEL MOTION // NO GLOW, AMBIENCE, SNOW OR TILT", [750, 15, 250] + [1] * 16 + [0] * 11],
    ["BALANCED", "READINGS EVERY 500 MS // 25 FPS // LIGHT PLUS GLOW, HOLO HEAT, BREATHING, LIQUID RAM, SNOW",
     [500, 25, 125] + [1] * 21 + [0] * 6],
    ["HIGH", "READINGS EVERY 500 MS // 30 FPS // EVERY EFFECT BUT CRT GLASS", [500, 30, 100] + [1] * 26 + [0]],
    ["MAXIMUM", "READINGS EVERY 250 MS // 60 FPS // EVERY EFFECT BUT CRT GLASS", [250, 60, 50] + [1] * 26 + [0]],
]
PROFILE_REV = 4
OLD_BALANCED = [500, 25, 125] + [1] * 25 + [0] * 2
OLD_PROFILE_KEYS = {0: ["refresh_ms", "anim_fps", "fps_ms", "icons", "drive_leds", "fan_spin", "packet_flow", "typewriter", "spring_gauges", "smoke", "sparks", "breathe", "grid_drift", "haze", "roll_numbers"],
                    2: ["refresh_ms", "anim_fps", "fps_ms", "icons", "drive_leds", "fan_spin", "peak_ticks", "key_flash", "packet_flow", "typewriter", "spring_gauges", "smoke", "sparks", "dial_sweep", "power_on", "pop_open", "draw_in", "theme_fade", "hologram", "neon_bloom", "holo_heat", "breathe", "grid_drift", "haze", "liquid_ram", "warp_stars", "roll_numbers"],
                    3: ["refresh_ms", "anim_fps", "fps_ms", "icons", "drive_leds", "fan_spin", "peak_ticks", "key_flash", "packet_flow", "typewriter", "spring_gauges", "smoke", "sparks", "dial_sweep", "power_on", "pop_open", "draw_in", "theme_fade", "hologram", "neon_bloom", "holo_heat", "breathe", "grid_drift", "haze", "liquid_ram", "warp_stars", "snow", "tilt", "roll_numbers", "crt_tube"]}


# -= Profile values as numbers, from a config =-
def profile_values(cfg):
    return [int(cfg[k]) for k in PROFILE_KEYS]


# -= Index of the preset the config matches, or -1 for a custom mix =-
def profile_index(cfg):
    now = profile_values(cfg)
    return next((i for i, p in enumerate(PROFILES) if p[2] == now), -1)


# -= A config from an older profile list moves onto the same preset, once =-
def upgrade_profiles(cfg, path):
    if cfg.get("profile_rev", 0) >= PROFILE_REV:
        return None
    rev = cfg.get("profile_rev", 0)
    keys = OLD_PROFILE_KEYS[3 if rev >= 3 else 2 if rev >= 2 else 0]
    pick = [PROFILE_KEYS.index(k) for k in keys]
    now = [int(cfg[k]) for k in keys]
    looks = [(p[0], p[2]) for p in PROFILES] + [("BALANCED", OLD_BALANCED)]
    name = next((n for n, v in looks if [v[i] for i in pick] == now), None)
    hit = next((p for p in PROFILES if p[0] == name), None)
    change = {k: (v if i < 3 else bool(v)) for i, (k, v) in enumerate(zip(PROFILE_KEYS, hit[2]))} if hit else {}
    mine = cfg.get("profile_custom") or []
    if len(mine) == len(keys) and keys != PROFILE_KEYS:
        had = dict(zip(keys, mine))
        change["profile_custom"] = [had.get(k, int(DEFAULT_CONFIG[k])) for k in PROFILE_KEYS]
    change["profile_rev"] = PROFILE_REV
    cfg.update(change)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data.update(change)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except (OSError, ValueError) as err:
        log(f"COULD NOT SAVE PROFILE UPGRADE: {err}")
    return hit[0] if hit else None


# -= Tell the page its settings changed, with a line to show =-
def notify_page(title, sub=""):
    STATE["note"] = {"rev": STATE.get("note", {}).get("rev", 0) + 1, "title": title, "sub": sub}


# -= Step to the next profile; a custom mix is kept as the last stop of the ring =-
def cycle_profile(step=1):
    AUTO.release(quiet=True)
    at = profile_index(CFG)
    if at < 0:
        save_key("profile_custom", profile_values(CFG))
    ring = [p[2] for p in PROFILES] + ([CFG["profile_custom"]] if len(CFG.get("profile_custom") or []) == len(PROFILE_KEYS) else [])
    at = (at if at >= 0 else len(ring) - 1) + step
    vals = ring[at % len(ring)]
    save_settings(dict(zip(PROFILE_KEYS, vals)))
    name = PROFILES[at % len(ring)][0] if at % len(ring) < len(PROFILES) else "CUSTOM"
    log(f"PROFILE {name}")
    notify_page(f"PROFILE: {name}", f"{at % len(ring) + 1} OF {len(ring)}")
    return name


# -= Drops to a lighter profile while a game runs or the CPU throttles, in memory only =-
class AutoProfile:
    ENGAGE, RELEASE = 5, 30

    def __init__(self):
        self.saved, self.since, self.clear = None, None, None

    # -= Why to go light right now, or None =-
    @staticmethod
    def reason(snap):
        mode = CFG.get("auto_profile_on")
        if mode != "throttle" and "game" in (snap.get("kinds") or {}).values():
            return "GAME RUNNING"
        if mode != "game" and (snap.get("cpu") or {}).get("throttle"):
            return "CPU THROTTLING"
        return None

    # -= Called with every snapshot =-
    def tick(self, snap, now=None):
        now = time.time() if now is None else now
        why = self.reason(snap) if CFG.get("auto_profile") and snap.get("ok", True) else None
        if not CFG.get("auto_profile"):
            return self.release()
        if why and not self.saved:
            self.since = self.since or now
            if now - self.since >= self.ENGAGE:
                self.engage(why)
        elif why:
            self.clear = None
        elif self.saved:
            self.clear = self.clear or now
            if now - self.clear >= self.RELEASE:
                self.release()
        else:
            self.since = None

    # -= Apply the lighter profile without ever making a setting heavier =-
    def engage(self, why):
        name = str(CFG.get("auto_profile_to")).upper()
        target = dict(zip(PROFILE_KEYS, next((p[2] for p in PROFILES if p[0] == name), PROFILES[1][2])))
        light = {k: max(CFG[k], v) if k in ("refresh_ms", "fps_ms") else min(CFG[k], v) if k == "anim_fps" else bool(CFG[k] and v) for k, v in target.items()}
        self.since = self.clear = None
        if all(CFG[k] == v for k, v in light.items()):
            return
        self.saved = {k: CFG[k] for k in PROFILE_KEYS}
        CFG.update(light)
        log(f"AUTO PROFILE {name} ({why})")
        notify_page(f"AUTO PROFILE: {name}", why)

    # -= Put the user's own settings back =-
    def release(self, quiet=False):
        if not self.saved:
            return
        CFG.update(self.saved)
        self.saved, self.since, self.clear = None, None, None
        log("AUTO PROFILE OFF")
        if not quiet:
            notify_page("AUTO PROFILE OFF", "BACK TO YOUR SETTINGS")


AUTO = AutoProfile()


# -= Start a fresh copy, which closes this one =-
# -= Environment for a new copy of the exe, so it unpacks its own files instead of sharing ours =-
def fresh_env(env=None):
    env = {k: v for k, v in (os.environ if env is None else env).items() if not k.startswith(("_PYI_", "_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def restart_app(why="RESTART REQUESTED FROM SETTINGS"):
    if FROZEN:
        args = [sys.executable]
    else:
        exe = Path(sys.executable)
        windowed = exe.with_name("pythonw.exe")
        args = [str(windowed if IS_WIN and windowed.exists() else exe), str(Path(__file__).resolve())]
    args += [a for a in sys.argv[1:]]
    log(why)
    flags = 0x00000008 | 0x00000200 if IS_WIN else 0
    subprocess.Popen(args, cwd=str(APP_DIR), creationflags=flags, close_fds=True, env=fresh_env() if FROZEN else None)


# --== AUTO UPDATE ==--

# -= Swaps in the newest release build, for people who run Sysmon.exe =-
class Updater:
    API = "https://api.github.com/repos/MerrickBro/Sysmon/releases/latest"
    ASSET, ROOT, EXE = "Sysmon-windows.zip", "Sysmon/", "Sysmon.exe"
    FIRST, EVERY = 60, 6 * 3600
    LOCK = threading.Lock()
    KEEP = {"config.json", "history.json", "parsec_session.json", "sysmon.log", "sysmon.old.log", "sysmon.pid"}

    def __init__(self, app_dir=APP_DIR, version=APP_VERSION):
        self.dir, self.version = Path(app_dir), version

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        self.sweep()
        due = time.time() + self.FIRST
        while True:
            time.sleep(15)
            if not CFG.get("auto_update") or CFG.get("hold_version") or time.time() < due:
                continue
            due = time.time() + self.EVERY
            try:
                if self.run():
                    return
                log(f"UPDATE CHECK: {self.version} is the newest")
            except Exception as err:
                log(f"UPDATE FAILED: {type(err).__name__} {err}")

    # -= (1, 0, 152) from "v1.0.152 (abc1234)" =-
    @staticmethod
    def number(text):
        m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", text or "")
        return tuple(int(x) for x in m.groups()) if m else None

    # -= Tag, download link and checksum of a release newer than this build =-
    def pick(self, release, any_tag=False):
        tag, mine = self.number(release.get("tag_name")), self.number(self.version)
        if not tag or not mine or (tag <= mine and not any_tag) or release.get("draft") or release.get("prerelease"):
            return None
        for asset in release.get("assets") or []:
            url = asset.get("browser_download_url") or ""
            if asset.get("name") == self.ASSET and url.startswith("https://github.com/MerrickBro/Sysmon/releases/download/"):
                digest = asset.get("digest") or ""
                return {"tag": release["tag_name"], "url": url, "sha256": digest[7:] if digest.startswith("sha256:") else None}
        return None

    # -= Fetch the zip, checking its checksum when GitHub gives one =-
    def download(self, found):
        path = self.dir / "update.zip"
        sha = hashlib.sha256()
        req = urllib.request.Request(found["url"], headers={"User-Agent": "Sysmon-updater"})
        with urllib.request.urlopen(req, timeout=30) as res, open(path, "wb") as out:
            for chunk in iter(lambda: res.read(1 << 16), b""):
                sha.update(chunk)
                out.write(chunk)
        if found["sha256"] and sha.hexdigest() != found["sha256"]:
            path.unlink()
            raise ValueError("checksum does not match the release")
        return path

    # -= Put the new files in place; the running exe is renamed aside, never overwritten =-
    def install(self, zip_path):
        with zipfile.ZipFile(zip_path) as z:
            names = [n for n in z.namelist() if n.startswith(self.ROOT) and not n.endswith("/")]
            if self.ROOT + self.EXE not in names or z.getinfo(self.ROOT + self.EXE).file_size < 1 << 20:
                raise ValueError("no Sysmon.exe in the download")
            fresh = self.dir / "Sysmon.new.exe"
            fresh.write_bytes(z.read(self.ROOT + self.EXE))
            for name in names:
                rel = Path(name[len(self.ROOT):])
                if rel.is_absolute() or ".." in rel.parts or rel.name.lower() in self.KEEP or str(rel) == self.EXE:
                    continue
                try:
                    (self.dir / rel).parent.mkdir(parents=True, exist_ok=True)
                    (self.dir / rel).write_bytes(z.read(name))
                except OSError:
                    pass
        live, old = self.dir / self.EXE, self.dir / "Sysmon.old.exe"
        if old.exists():
            old.unlink()
        if live.exists():
            live.rename(old)
        try:
            fresh.rename(live)
        except OSError:
            old.rename(live)
            raise
        Path(zip_path).unlink()

    # -= Remove what the last update left behind =-
    def sweep(self):
        for name in ("Sysmon.old.exe", "Sysmon.new.exe", "update.zip"):
            try:
                (self.dir / name).unlink()
            except OSError:
                pass

    # -= Check once; True when a new build was installed and a restart is on its way =-
    def run(self):
        with self.LOCK:
            return self.run_locked()

    def run_locked(self):
        req = urllib.request.Request(self.API, headers={"User-Agent": "Sysmon-updater", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as res:
            found = self.pick(json.loads(res.read()))
        if not found:
            return False
        log(f"UPDATE FOUND {found['tag']} (running {self.version})")
        if CFG.get("hold_version"):
            save_key("hold_version", "")
        return self.apply(found)

    # -= Download, swap and restart into the given build =-
    def apply(self, found):
        self.install(self.download(found))
        log(f"UPDATE INSTALLED {found['tag']}, restarting")
        win = WINDOW_API.get("win")
        if win:
            try:
                win.evaluate_js(f"toast({json.dumps('UPDATED TO ' + found['tag'])}, 'RESTARTING IN A MOMENT')")
            except Exception:
                pass
        time.sleep(6)
        restart_app("RESTART AFTER UPDATE")
        return True



# --== VERSIONS ==--

class Versions:
    API = "https://api.github.com/repos/MerrickBro/Sysmon/releases?per_page=100"
    FLOOR = (2, 11, 0)
    CACHE = 600

    def __init__(self, version=APP_VERSION, exe=FROZEN):
        self.version, self.exe = version, exe
        self.cache, self.at = [], 0.0
        self.details = {}

    # -= Every release GitHub lists, newest first =-
    def fetch(self):
        req = urllib.request.Request(self.API, headers={"User-Agent": "Sysmon-updater", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read())

    # -= Change titles from GitHub's generated notes =-
    @staticmethod
    def notes(body):
        out = []
        for line in (body or "").splitlines():
            line = line.strip()
            if line.startswith(("* ", "- ")):
                text = re.sub(r"\s+by @\S+\s+in\s+\S+$", "", line[2:]).strip()
                text = re.sub(r"\s*\(#\d+\)$", "", text)
                if text:
                    out.append(text[:140])
        return out[:12]

    # -= Pull request numbers named in a release's notes =-
    @staticmethod
    def prs(body):
        return list(dict.fromkeys(int(n) for n in re.findall(r"/pull/(\d+)", body or "")))[:6]

    # -= A pull request's write-up as plain lines: ["h", heading] or ["", text], without links, marks, the test section or the tool footer =-
    @staticmethod
    def clean(body):
        out, skip = [], False
        for line in (body or "").replace("\r", "").splitlines():
            line = line.strip()
            if line.startswith("#"):
                skip = bool(re.match(r"#+\s*(test|how it was checked)", line, re.I))
            if skip or not line or "claude.ai/" in line or "Generated with" in line or "Co-Authored-By" in line or line.startswith(("<!--", "---")):
                continue
            head = line.startswith("#")
            line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line.lstrip("# "))
            line = re.sub(r"[`*]{1,2}", "", line).strip()
            if line:
                out.append(["h" if head else "", line[:700]])
        return out[:40]

    # -= The longer write-up of one change, fetched once when a row is opened =-
    def detail(self, pr, fetch=None):
        pr = int(pr)
        if pr not in self.details:
            try:
                if fetch:
                    got = fetch(pr)
                else:
                    req = urllib.request.Request(f"https://api.github.com/repos/MerrickBro/Sysmon/pulls/{pr}", headers={"User-Agent": "Sysmon-updater", "Accept": "application/vnd.github+json"})
                    with urllib.request.urlopen(req, timeout=10) as res:
                        got = json.loads(res.read())
                self.details[pr] = {"ok": True, "pr": pr, "title": str(got.get("title") or "")[:200], "lines": self.clean(got.get("body"))}
            except Exception as e:
                log(f"VERSION DETAIL {pr} FAILED: {type(e).__name__} {e}")
                return {"ok": False, "pr": pr, "error": "CAN'T REACH GITHUB"}
        return self.details[pr]

    # -= Rows for the pop-out; switch only to builds that can switch back =-
    def rows(self, releases):
        mine = Updater.number(self.version)
        up = Updater(version=self.version)
        out = []
        for rel in releases:
            tag = Updater.number(rel.get("tag_name"))
            if not tag or rel.get("draft") or rel.get("prerelease"):
                continue
            here = tag == mine
            can = bool(self.exe and not here and tag >= self.FLOOR and up.pick(rel, any_tag=True))
            out.append({"tag": rel["tag_name"], "date": (rel.get("published_at") or "")[:10], "notes": self.notes(rel.get("body")), "prs": self.prs(rel.get("body")), "running": here, "switch": can})
        out.sort(key=lambda r: Updater.number(r["tag"]), reverse=True)
        return out

    # -= Cached list for the page =-
    def view(self, fetch=None, now=None):
        now = now or time.time()
        try:
            if now - self.at > self.CACHE or not self.cache:
                self.cache, self.at = (fetch or self.fetch)(), now
            err = None
        except Exception as e:
            log(f"VERSION LIST FAILED: {type(e).__name__} {e}")
            err = f"{type(e).__name__} {e}"[:120].upper()
        return {"ok": err is None, "error": err, "running": self.version.split(" ")[0], "hold": CFG.get("hold_version") or "", "exe": self.exe, "list": self.rows(self.cache)}

    # -= Install a chosen build; holding auto updates when it is not the newest =-
    def switch(self, tag, fetch=None):
        rows = {r["tag"]: r for r in self.rows(self.cache)}
        if tag not in rows or not rows[tag]["switch"]:
            return {"ok": False, "error": "THAT VERSION CAN'T BE SWITCHED TO"}
        newest = max(rows, key=Updater.number)
        rel = next(r for r in self.cache if r.get("tag_name") == tag)
        found = Updater(version=self.version).pick(rel, any_tag=True)
        before = CFG.get("hold_version") or ""
        save_key("hold_version", "" if tag == newest else tag)
        log(f"VERSION SWITCH TO {tag} (running {self.version}, hold {CFG.get('hold_version') or 'off'})")
        threading.Thread(target=self.go, args=(found, before), daemon=True).start()
        return {"ok": True, "tag": tag}

    def go(self, found, before=""):
        try:
            with Updater.LOCK:
                Updater(version=self.version).apply(found)
        except Exception as err:
            save_key("hold_version", before)
            log(f"VERSION SWITCH FAILED: {type(err).__name__} {err}")
            notify_page("SWITCH FAILED", f"{type(err).__name__} {err}"[:100].upper())


# --== VERSION WATCH ==--

# -= Tells the screen which version runs and whether GitHub has a newer release =-
class VersionWatch:
    FIRST, EVERY = 45, 6 * 3600

    def __init__(self, version=APP_VERSION):
        self.version = version
        self.view = {"version": version.split(" ")[0] if Updater.number(version) else version, "latest": None, "newer": False, "exe": FROZEN}

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        due = time.time() + self.FIRST
        while True:
            time.sleep(15)
            if not CFG.get("update_check"):
                self.view = {**self.view, "latest": None, "newer": False}
            elif time.time() >= due:
                due = time.time() + self.EVERY
                try:
                    self.check(self.fetch())
                except Exception as err:
                    log(f"VERSION CHECK FAILED: {type(err).__name__} {err}")

    # -= The newest release as GitHub describes it =-
    @staticmethod
    def fetch():
        req = urllib.request.Request(Updater.API, headers={"User-Agent": "Sysmon-updater", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read())

    # -= A check asked for from the settings screen; install starts the download in the exe =-
    def now(self, install=False, fetch=None, exe=FROZEN):
        try:
            self.check((fetch or self.fetch)())
        except Exception as err:
            log(f"VERSION CHECK FAILED: {type(err).__name__} {err}")
            return {"ok": False, "error": f"{type(err).__name__} {err}"[:120]}
        log(f"VERSION CHECK NOW: latest {self.view['latest']}, running {self.version}, newer {self.view['newer']}")
        going = bool(install and exe and self.view["newer"])
        if going:
            threading.Thread(target=self.install, daemon=True).start()
        return {"ok": True, **self.view, "installing": going}

    # -= Download and swap now, telling the page when it fails =-
    def install(self):
        try:
            if not Updater().run():
                notify_page("NO NEWER VERSION", "")
        except Exception as err:
            log(f"UPDATE FAILED: {type(err).__name__} {err}")
            notify_page("UPDATE FAILED", f"{type(err).__name__} {err}"[:100].upper())

    # -= Compare a release to this build =-
    def check(self, release):
        tag, mine = Updater.number(release.get("tag_name")), Updater.number(self.version)
        newer = bool(tag and mine and tag > mine and not release.get("draft") and not release.get("prerelease"))
        if newer and not self.view["newer"]:
            log(f"VERSION: {release['tag_name']} is out (running {self.version})")
        self.view = {**self.view, "latest": release.get("tag_name") if tag else None, "newer": newer}


# -= Put the version block on a snapshot =-
def add_app(snap):
    AUTO.tick(snap)
    idle = None if STATE.get("demo") else system_idle()
    if idle is not None:
        snap["idle_s"] = idle
    watch = STATE.get("version")
    if watch:
        snap["app"] = watch.view
    if STATE.get("note"):
        snap["note"] = STATE["note"]
    if STATE.get("lhm"):
        snap["setup"] = {"lhm": STATE["lhm"].status, "skip": bool(CFG.get("pawnio_skip")), "admin": is_admin() or not IS_WIN}


# --== HTTP SERVER ==--

# -= Seconds since the last key or mouse input anywhere on the PC, or None off Windows =-
def system_idle():
    if not IS_WIN:
        return None
    try:
        class LastInput(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        info = LastInput(ctypes.sizeof(LastInput), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return round(((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000, 1)
    except (OSError, AttributeError):
        return None


# -= Made-up frame times for --demo: steady, with a hitch now and then =-
def demo_frames(now=None):
    now = time.time() if now is None else now
    rng, trace, t = random.Random(int(now // 60)), FrameTrace(), now - 60
    hits = sorted(rng.uniform(now - 58, now - 2) for _ in range(3))
    frames = []
    while t < now:
        ms = 8.4 + rng.random() * 1.2
        if hits and t >= hits[0]:
            ms = 28 + rng.random() * 16
            hits.pop(0)
        t += ms / 1000
        frames.append((t, ms))
    trace.take(next((a for a in ("game.exe", "Discord.exe", "obs64.exe") if a.lower() == STATE.get("demo_pin")), "game.exe"), frames)
    return trace.view()


# -= Frame times of the followed app, for the FPS pop-out =-
def frames_view():
    reader = STATE.get("fps")
    if not CFG.get("frame_time", True):
        return {"cols": [], "stutters": []}
    if reader:
        return reader.trace.view()
    return demo_frames() if STATE.get("demo") else {"cols": [], "stutters": []}


# -= The fast FPS reading =-
def fps_view():
    reader = STATE.get("fps")
    if reader:
        fps, app = reader.read()
        return {"fps": fps, "app": app, "status": reader.status, "pin": reader.pin, "apps": reader.apps()}
    if STATE.get("demo"):
        pin = STATE.get("demo_pin")
        apps = [{"name": "game.exe", "fps": int(119 + 14 * (random.random() - 0.5))}, {"name": "Discord.exe", "fps": 30}, {"name": "obs64.exe", "fps": 60}]
        cur = next((a for a in apps if a["name"].lower() == pin), apps[0])
        return {"fps": cur["fps"], "app": cur["name"], "status": "on", "pin": pin, "apps": apps}
    return {}


# -= One unmasked WebSocket text frame =-
def ws_frame(payload):
    n = len(payload)
    head = bytes([0x81, n]) if n < 126 else bytes([0x81, 126]) + n.to_bytes(2, "big") if n < 65536 else bytes([0x81, 127]) + n.to_bytes(8, "big")
    return head + payload


# --== BYE BYE BLOAT AND THE ? CARD ==--

# -= End or let back bloat programs and extra services =-
def bloat_post(data):
    watch = STATE.get("procs")
    demo, key = not watch, str(data.get("key", ""))
    if data.get("act") == "about":
        return bloat.about(key, demo=demo)
    if data.get("act") == "back":
        return services.let_back(key, demo=demo) if data.get("svc") else bloat.let_back(key, demo=demo)
    keys, svcs, keep = [str(k) for k in data.get("keys") or []], [str(k) for k in data.get("svcs") or []], bool(data.get("keep"))
    rows = dict(getattr(STATE.get("table"), "rows", None) or {})
    done = ([bloat.bye(watch, keys, keep, demo=demo)] if keys or not svcs else []) + ([services.bye(svcs, keep, rows, demo=demo)] if svcs else [])
    out = {"ok": any(r.get("ok") for r in done), "freed": sum(r.get("freed", 0) for r in done)}
    for k in ("ended", "kept", "denied"):
        out[k] = [x for r in done for x in r.get(k, [])]
    out["error"] = "" if out["ok"] else next((r["error"] for r in done if r.get("error")), "")
    return out


# -= Record one reading for the health trends, and once an hour tell about anything that has drifted =-
def health_tick(snap, cfg, now):
    HEALTH.tick(snap, cfg, now)
    if cfg.get("health_log", True) and cfg.get("alert_health") and now - HEALTH_TOLD[0] > 3600:
        HEALTH_TOLD[0] = now
        for text in HEALTH.drifted(now):
            HISTORY.event("HEALTH", None, text, cfg, now)


# -= Once after start: how long Windows took to start lately, and how many programs start with it =-
def health_boots():
    if not CFG.get("health_log", True):
        return
    time.sleep(20)
    try:
        on = sum(1 for x in startup.items().get("items") or [] if x.get("on"))
    except Exception:
        on = None
    rows = health.read_boots()
    HEALTH.boots(rows, on)
    log(f"HEALTH: {len(rows)} WINDOWS STARTS READ, {on} PROGRAMS START WITH WINDOWS")


# -= The HEALTH screen, or off =-
def health_view():
    return HEALTH.view() if CFG.get("health_log", True) else {"off": True}


# -= CPU and GPU names, and the specs rows of the memory and the Windows drive =-
def ranks_parts():
    snap, specs = STATE.get("stats") or {}, STATE.get("specs")
    try:
        seen = (specs.view() or {}) if specs else {}
    except Exception:
        seen = {}
    disks = seen.get("disk") or {}
    drive = disks.get(os.environ.get("SystemDrive", "C:").upper()) or next(iter(disks.values()), None)
    return (snap.get("cpu") or {}).get("name") or "", (snap.get("gpu") or {}).get("name") or "", seen.get("ram"), drive


# -= Switch off Windows 11 features, uninstall apps, or undo the switches =-
def win11_post(data):
    demo, act = bool(STATE.get("demo")), data.get("act")
    if act == "undo":
        return win11.undo(demo=demo)
    if act == "script":
        return win11.open_script(demo=demo)
    if act == "apply":
        return win11.start([str(k) for k in data.get("switches") or []][:40], [str(k) for k in data.get("apps") or []][:40], demo=demo)
    return {"ok": False, "error": "UNKNOWN"}


# --== DRIVE CHECKS ==--

DRIVE_HEALTH, SPEED, FILES = drives.Health(), drives.SpeedTest(), drives.FileWatch()


# -= Status, speed test and busiest files for one drive's pop-out =-
def drive_view(letter, files=False):
    demo, letter = bool(STATE.get("demo")), letter.upper()[:2]
    DRIVE_HEALTH.refresh(demo)
    disk = next((d for d in (STATE.get("stats") or {}).get("disks") or [] if d.get("mount", "")[:2].upper() == letter), None)
    lhm = (disk or {}).get("health") or {}
    win = DRIVE_HEALTH.get(0 if demo and letter == "C:" else 1 if demo else drive_number(letter), demo)
    status, cls, life = drives.verdict(win, lhm.get("life"))
    out = {"drive": letter, "status": status, "cls": cls, "life": life, "read_errors": (win or {}).get("re"), "write_errors": (win or {}).get("we"),
           "windows": (win or {}).get("h"), "test": SPEED.view(letter, demo)}
    if files:
        if demo:
            out["files"] = {"status": "on", "rows": drives.demo_files(letter)}
        else:
            FILES.want(is_admin())
            procs = STATE.get("procs")
            out["files"] = {"status": FILES.status, "rows": FILES.read(letter, procs.pid_names() if procs else {}) if FILES.status == "on" else []}
    return out


# -= Start a speed test =-
def drive_post(data):
    return SPEED.start(str(data.get("drive", "")), demo=bool(STATE.get("demo")))


# -= The rankings screen, or off =-
def ranks_view():
    if not CFG.get("rankings"):
        return {"off": True}
    test = bench.view(demo=not STATE.get("procs"))
    return {**ranks.view(*ranks_parts(), write=(test["last"] or {}).get("drive")), "test": test}


# -= Update the list, run the quick test, or open one part on another ranking site =-
def ranks_post(data):
    if not CFG.get("rankings"):
        return {"ok": False, "error": "RANKINGS ARE OFF"}
    if data.get("act") == "update":
        return ranks.update()
    if data.get("act") == "test":
        return {"ok": True} if bench.start(demo=not STATE.get("procs")) else {"ok": False, "error": "ALREADY RUNNING"}
    cpu, gpu = ranks_parts()[:2]
    kind = "gpu" if data.get("kind") == "gpu" else "cpu"
    url = ranks.link(str(data.get("site", "")), kind, gpu if kind == "gpu" else cpu)
    if not url:
        return {"ok": False, "error": "NO SUCH SITE"}
    if STATE.get("procs"):
        import webbrowser
        webbrowser.open(url)
    return {"ok": True, "url": url}


WHAT = {}


# -= The ? card: facts at once, then cost and web text, or the page in the browser =-
def what_post(data):
    kind, key, act = str(data.get("kind", "")), str(data.get("key", "")), data.get("act")
    demo = not STATE.get("procs")
    if act == "facts" or (kind, key) not in WHAT:
        card = about.what(kind, key, STATE.get("procs"), demo=demo)
        if not card.get("ok"):
            return card
        WHAT.clear()
        WHAT[(kind, key)] = card
    card = WHAT[(kind, key)]
    if act == "open":
        if not demo:
            import webbrowser
            webbrowser.open(about.link(card))
        return {"ok": True, "url": about.link(card)}
    if act == "more":
        out = {"ok": True, "cost": about.cost(card["pids"], demo_mb=card.get("demo_mb") if demo else None), "web": CFG.get("about_web", True)}
        if out["web"]:
            out.update({"text": about.DEMO_TEXT.get(key, about.DEMO_TEXT[""])[0], "source": about.DEMO_TEXT.get(key, about.DEMO_TEXT[""])[1]} if demo else about.web_text(card["term"], card["url"]))
        return out
    return {"ok": True, "title": card["title"], "rows": [r for r in card["rows"] if r[1]], "note": card.get("note", ""), "boot": card.get("boot", ""),
            "shared": bool(card.get("shared")), "running": bool(card["pids"]) or card.get("demo_mb") is not None}


# -= A stand-in icon for demo mode: a rounded tile in a colour picked from the name =-
def demo_icon(name, size=64):
    if name.startswith("svc:"):
        return None
    if name == ProcTable.SELF:
        return own_icon()
    r, g, b = [(hashlib.md5(name.encode()).digest()[i] // 2) + 110 for i in range(3)]
    px = bytearray()
    for y in range(size):
        for x in range(size):
            dx, dy = max(10 - x, x - (size - 11), 0), max(10 - y, y - (size - 11), 0)
            inside = dx * dx + dy * dy <= 100
            ring = 14 <= x < size - 14 and 14 <= y < size - 14 and not (22 <= x < size - 22 and 22 <= y < size - 22)
            px += bytes((255, 255, 255, 255) if inside and ring else (r, g, b, 255) if inside else (0, 0, 0, 0))
    return png_bytes(size, size, px)


# -= Hover card details for demo mode =-
def demo_info(name):
    if name == ProcTable.SELF:
        return {"name": name, "kind": "SYSMON ITSELF", "count": 9, "locked": False, "parts": [["msedgewebview2.exe", 6], ["python.exe", 1]],
                "started": time.time() - 600, "file": "MerSysmon (Python script)", "folder": str(APP_DIR), "productname": "MerrickBro Sysmon", "fileversion": APP_VERSION}
    if name.startswith("svc:"):
        return {"name": name, "kind": "WINDOWS SERVICE", "count": 1, "locked": name == "svc:other", "parts": [["svchost.exe", 1]], "started": time.time() - 8000,
                "path": "C:\\Windows\\System32\\svchost.exe", "companyname": "Microsoft Corporation", "fileversion": "10.0.19041.5794", "user": "SYSTEM",
                "services": [{"name": "DPS", "display": "Diagnostic Policy Service", "note": "The Diagnostic Policy Service enables problem detection, troubleshooting and resolution for Windows components."}], "more": 0}
    return {"name": name, "kind": "HAS AN OPEN WINDOW", "count": 6, "locked": False, "parts": [[name, 4], ["conhost.exe", 2]], "started": time.time() - 3600,
            "path": f"C:\\Users\\user\\AppData\\Local\\Programs\\{name.rsplit('.', 1)[0]}\\{name}", "companyname": "Example Inc.", "productname": name.rsplit(".", 1)[0],
            "fileversion": "1.2.3", "user": "user"}


LOCAL_HOSTS = ("127.0.0.1", "localhost")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    # -= Asked for by this PC's own address, not by a web page's name pointed at it =-
    def host_ok(self):
        return (self.headers.get("Host") or "").rsplit(":", 1)[0].lower() in LOCAL_HOSTS

    # -= The JSON object a request carries; ValueError for anything else =-
    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(length) or b"{}") if length >= 0 else None
        if not isinstance(data, dict):
            raise ValueError("BAD REQUEST")
        return data

    # -= Serve stats or files =-
    def do_GET(self):
        if not self.host_ok():
            return self.send_error(403)
        if self.path.startswith("/api/stats"):
            now_watching(asked=True)
            with STATE["lock"]:
                body = json.dumps(STATE["stats"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/icon"):
            from urllib.parse import parse_qs, urlparse
            name = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
            icon = STATE.get("icon")
            body = icon(name) if icon else demo_icon(name) if STATE.get("demo") else None
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=600" if body else "no-store")
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            self.wfile.write(body or b"")
            return
        if self.path.startswith("/api/info"):
            from urllib.parse import parse_qs, urlparse
            name = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
            info = STATE.get("info")
            try:
                data = info(name) if info else demo_info(name)
            except Exception as err:
                log(f"INFO FAILED for {name}: {err!r}")
                data = {"name": name, "error": str(err)}
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/live"):
            return self.live()
        if self.path.startswith("/api/versions"):
            want = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("pr", [""])[0]
            body = json.dumps(STATE["versions"].detail(want) if want.isdigit() else STATE["versions"].view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/recorder"):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            key = query.get("id", ["0"])[0]
            body = json.dumps(RECORDER.view(int(key) if re.fullmatch(r"[0-9]{1,10}", key) else 0)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/games"):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try:
                days = max(1, min(400, int((q.get("days") or ["30"])[0])))
            except ValueError:
                days = 30
            body = json.dumps(GAMES.view(days, (q.get("name") or [None])[0]) if CFG.get("game_history", True) else {"off": True, "games": [], "sessions": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/drive?") or self.path == "/api/drive":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            body = json.dumps(drive_view((q.get("d") or ["C:"])[0], (q.get("files") or ["0"])[0] == "1")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith(("/api/ranks", "/api/health", "/api/win11")):
            body = json.dumps(win11.view(demo=bool(STATE.get("demo"))) if self.path.startswith("/api/win11") else health_view() if self.path.startswith("/api/health") else ranks_view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/readings"):
            body = json.dumps(TALLY.view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/frames"):
            body = json.dumps(frames_view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/fps"):
            body = json.dumps(fps_view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/history") or self.path.startswith("/api/alerts"):
            if self.path.startswith("/api/alerts"):
                data = HISTORY.alert_list()
            else:
                data = HISTORY.get(self.path.split("range=", 1)[-1].split("&")[0] if "range=" in self.path else "24h")
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/specs"):
            with STATE["lock"]:
                live = ((STATE["stats"] or {}).get("gpu") or {}).get("name")
            spec = STATE.get("specs")
            body = json.dumps(spec.view(live) if spec else {"ready": False}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/sensors"):
            body = json.dumps(STATE.get("sensors") or {}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/next-monitor"):
            if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                return self.send_error(403)
            where = WINDOW_API["api"].next_monitor() if WINDOW_API.get("api") else None
            body = json.dumps({"display": where}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/settings"):
            body = json.dumps(settings_view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/config"):
            body = json.dumps({**{k: CFG[k] for k in UI_KEYS}, "token": TOKEN}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    # -= Kill a program, token required =-
    def do_POST(self):
        if not self.host_ok():
            return self.send_error(403)
        if self.path.startswith("/api/quit") and self.headers.get("X-Sysmon-Quit") == "1":
            self.send_response(200)
            self.end_headers()
            threading.Thread(target=shutdown, daemon=True).start()
            return
        if not self.path.startswith(("/api/kill", "/api/settings", "/api/restart", "/api/fps-pin", "/api/parsec", "/api/log", "/api/profile", "/api/pawnio", "/api/update", "/api/elevate", "/api/uninstall", "/api/versions", "/api/range", "/api/bloat", "/api/mode", "/api/startup", "/api/export", "/api/import-settings", "/api/readings", "/api/fans", "/api/alert-test", "/api/pick-program", "/api/mini", "/api/sleep", "/api/phone", "/api/what", "/api/ranks", "/api/look", "/api/win11", "/api/drive")):
            self.send_error(404)
            return
        if self.headers.get("X-Sysmon-Token") != TOKEN:
            self.send_error(403)
            return
        if not self.path.startswith("/api/kill"):
            try:
                data = self.read_body()
                if self.path.startswith("/api/log"):
                    result = ui_log(data)
                elif self.path.startswith("/api/pawnio"):
                    if data.get("skip"):
                        save_key("pawnio_skip", True)
                        result = {"ok": True}
                    else:
                        result = STATE["lhm"].install_pawnio() if STATE.get("lhm") else {"ok": False, "error": "DEMO MODE"}
                elif self.path.startswith("/api/uninstall"):
                    result = start_uninstall()
                elif self.path.startswith("/api/range"):
                    pick = str(data.get("range", ""))
                    result = {"ok": pick in CHOICES["detail_range"]}
                    if result["ok"] and pick != CFG.get("detail_range"):
                        save_key("detail_range", pick)
                elif self.path.startswith("/api/bloat"):
                    result = bloat_post(data)
                elif self.path.startswith("/api/what"):
                    result = what_post(data)
                elif self.path.startswith("/api/ranks"):
                    result = ranks_post(data)
                elif self.path.startswith("/api/drive"):
                    result = drive_post(data)
                elif self.path.startswith("/api/win11"):
                    result = win11_post(data)
                elif self.path.startswith("/api/look"):
                    WATCH["look"] = str(data.get("kind") or "")[:20] or None
                    result = {"ok": True}
                elif self.path.startswith("/api/mode"):
                    result = MODES.set(STATE.get("procs"), str(data.get("name", "")), str(data.get("mode", "")))
                elif self.path.startswith("/api/startup"):
                    demo = bool(STATE.get("demo"))
                    if data.get("act") == "toggle":
                        result = startup.toggle(str(data.get("id", "")), bool(data.get("on")), demo=demo)
                    elif data.get("act") == "about":
                        result = startup.about(str(data.get("exe", "")), demo=demo)
                    else:
                        result = {**startup.items(demo=demo), "admin": bool(demo or is_admin())}
                elif self.path.startswith("/api/readings"):
                    result = TALLY.reset()
                elif self.path.startswith("/api/fans"):
                    result = fans_post(data)
                elif self.path == "/api/export-incident":
                    key = int(data.get("id", 0))
                    clip = RECORDER.view(key)
                    if clip["rows"]:
                        folder = downloads_dir()
                        folder.mkdir(parents=True, exist_ok=True)
                        dest = folder / f"Sysmon incident {time.time_ns()}.json"
                        event = next(c for c in clip["clips"] if c["id"] == key)
                        dest.write_text(json.dumps({**event, "rows": clip["rows"]}, indent=2), encoding="utf-8")
                        result = {"ok": True, "path": str(dest)}
                    else:
                        result = {"ok": False, "error": "INCIDENT EXPIRED"}
                elif self.path.startswith("/api/export-settings"):
                    result = export_settings()
                elif self.path.startswith("/api/import-settings"):
                    result = pick_settings()
                elif self.path.startswith("/api/export"):
                    result = export_csv(str(data.get("range", "24h")))
                elif self.path.startswith("/api/alert-test"):
                    url = str(data.get("url") or CFG.get("alert_discord") or "")
                    result = {"ok": True, "demo": True} if STATE.get("demo") else discord_post(url, "TEST // ALERTS WILL LOOK LIKE THIS")
                elif self.path.startswith("/api/pick-program"):
                    result = pick_program()
                elif self.path.startswith("/api/phone"):
                    result = phone_act(str(data.get("act", "view")), str(data.get("id", "")))
                elif self.path.startswith("/api/mini"):
                    result = set_mini(bool(data.get("on")))
                elif self.path.startswith("/api/sleep"):
                    result = sleep_post(bool(data.get("on")))
                elif self.path.startswith("/api/elevate"):
                    log("ADMIN RIGHTS ASKED FOR FROM THE SCREEN")
                    result = {"ok": bool(IS_WIN and not is_admin() and elevate())}
                elif self.path.startswith("/api/versions"):
                    result = STATE["versions"].switch(str(data.get("tag", "")))
                elif self.path.startswith("/api/update"):
                    result = STATE["version"].now(bool(data.get("install")))
                elif self.path.startswith("/api/profile"):
                    result = {"ok": True, "profile": cycle_profile(-1 if data.get("back") else 1)}
                elif self.path.startswith("/api/restart"):
                    restart_app()
                    result = {"ok": True}
                elif self.path.startswith("/api/parsec"):
                    pw = STATE.get("parsec")
                    if not pw:
                        result = {"ok": False, "error": "DEMO MODE"}
                    elif self.path.startswith("/api/parsec-logout"):
                        result = pw.logout()
                    else:
                        result = pw.login(str(data.get("email", "")), str(data.get("password", "")), str(data.get("tfa", "")))
                elif self.path.startswith("/api/fps-pin"):
                    reader = STATE.get("fps")
                    if reader:
                        reader.set_pin(data.get("name"))
                    else:
                        STATE["demo_pin"] = (data.get("name") or "").lower() or None
                    result = {"ok": True}
                else:
                    result = save_settings(data)
            except (ValueError, TypeError, OSError) as err:
                result = {"ok": False, "error": str(err)}
            except Exception:
                log(f"HTTP ERROR: {traceback.format_exc().rstrip()}")
                result = {"ok": False, "error": "SEE SYSMON.LOG"}
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            name = str(self.read_body().get("name") or "")
        except (ValueError, RecursionError):
            name = None
        watch = STATE.get("procs")
        result = watch.kill(name) if watch else {"ok": False, "error": "DEMO MODE"}
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    # -= Push readings over one WebSocket, so the page makes no request per reading =-
    def live(self):
        key, origin = self.headers.get("Sec-WebSocket-Key"), self.headers.get("Origin") or ""
        if not key or not self.live_ok(origin):
            self.send_error(403)
            return
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        self.wfile.flush()
        self.close_connection = True
        self.connection.settimeout(10)
        sent, fps_at, still_at = None, 0, time.time()
        who = "live" if type(self) is Handler else "phone"
        now_watching()
        WATCH[who] += 1
        try:
            while True:
                if time.time() - still_at >= 5:
                    still_at = time.time()
                    if not self.live_still():
                        break
                with STATE["lock"]:
                    snap = STATE["stats"]
                    body = live_body(snap) if snap is not sent else None
                if body:
                    sent = snap
                    self.wfile.write(ws_frame(body))
                now = time.time()
                if now - fps_at >= CFG["fps_ms"] / 1000 and CFG["fps_ms"] < CFG["refresh_ms"]:
                    fps_at = now
                    self.wfile.write(ws_frame(json.dumps({"fps": fps_view()}).encode()))
                self.wfile.flush()
                with WATCH["tick"]:
                    if STATE["stats"] is sent:
                        WATCH["tick"].wait(CFG["fps_ms"] / 1000 if CFG["fps_ms"] < CFG["refresh_ms"] else 1.0)
        except OSError:
            pass
        finally:
            WATCH[who] -= 1

    # -= Only the Sysmon window's own page may open the live feed =-
    def live_ok(self, origin):
        port = CFG["port"]
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    # -= Keep a live feed going =-
    def live_still(self):
        return True

    def log_message(self, *args):
        pass


# --== PHONE VIEW ==--

PHONE = {"server": None, "phones": None, "port": None, "error": None}
PHONE_GET = ("/api/stats", "/api/live", "/api/fps", "/api/icon", "/api/history", "/api/config")


# -= Address on the home network that phones can reach; nothing is sent =-
def lan_address():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# -= The phone list and its code, made once =-
def phone_list():
    if PHONE["phones"] is None:
        PHONE["phones"] = Phones(DATA_DIR / "phones.json", str(CFG.get("phone_code") or ""))
        if CFG.get("phone_code") != PHONE["phones"].code:
            save_key("phone_code", PHONE["phones"].code)
    return PHONE["phones"]


class PhoneHandler(Handler):
    # -= Phones come in by this PC's network address or name; the cookie decides =-
    def host_ok(self):
        return True

    # -= A phone that logged in with the code, from its cookie =-
    def phone_ok(self):
        return phone_list().check(cookie_token(self.headers.get("Cookie")), self.client_address[0])

    def live_ok(self, origin):
        host = self.headers.get("Host") or ""
        return bool(host) and origin == f"http://{host}" and self.phone_ok()

    def live_still(self):
        return PHONE["server"] is self.server and self.phone_ok()

    # -= Look only: the page, its files and the readings =-
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            if path not in PHONE_GET:
                return self.send_error(404)
            if not self.phone_ok():
                return self.send_error(403)
            if path == "/api/config":
                body = json.dumps({**{k: CFG[k] for k in UI_KEYS}, "phone": True}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            return super().do_GET()
        if path in ("/", "/index.html") and not self.phone_ok():
            self.path = "/phone.html"
        return super().do_GET()

    def do_HEAD(self):
        self.send_error(405)

    # -= The code login is the only thing a phone can send =-
    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/phone-login":
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= 512:
            return self.send_error(413)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            data = {}
        ip = self.client_address[0]
        token, error = phone_list().login(ip, data.get("code") if isinstance(data, dict) else None, self.headers.get("User-Agent"))
        log(f"PHONE LOGIN FROM {ip}: {'OK' if token else error}")
        body = json.dumps({"ok": bool(token), "error": error}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if token:
            self.send_header("Set-Cookie", f"{COOKIE}={token}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)


# -= Start or stop the phone server to match the settings =-
def phone_sync():
    want, port = bool(CFG.get("phone_view")), int(CFG.get("phone_port") or 8791)
    srv = PHONE["server"]
    if srv and (not want or PHONE["port"] != port):
        PHONE.update(server=None, port=None)
        srv.shutdown()
        srv.server_close()
        log("PHONE VIEW OFF")
    PHONE["error"] = None
    if want and not PHONE["server"]:
        phone_list()
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", port), PhoneHandler)
        except OSError as err:
            PHONE["error"] = f"PORT {port} IS IN USE // PICK ANOTHER"
            log(f"PHONE VIEW FAILED ON {port}: {err}")
            return
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        PHONE.update(server=srv, port=port)
        log(f"PHONE VIEW ON // {lan_address()}:{port}")


# -= Phone view card for settings: address, code, phones; new code or log one out =-
def phone_act(act="view", short=""):
    phones = phone_list()
    if act == "code":
        save_key("phone_code", phones.renew())
        log("PHONE CODE CHANGED")
    elif act == "drop" and phones.drop(short):
        log("PHONE LOGGED OUT FROM SETTINGS")
    on = bool(PHONE["server"])
    addr = f"{lan_address()}:{PHONE['port'] or CFG.get('phone_port')}"
    return {"ok": True, "on": on, "want": bool(CFG.get("phone_view")), "address": addr, "url": f"http://{addr}/",
            "code": phones.code if on else "", "phones": phones.view() if on else [], "error": PHONE["error"]}


# -= Lines the page sends: errors always, events when debug_log is on =-
UI_LOG = {"t": 0, "n": 0}
def ui_log(data):
    now = time.time()
    if now - UI_LOG["t"] > 60:
        UI_LOG.update(t=now, n=0)
    UI_LOG["n"] += 1
    kind = str(data.get("kind", "event"))[:20].upper()
    if UI_LOG["n"] > 30 or (kind == "EVENT" and not CFG.get("debug_log")):
        return {"ok": True, "dropped": True}
    log(f"UI {kind}: {str(data.get('text', ''))[:600]}")
    return {"ok": True}


# --== MONITORS ==--

class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", ctypes.c_long * 4),
                ("rcWork", ctypes.c_long * 4), ("dwFlags", ctypes.c_ulong),
                ("szDevice", ctypes.c_wchar * 32)]


# -= Make Win32 coordinates physical pixels =-
def dpi_aware():
    if not IS_WIN:
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass


# -= List monitors with Windows display numbers =-
def list_monitors():
    if not IS_WIN:
        return []
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t)

    def cb(hmon, hdc, rect, data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if ctypes.windll.user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(info)):
            l, t, r, b = info.rcMonitor
            m = re.search(r"(\d+)$", info.szDevice)
            found.append({"device": info.szDevice, "num": int(m.group(1)) if m else 0,
                          "x": l, "y": t, "w": r - l, "h": b - t, "primary": bool(info.dwFlags & 1)})
        return 1

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    found.sort(key=lambda m: (m["num"], m["x"]))
    return found


# -= Pick monitor by Windows display number, then by order =-
def pick_monitor(monitors, number):
    for m in monitors:
        if m["num"] == number:
            return m
    if monitors:
        return monitors[min(max(number - 1, 0), len(monitors) - 1)]
    return None


# --== WINDOW ==--

TITLE = "MerrickBro Monitor"
ICON_PATH = RES_DIR / "assets" / "sysmon.ico"


# -= Own taskbar group so the icon is not Python's =-
def app_id():
    if IS_WIN:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MerrickBro.Sysmon")
        except (AttributeError, OSError):
            pass


# -= Window and taskbar icon =-
def set_icon(hwnd):
    if not (IS_WIN and hwnd and ICON_PATH.exists()):
        return
    user32 = ctypes.windll.user32
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    for which, metric in ((1, 11), (0, 49)):
        size = user32.GetSystemMetrics(metric)
        hicon = user32.LoadImageW(None, str(ICON_PATH), 1, size, size, 0x10)
        if hicon:
            user32.SendMessageW(hwnd, 0x80, ctypes.c_void_p(which), hicon)


# -= Drop the taskbar button so only the tray icon shows =-
def hide_taskbar(hwnd):
    if not (IS_WIN and hwnd and CFG.get("tray", True)):
        return
    user32 = ctypes.windll.user32
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    ex = user32.GetWindowLongPtrW(hwnd, -20)
    want = (ex | 0x80) & ~0x40000
    if want != ex:
        user32.ShowWindow(hwnd, 0)
        user32.SetWindowLongPtrW(hwnd, -20, want)
        user32.ShowWindow(hwnd, 8)
        log("TASKBAR BUTTON HIDDEN")


# -= Bring the window to the front =-
def raise_window():
    SLEEP.wake("SHOWN")
    if not IS_WIN:
        return
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    hwnd = user32.FindWindowW(None, TITLE)
    if hwnd:
        user32.ShowWindow(ctypes.c_void_p(hwnd), 5)
        user32.SetForegroundWindow(hwnd)


TRAY = {}


# -= Remove the tray icon =-
def stop_tray():
    icon = TRAY.pop("icon", None)
    if icon:
        try:
            icon.stop()
        except Exception:
            pass


# -= Close cleanly when a new copy starts =-
def shutdown(why="QUIT REQUESTED BY NEW INSTANCE"):
    time.sleep(0.2)
    log(why)
    stop_tray()
    HISTORY.save()
    HEALTH.save()
    if STATE.get("net"):
        STATE["net"].stop()
    kill_helpers()
    threading.Timer(3, lambda: os._exit(0)).start()
    api = WINDOW_API.get("api")
    if api:
        try:
            api.close()
        except Exception:
            os._exit(0)
    else:
        os._exit(0)


# -= Show the window and open its settings screen =-
def open_settings():
    woke = SLEEP.asleep
    raise_window()
    try:
        if woke:
            time.sleep(3)
        import webview
        set_mini(False)
        win = WINDOW_API.get("win")
        if win:
            win.evaluate_js("openSettings()")
    except Exception as err:
        log(f"SETTINGS FROM TRAY FAILED: {err}")


# --== IN-GAME OVERLAY ==--

OVERLAY = {"flip": False, "wake": threading.Event()}
OVERLAY_TITLE = "SYSMON OVERLAY"
OVERLAY_FONT = RES_DIR / "ui" / "fonts" / "3270-Regular.ttf"
OVERLAY_KEYS = {"overlay", "overlay_show", "overlay_corner", "overlay_size", "overlay_items", "theme", "theme_main", "temp_warn", "temp_hot"}


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("style", ctypes.c_uint32), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p), ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p), ("lpszMenuName", ctypes.c_wchar_p), ("lpszClassName", ctypes.c_wchar_p), ("hIconSm", ctypes.c_void_p)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint32), ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint32), ("pt", POINT), ("lPrivate", ctypes.c_uint32)]


class LayeredWindow:
    # -= A clear, click-through, always-on-top window that never takes focus =-
    def __init__(self, title):
        u, g, k = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
        P, I, U = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32
        k.GetModuleHandleW.restype = P
        u.CreateWindowExW.restype = P
        u.CreateWindowExW.argtypes = [U, ctypes.c_wchar_p, ctypes.c_wchar_p, U, I, I, I, I, P, P, P, P]
        u.GetDC.restype, u.GetDC.argtypes = P, [P]
        u.ReleaseDC.argtypes = [P, P]
        u.ShowWindow.argtypes = [P, I]
        u.SetWindowPos.argtypes = [P, P, I, I, I, I, U]
        u.DestroyWindow.argtypes = [P]
        u.UpdateLayeredWindow.argtypes = [P, P, ctypes.POINTER(POINT), ctypes.POINTER(POINT), P, ctypes.POINTER(POINT), U, ctypes.POINTER(U), U]
        u.PeekMessageW.argtypes = [ctypes.POINTER(MSG), P, U, U, U]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        u.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = P, [P]
        g.CreateDIBSection.restype = P
        g.CreateDIBSection.argtypes = [P, ctypes.POINTER(BITMAPINFOHEADER), U, ctypes.POINTER(P), P, U]
        g.SelectObject.restype, g.SelectObject.argtypes = P, [P, P]
        g.DeleteObject.argtypes = [P]
        g.DeleteDC.argtypes = [P]
        self.u, self.g = u, g
        inst = k.GetModuleHandleW(None)
        cls = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=ctypes.cast(u.DefWindowProcW, P).value, hInstance=inst, lpszClassName="SysmonOverlay")
        u.RegisterClassExW(ctypes.byref(cls))
        self.hwnd = u.CreateWindowExW(0x80000 | 0x20 | 0x8 | 0x80 | 0x8000000, "SysmonOverlay", title, 0x80000000, 0, 0, 1, 1, None, None, inst, None)
        if not self.hwnd:
            raise OSError("NO OVERLAY WINDOW")
        self.shown = False

    # -= Hand Windows its messages so it never thinks the window hung =-
    def pump(self):
        msg = MSG()
        while self.u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            self.u.TranslateMessage(ctypes.byref(msg))
            self.u.DispatchMessageW(ctypes.byref(msg))

    # -= Put a picture with its own see-through edges on screen at x, y =-
    def draw(self, img, x, y):
        u, g = self.u, self.g
        w, h = img.size
        data = ov.bgra(img)
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        head = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        bits = ctypes.c_void_p()
        bmp = g.CreateDIBSection(screen, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
        try:
            ctypes.memmove(bits, data, len(data))
            old = g.SelectObject(mem, bmp)
            blend = ctypes.c_uint32(0x01FF0000)
            u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(POINT(x, y)), ctypes.byref(POINT(w, h)), mem, ctypes.byref(POINT(0, 0)), 0, ctypes.byref(blend), 2)
            g.SelectObject(mem, old)
        finally:
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)

    # -= Show without taking focus, back on top of the game =-
    def show(self):
        if not self.shown:
            self.u.ShowWindow(self.hwnd, 4)
            self.shown = True
        self.u.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    # -= Hide =-
    def hide(self):
        if self.shown:
            self.u.ShowWindow(self.hwnd, 0)
            self.shown = False

    # -= Remove the window =-
    def close(self):
        self.u.DestroyWindow(self.hwnd)


# -= Name of the program in front and the monitor it is on =-
def front_window():
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, None
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        name = psutil.Process(pid.value).name()
    except (psutil.Error, ValueError):
        name = None
    info = MONITORINFOEXW()
    info.cbSize = ctypes.sizeof(MONITORINFOEXW)
    hmon = user32.MonitorFromWindow(hwnd, 2)
    if not (hmon and ctypes.windll.user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(info))):
        return name, None
    l, t, r, b = info.rcMonitor
    return name, {"x": l, "y": t, "w": r - l, "h": b - t}


# -= The hotkey shows or hides the overlay =-
def flip_overlay():
    OVERLAY["flip"] = not OVERLAY["flip"]
    OVERLAY["wake"].set()
    log(f"OVERLAY HOTKEY {'ON' if OVERLAY['flip'] else 'OFF'}")


# -= Keep the corner text on the game's monitor, redrawn at the reading rate =-
def overlay_loop():
    win, css = None, None
    while True:
        wait = 5
        try:
            if not CFG.get("overlay"):
                if win:
                    win.close()
                    win = None
                    log("OVERLAY OFF")
            else:
                if not win:
                    win = LayeredWindow(OVERLAY_TITLE)
                    log("OVERLAY READY")
                win.pump()
                s = STATE.get("stats") or {}
                name, mon = front_window()
                game = ov.is_game(name, s.get("kinds"))
                if CFG.get("overlay_show") != "hotkey" and not game:
                    OVERLAY["flip"] = False
                if ov.wanted(CFG, game, OVERLAY["flip"]) and mon:
                    if css is None:
                        try:
                            css = (RES_DIR / "ui" / "style.css").read_text(encoding="utf-8")
                        except OSError:
                            css = ""
                    lines = ov.rows(s, ov.clean_items(CFG.get("overlay_items")), CFG.get("temp_warn"), CFG.get("temp_hot"))
                    img = ov.image(lines, CFG.get("overlay_size", 100), CFG.get("overlay_corner", "tl"), ov.palette(css, CFG.get("theme"), CFG.get("theme_main")), OVERLAY_FONT)
                    win.draw(img, *ov.spot(mon, CFG.get("overlay_corner", "tl"), *img.size))
                    win.show()
                else:
                    win.hide()
                wait = max(0.5, int(CFG.get("refresh_ms") or 1000) / 1000)
        except Exception as err:
            log(f"OVERLAY: {err}")
            wait = 20
        OVERLAY["wake"].wait(wait)
        OVERLAY["wake"].clear()


# --== SLEEP WHILE HIDDEN ==--

# -= True while any part of the Sysmon window can be seen: not minimized, not hidden and not fully under other windows =-
def window_seen():
    if not IS_WIN:
        return True
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.WindowFromPoint.restype = ctypes.c_void_p
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        return True
    hwnd = ctypes.c_void_p(hwnd)
    if user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        return False
    box = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(box)):
        return True
    w, h = box.right - box.left, box.bottom - box.top
    for fx in (0.04, 0.27, 0.5, 0.73, 0.96):
        for fy in (0.04, 0.27, 0.5, 0.73, 0.96):
            top = user32.WindowFromPoint(wintypes.POINT(int(box.left + w * fx), int(box.top + h * fy)))
            if top and user32.GetAncestor(ctypes.c_void_p(top), 2) == hwnd.value:
                return True
    return False


# -= Swap the heavy page for a tiny one while nobody can see the window, and bring it back when someone can =-
class Sleeper:
    def __init__(self, load=None, url=""):
        self.load, self.url = load, url
        self.asleep, self.since, self.forced = False, None, False

    # -= Put the page to sleep or wake it; True when something changed =-
    def set(self, asleep, why=""):
        if asleep == self.asleep or not self.load:
            return False
        try:
            base = self.url.split("?")[0]
            self.load(base + "sleep.html" if asleep else self.url + ("&" if "?" in self.url else "?") + "noboot")
        except Exception as err:
            log(f"SLEEP: {err}")
            return False
        self.asleep = asleep
        log(f"SCREEN {'ASLEEP' if asleep else 'AWAKE'}{f' ({why})' if why else ''}")
        return True

    # -= Wake now, for anything that needs the page: the tray, the mini strip, a hotkey =-
    def wake(self, why="ASKED"):
        self.forced, self.since = False, None
        return self.set(False, why)

    # -= One look: asleep after the window has been out of sight for the set time, awake as soon as it shows =-
    def tick(self, cfg, seen, now):
        if self.forced:
            return self.asleep
        if not cfg.get("sleep_hidden"):
            self.since = None
            self.set(False, "SETTING OFF")
        elif seen:
            self.since = None
            self.set(False, "IN VIEW")
        else:
            self.since = self.since or now
            if now - self.since >= max(5, int(cfg.get("sleep_after_s") or 30)):
                self.set(True, "OUT OF SIGHT")
        return self.asleep

    # -= Look every 2 s =-
    def loop(self):
        while True:
            time.sleep(2)
            try:
                self.tick(CFG, window_seen(), time.time())
            except Exception as err:
                log(f"SLEEP CHECK: {err}")
                time.sleep(30)


SLEEP = Sleeper()


# -= Sleep or wake on request (tests and the tray); a forced sleep holds until something wakes it =-
def sleep_post(on):
    if not SLEEP.load:
        return {"ok": False, "error": "ONLY IN THE SYSMON APP"}
    if on:
        SLEEP.forced = True
        SLEEP.set(True, "ASKED")
    else:
        SLEEP.wake()
    return {"ok": True, "asleep": SLEEP.asleep}


# --== MINI STRIP ==--

MINI = {"win": None}
MINI_TITLE = "SYSMON MINI"
MINI_SIZE = (880, 52)


# -= Where the strip sits: top middle of Sysmon's monitor =-
def mini_spot(mon, size=MINI_SIZE):
    if not mon:
        return None, None
    return mon["x"] + (mon["w"] - size[0]) // 2, mon["y"] + 8


# -= Open the thin always-on-top strip, or close it and bring Sysmon back =-
def set_mini(on):
    main = WINDOW_API.get("win")
    if not main:
        return {"ok": False, "error": "ONLY IN THE SYSMON APP"}
    import webview
    try:
        if on and not MINI["win"]:
            api = WINDOW_API.get("api")
            x, y = mini_spot(api.current if api else None)
            win = webview.create_window(MINI_TITLE, url=f"http://127.0.0.1:{CFG['port']}/mini.html", frameless=True, easy_drag=True,
                                        on_top=True, resizable=False, width=MINI_SIZE[0], height=MINI_SIZE[1], x=x, y=y, background_color="#000000")
            MINI["win"] = win
            win.events.closed += lambda: MINI.update(win=None)
            main.minimize()
            log("MINI WINDOW ON")
        elif not on:
            win, MINI["win"] = MINI["win"], None
            if win:
                win.destroy()
                log("MINI WINDOW OFF")
            main.restore()
            raise_window()
    except Exception as err:
        log(f"MINI WINDOW FAILED: {err}")
        return {"ok": False, "error": "COULD NOT OPEN THE STRIP"}
    return {"ok": True, "on": bool(MINI["win"])}


# -= Notification area icon =-
# -= Ask for a program to run on alerts, through the window's file picker =-
def pick_program():
    win = WINDOW_API.get("win")
    if not win:
        return {"ok": False, "error": "TYPE THE PATH INSTEAD"}
    import webview
    kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
    got = win.create_file_dialog(kind, file_types=("Programs (*.exe;*.bat;*.cmd;*.ps1)", "All files (*.*)"))
    if not got:
        return {"ok": False, "error": "NOTHING PICKED"}
    return {"ok": True, "path": str(got[0] if isinstance(got, (list, tuple)) else got)}


# --== TRAY TEMPS ==--

# -= One tray icon picture: a two-digit number, warmer as it heats =-
def temp_icon(value, warn, hot):
    from PIL import Image, ImageDraw, ImageFont
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = (255, 150, 150) if value is not None and value >= hot else (255, 224, 176) if value is not None and value >= warn else (176, 224, 255)
    text = "--" if value is None else str(min(99, max(0, int(round(value)))))
    font = None
    for name in ("consolab.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(name, 58)
            break
        except OSError:
            continue
    font = font or ImageFont.load_default()
    box = d.textbbox((0, 0), text, font=font)
    d.text(((size - (box[2] - box[0])) / 2 - box[0], (size - (box[3] - box[1])) / 2 - box[1]), text, font=font, fill=col)
    return img


class TrayTemps:
    def __init__(self):
        self.icons = {}
        self.shown = {}

    # -= Start or stop the two icons as the setting changes, and redraw them every 2 s =-
    def loop(self):
        while True:
            try:
                self.tick()
            except Exception as err:
                log(f"TRAY TEMPS: {err}")
                time.sleep(20)
            time.sleep(2)

    # -= One pass =-
    def tick(self):
        if not CFG.get("tray_temps") or not CFG.get("tray"):
            for icon in self.icons.values():
                icon.stop()
            self.icons, self.shown = {}, {}
            return
        import pystray
        s = STATE.get("stats") or {}
        for part in ("cpu", "gpu"):
            value = (s.get(part) or {}).get("temp")
            warn, hot = (CFG.get("temp_warn") or {}).get(part, 75), (CFG.get("temp_hot") or {}).get(part, 85)
            num = None if value is None else int(round(value))
            tip = f"{part.upper()} TEMP // {'--' if num is None else num}°C"
            icon = self.icons.get(part)
            if icon is None:
                icon = pystray.Icon(f"MerrickBroSysmon{part.upper()}", temp_icon(value, warn, hot), tip,
                                    pystray.Menu(pystray.MenuItem("Show", lambda *_: raise_window(), default=True)))
                self.icons[part] = icon
                icon.run_detached()
                self.shown[part] = num
                continue
            if self.shown.get(part) != num:
                icon.icon = temp_icon(value, warn, hot)
                icon.title = tip
                self.shown[part] = num


TRAY_TEMPS = TrayTemps()


def tray_loop(api):
    try:
        import pystray
        from PIL import Image
    except ImportError:
        log("TRAY OFF: pystray or Pillow missing")
        return
    def quit_app(icon, _item):
        icon.stop()
        api.close()
    menu = pystray.Menu(
        pystray.MenuItem("Show", lambda *_: set_mini(False) if MINI["win"] else raise_window(), default=True),
        pystray.MenuItem("Next monitor", lambda *_: api.next_monitor()),
        pystray.MenuItem("Mini window", lambda *_: set_mini(not MINI["win"])),
        pystray.MenuItem("Settings", lambda *_: open_settings()),
        pystray.MenuItem("Quit", quit_app),
    )
    image = Image.open(ICON_PATH)
    image.size = (32, 32)
    icon = pystray.Icon("MerrickBroSysmon", image, TITLE, menu)
    log("TRAY ICON ON")
    TRAY["icon"] = icon
    icon.run()


class Api:
    def __init__(self):
        self.current = None

    # -= Close the window from Esc =-
    def close(self):
        import webview
        for win in list(webview.windows):
            win.destroy()

    # -= Move the window onto a monitor =-
    def place(self, mon):
        if not mon:
            return None
        self.current = mon
        if IS_WIN:
            user32 = ctypes.windll.user32
            user32.FindWindowW.restype = ctypes.c_void_p
            user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
            hwnd = user32.FindWindowW(None, TITLE)
            set_icon(hwnd)
            hide_taskbar(hwnd)
            if hwnd:
                after = ctypes.c_void_p(-1) if CFG["on_top"] else None
                ok = user32.SetWindowPos(hwnd, after, mon["x"], mon["y"], mon["w"], mon["h"], 0x0040)
                log(f"PLACE DISPLAY {mon['num']} {mon['w']}x{mon['h']} AT {mon['x']},{mon['y']} OK={ok}")
            else:
                log("PLACE FAILED: WINDOW NOT FOUND")
        return f"DISPLAY {mon['num']}  {mon['w']}x{mon['h']}"

    # -= Cycle to the next monitor and remember it =-
    def next_monitor(self):
        monitors = list_monitors()
        if not monitors:
            return None
        idx = next((i for i, m in enumerate(monitors) if self.current and m["device"] == self.current["device"]), -1)
        mon = monitors[(idx + 1) % len(monitors)]
        CFG["monitor"] = mon["num"]
        save_monitor(mon["num"])
        return self.place(mon)

    # -= Name of the current monitor =-
    def where(self):
        m = self.current
        return f"DISPLAY {m['num']}  {m['w']}x{m['h']}" if m else None


# -= Parse a combo like ctrl+alt+m into virtual keys =-
def parse_combo(combo):
    names = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B}
    keys = []
    for part in (p.strip().lower() for p in combo.split("+") if p.strip()):
        if part in names:
            keys.append(names[part])
        elif len(part) == 1:
            keys.append(ord(part.upper()))
        elif re.fullmatch(r"f([1-9]|1[0-2])", part):
            keys.append(0x6F + int(part[1:]))
    return keys


# -= Global hotkeys: monitors, profiles and the in-game overlay =-
def hotkey_loop(api, win, move, profile, overlay=None):
    if not IS_WIN:
        return

    def moved():
        where = api.next_monitor()
        log(f"HOTKEY MOVED TO {where}")
        if where:
            win.evaluate_js(f"toast({json.dumps(where)}, {json.dumps(move.upper() + ' AGAIN FOR THE NEXT ONE')})")

    binds = []
    for combo, action in ((move, moved), (profile, cycle_profile), (overlay, flip_overlay)):
        keys = parse_combo(combo) if combo else []
        if keys:
            binds.append([keys, action, False])
            log(f"HOTKEY {combo.upper()} WATCHING")
        elif combo:
            log(f"HOTKEY {combo} NOT UNDERSTOOD")
    state = ctypes.windll.user32.GetAsyncKeyState
    while binds:
        for bind in binds:
            down = all(state(k) & 0x8000 for k in bind[0])
            if down and not bind[2]:
                try:
                    bind[1]()
                except Exception as err:
                    log(f"HOTKEY ERROR: {err}")
            bind[2] = down
        time.sleep(0.04)


# -= Save one key to config =-
def save_key(key, value):
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
        data[key] = value
        CFG[key] = value
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except (OSError, ValueError) as err:
        log(f"COULD NOT SAVE {key.upper()}: {err}")


# -= Save monitor number to config =-
def save_monitor(number):
    save_key("monitor", number)


# -= Open borderless window on chosen monitor =-
def open_window(cfg, url):
    try:
        import webview
    except ImportError:
        print("> pywebview not installed, opening browser instead")
        import webbrowser
        webbrowser.open(url)
        return False
    api = Api()
    WINDOW_API["api"] = api
    monitors = list_monitors()
    mon = pick_monitor(monitors, cfg["monitor"])
    for m in monitors:
        log(f"DISPLAY {m['num']}: {m['w']}x{m['h']} at {m['x']},{m['y']}" + (" (primary)" if m["primary"] else "") + (" <" if m is mon else ""))
    kwargs = dict(title=TITLE, url=url, frameless=True, easy_drag=False, js_api=api,
                  on_top=cfg["on_top"], background_color="#000000",
                  width=cfg["width"], height=cfg["height"])
    if not IS_WIN:
        kwargs["fullscreen"] = cfg["fullscreen"]
    if cfg.get("memory_trace"):
        try:
            webview.settings["REMOTE_DEBUGGING_PORT"] = MemTrace.PORT
        except Exception as err:
            log(f"MEMORY TRACE: pywebview has no debugging port setting ({err})")
        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", f"--remote-debugging-port={MemTrace.PORT}")
        MemTrace().start()
        log(f"MEMORY TRACE ON // port {MemTrace.PORT}, first dump in {MemTrace.FIRST} s")
    win = webview.create_window(**kwargs)
    WINDOW_API["win"] = win
    SLEEP.load, SLEEP.url = win.load_url, url

    def on_shown():
        threading.Thread(target=hotkey_loop, args=(api, win, cfg.get("hotkey"), cfg.get("profile_hotkey"), cfg.get("overlay_hotkey")), daemon=True).start()
        if IS_WIN:
            threading.Thread(target=overlay_loop, daemon=True).start()
            threading.Thread(target=SLEEP.loop, daemon=True).start()
            threading.Thread(target=focus.FocusWatch(log).loop, daemon=True).start()
        if IS_WIN and cfg.get("tray", True):
            threading.Thread(target=tray_loop, args=(api,), daemon=True).start()
            threading.Thread(target=TRAY_TEMPS.loop, daemon=True).start()
        if mon and cfg["fullscreen"]:
            time.sleep(0.3)
            api.place(mon)
        elif mon:
            api.current = mon
            win.move(mon["x"], mon["y"])
            if IS_WIN:
                ctypes.windll.user32.FindWindowW.restype = ctypes.c_void_p
                hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
                set_icon(hwnd)
                hide_taskbar(hwnd)

    webview.start(on_shown)
    stop_tray()
    HISTORY.save()
    HEALTH.save()
    return True


# --== HELPER PROCESSES ==--

HELPERS = ("nvidia-smi.exe", "presentmon")


# -= True for an nvidia-smi or PresentMon that Sysmon started =-
def is_helper(proc):
    try:
        name = proc.name().lower()
        if not name.startswith(HELPERS):
            return False
        args = " ".join(proc.cmdline())
        return ("-lms" in args and "--query-gpu=clocks_" in args) or args.endswith("dmon -s u -d 1") or "MBMonitor" in args
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


# -= The encoder reader's command line is one a person could type, so only a parentless one is swept =-
def is_video_reader(proc):
    try:
        return " ".join(proc.cmdline()).endswith("dmon -s u -d 1")
    except psutil.Error:
        return False


# -= Kill our own nvidia-smi and PresentMon so they never outlive Sysmon =-
def kill_helpers():
    FANS.closed = True
    FANS.release(CFG, "SYSMON IS CLOSING", demo=bool(STATE.get("demo")))
    if FILES.status in ("starting", "on"):
        FILES.stop()
    if STATE.get("lhm"):
        STATE["lhm"].stop()
    try:
        kids = psutil.Process().children(recursive=True)
    except psutil.Error:
        return
    for proc in kids:
        if is_helper(proc):
            try:
                proc.kill()
            except psutil.Error:
                pass


# -= Kill helpers left behind by a Sysmon that crashed or restarted =-
def sweep_orphans():
    killed = []
    for proc in psutil.process_iter(["name"]):
        if not (proc.info.get("name") or "").lower().startswith(HELPERS):
            continue
        try:
            parent = proc.parent()
            gone = parent is None or parent.create_time() > proc.create_time()
            alive = not gone and is_sysmon(parent)
        except psutil.Error:
            gone, alive = True, False
        if not alive and is_helper(proc) and (gone or not is_video_reader(proc)):
            try:
                mb = proc.memory_info().rss / 2**20
                proc.kill()
                killed.append(f"{proc.info['name']} {mb:.0f} MB")
            except psutil.Error:
                pass
    if killed:
        log(f"KILLED {len(killed)} ORPHANED HELPERS: {', '.join(killed)}")


# --== SINGLE INSTANCE ==--

PID_FILE = DATA_DIR / "sysmon.pid"


# -= True when this process is a Sysmon =-
def is_sysmon(proc):
    try:
        if proc.name().lower() == "sysmon.exe":
            return True
        return any(a.lower().endswith("monitor.py") for a in proc.cmdline())
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


# -= Wait until nothing listens on our port =-
def wait_port_free(tries):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", CFG["port"]), timeout=0.2):
                time.sleep(0.1)
        except OSError:
            return True
    return False


# -= Process listening on a port =-
def port_owner(port):
    try:
        for c in psutil.net_connections("tcp"):
            if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
                return psutil.Process(c.pid)
    except psutil.Error:
        pass
    return None


# -= Wait for a process to end without needing rights over it =-
def wait_gone(proc, secs):
    end = time.time() + secs
    while time.time() < end:
        try:
            if not proc.is_running():
                return True
        except psutil.Error:
            return True
        time.sleep(0.1)
    return False


# -= Close the copy that is already running, then claim the pid file =-
def replace_running():
    try:
        old = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        old = None
    if old and old != os.getpid() and psutil.pid_exists(old):
        proc = psutil.Process(old)
        if is_sysmon(proc):
            log(f"CLOSING OLD INSTANCE {old}")
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{CFG['port']}/api/quit", data=b"", method="POST",
                                             headers={"X-Sysmon-Quit": "1"})
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=1).close()
            except Exception:
                pass
            if not wait_gone(proc, 5):
                try:
                    proc.terminate()
                    if not wait_gone(proc, 3):
                        proc.kill()
                except psutil.NoSuchProcess:
                    pass
                except psutil.Error as err:
                    log(f"COULD NOT CLOSE OLD INSTANCE {old}: {type(err).__name__} (it may be running as admin)")
    for _ in range(2):
        if wait_port_free(30):
            break
        holder = port_owner(CFG["port"])
        if holder and holder.pid != os.getpid() and is_sysmon(holder):
            log(f"PORT {CFG['port']} HELD BY STUCK SYSMON {holder.pid}, KILLING IT")
            try:
                holder.kill()
                holder.wait(3)
            except psutil.Error:
                pass
        else:
            log(f"PORT {CFG['port']} BUSY ({holder.name() if holder else 'unknown'})")
            break
    try:
        PID_FILE.write_text(str(os.getpid()))
    except OSError:
        pass
    sweep_orphans()
    atexit.register(kill_helpers)


# --== UNINSTALL ==--

# -= Takes Sysmon off the PC: logon task, shortcut, network trace, files, and on request settings and PawnIO =-
class Uninstaller:
    TASK, SHORTCUT, TITLE = "MerrickBro Monitor", "Sysmon.lnk", "MerrickBro Sysmon"
    FILES = ("Sysmon.exe", "Sysmon.old.exe", "Sysmon.new.exe", "update.zip", "config.example.json", "README.md", "start.bat",
             "autostart.bat", "shortcut.bat", "move.bat", "Uninstall.bat", "sysmon.log", "sysmon.old.log", "sysmon.pid")
    FOLDERS = ("assets", "tools")

    def __init__(self, app_dir=APP_DIR, data=DATA_DIR, frozen=FROZEN):
        self.app, self.data, self.frozen, self.done = Path(app_dir), Path(data), frozen, []

    # -= A yes or no question in a Windows box =-
    def ask(self, text, default_no=False):
        return ctypes.windll.user32.MessageBoxW(None, text, self.TITLE, 0x4 | 0x20 | 0x40000 | (0x100 if default_no else 0)) == 6

    def tell(self, text):
        ctypes.windll.user32.MessageBoxW(None, text, self.TITLE, 0x40 | 0x40000)

    # -= Run a command quietly; True when it ended with code 0 =-
    @staticmethod
    def quiet(args, secs=30):
        try:
            off = subprocess.DEVNULL
            return subprocess.run(args, stdin=off, stdout=off, stderr=off, timeout=secs, creationflags=0x08000000 if IS_WIN else 0).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def note(self, text):
        self.done.append(text)
        log(f"UNINSTALL: {text}")

    # -= What starts Sysmon by itself or points at it =-
    def unhook(self):
        if self.quiet(["schtasks", "/Delete", "/TN", self.TASK, "/F"]):
            self.note("start-at-logon task removed")
        self.quiet(["logman", "stop", NetWatch.SESSION, "-ets"])
        try:
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
            link = Path(buf.value) / self.SHORTCUT
            if buf.value and link.exists():
                link.unlink()
                self.note("desktop shortcut removed")
        except (AttributeError, OSError):
            pass

    # -= Programs still running out of our folder =-
    def stop_tools(self):
        for proc in psutil.process_iter(["exe"]):
            try:
                exe = Path(proc.info.get("exe") or "")
                if proc.pid != os.getpid() and self.app / "tools" in exe.parents:
                    proc.kill()
                    proc.wait(5)
            except (psutil.Error, OSError):
                pass

    # -= Settings, history and the Parsec session =-
    def purge(self):
        shutil.rmtree(self.data, ignore_errors=True)
        try:
            self.data.parent.rmdir()
        except OSError:
            pass
        for name in DATA_FILES:
            try:
                (self.app / name).unlink()
            except OSError:
                pass
        self.note(f"settings and history deleted ({self.data})")

    # -= The uninstall command PawnIO registered with Windows =-
    @staticmethod
    def pawnio_command():
        import winreg
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO", 0, winreg.KEY_READ | view) as key:
                    for name, extra in (("QuietUninstallString", ""), ("UninstallString", " /S")):
                        try:
                            return winreg.QueryValueEx(key, name)[0] + extra
                        except OSError:
                            pass
            except OSError:
                pass
        return None

    def remove_pawnio(self):
        cmd = self.pawnio_command()
        log(f"UNINSTALL: PawnIO command {cmd}")
        if cmd:
            self.quiet(cmd, 120)
            for _ in range(20):
                if not pawnio_installed():
                    break
                time.sleep(0.5)
        self.note("PawnIO driver removed" if not pawnio_installed() else "PawnIO could not be removed, use Windows Settings > Apps")

    # -= The script that deletes the program files once this exe has ended =-
    def script(self):
        exe = self.app / self.FILES[0]
        lines = ["@echo off", "set n=0", ":wait", "ping -n 2 127.0.0.1 >nul", f'del /f /q "{exe}" 2>nul', "set /a n+=1",
                 f'if exist "{exe}" if %n% lss 30 goto wait']
        lines += [f'del /f /q "{self.app / name}" 2>nul' for name in self.FILES[1:]]
        lines += [f'rmdir /s /q "{self.app / name}" 2>nul' for name in self.FOLDERS]
        lines += [f'rmdir "{self.app}" 2>nul', '(goto) 2>nul & del "%~f0"']
        return "\r\n".join(lines) + "\r\n"

    # -= Start that script detached, from the temp folder =-
    def sweep_files(self):
        import tempfile
        path = Path(tempfile.gettempdir()) / f"sysmon-uninstall-{os.getpid()}.bat"
        path.write_text(self.script(), encoding="ascii", errors="replace")
        subprocess.Popen(["cmd", "/c", str(path)], cwd=tempfile.gettempdir(), creationflags=0x00000008 | 0x00000200 | 0x08000000, close_fds=True)

    # -= The whole thing; answers come from boxes unless yes is set =-
    def run(self, yes=False, purge=False, pawnio=False, keep_files=False):
        if not yes:
            where = f"its program files in\n{self.app}" if self.frozen else "nothing in the source folder"
            if not self.ask(f"Remove Sysmon from this PC?\n\nThis closes Sysmon and removes its start-at-logon task, desktop shortcut and {where}."):
                return False
            purge = self.ask(f"Also delete your settings and history?\n\n{self.data}\n\nNo keeps them for a later install.", True)
            pawnio = pawnio_installed() and self.ask("Also remove the PawnIO sensor driver?\n\nOther hardware tools (LibreHardwareMonitor, FanControl and others) use it too. If unsure, answer No.", True)
        log(f"UNINSTALL: started (settings {'deleted' if purge else 'kept'}, PawnIO {'removed' if pawnio else 'kept'})")
        replace_running()
        log("UNINSTALL: old copy closed")
        self.stop_tools()
        log("UNINSTALL: tools stopped")
        self.unhook()
        log("UNINSTALL: hooks removed")
        if pawnio and pawnio_installed():
            self.remove_pawnio()
        if purge:
            self.purge()
        else:
            try:
                PID_FILE.unlink()
            except OSError:
                pass
        if not yes:
            tail = "" if self.frozen else f"\n\nThe source folder stays: {self.app}"
            self.tell("Sysmon was removed." + "".join(f"\n- {line}" for line in self.done) + ("\n- program files removed" if self.frozen else "") + tail)
        if self.frozen and not keep_files:
            self.sweep_files()
        return True


# -= The uninstaller that Sysmon Installer.exe leaves in the folder; it also clears the Windows Apps entry =-
SETUP_UNINSTALL = APP_DIR / "unins000.exe"


# -= Open the uninstaller as its own program, so its questions outlive this window =-
def start_uninstall(popen=subprocess.Popen, win=IS_WIN, setup=None):
    if not win:
        return {"ok": False, "error": "WINDOWS ONLY"}
    exe, argv = launch_line(argv=[])
    setup = SETUP_UNINSTALL if setup is None else setup
    line = [str(setup)] if setup.exists() else [exe] + argv + ["--uninstall"]
    log(f"UNINSTALL ASKED FOR FROM THE SCREEN ({Path(line[0]).name})")
    try:
        popen(line, cwd=AWAY, creationflags=0x00000008 | 0x00000200, close_fds=True, env=fresh_env() if FROZEN else None)
    except OSError as err:
        return {"ok": False, "error": str(err).upper()[:100]}
    return {"ok": True}


# --== MAIN ==--

def main():
    parser = argparse.ArgumentParser(description="MerrickBro Terminal system monitor")
    parser.add_argument("--demo", action="store_true", help="fake data, for testing the look")
    parser.add_argument("--browser", action="store_true", help="open in the browser instead of a window")
    parser.add_argument("--server", action="store_true", help="only run the server")
    parser.add_argument("--poll", action="store_true", help="page requests every reading instead of using the live socket")
    parser.add_argument("--monitor", type=int, help="monitor number, 1 = primary")
    parser.add_argument("--list-sensors", action="store_true", help="print LHM sensors and exit")
    parser.add_argument("--list-monitors", action="store_true", help="print monitors and exit")
    parser.add_argument("--no-admin", action="store_true", help="do not ask Windows for admin rights")
    parser.add_argument("--uninstall", action="store_true", help="remove Sysmon from this PC")
    parser.add_argument("--yes", action="store_true", help="with --uninstall: no questions")
    parser.add_argument("--purge", action="store_true", help="with --uninstall --yes: also delete settings and history")
    parser.add_argument("--pawnio", action="store_true", help="with --uninstall --yes: also remove the PawnIO driver")
    parser.add_argument("--keep-files", action="store_true", help="with --uninstall --yes: leave the program files (the installer's uninstaller removes them)")
    args = parser.parse_args()
    if args.monitor:
        CFG["monitor"] = args.monitor

    dpi_aware()
    app_id()
    if args.list_monitors:
        for m in list_monitors():
            print(f"> DISPLAY {m['num']}: {m['w']}x{m['h']} at {m['x']},{m['y']}" + (" (primary)" if m["primary"] else ""))
        return

    if args.list_sensors:
        tree = fetch_lhm(CFG["lhm_url"])
        if not tree:
            print(f"> NO RESPONSE FROM {CFG['lhm_url']}")
            return
        for hw in lhm_hardware(tree):
            print(f"\n> [{hw['kind'].upper()}] {hw['name']}")
            for s in hw["sensors"]:
                print(f"    {s['group']:<14} {s['name']:<32} {s['raw']}")
        return

    console = bool(sys.stdout and sys.stdout.isatty())
    if IS_WIN and not args.demo and not args.no_admin and not is_admin() and (FROZEN or not console or args.uninstall):
        if elevate():
            return
        log("ADMIN RIGHTS DECLINED: FPS, per-program network and the bundled LibreHardwareMonitor stay off")
    if args.uninstall:
        if IS_WIN and not args.yes and SETUP_UNINSTALL.exists():
            subprocess.Popen([str(SETUP_UNINSTALL)], cwd=AWAY, creationflags=0x00000008 | 0x00000200, close_fds=True, env=fresh_env())
            return
        if IS_WIN:
            Uninstaller().run(args.yes, args.purge, args.pawnio, args.keep_files)
            os._exit(0)
        print("> UNINSTALL IS FOR WINDOWS")
        return
    replace_running()
    if not args.demo and IS_WIN:
        bloat.refresh_kept()
    if not args.demo and (moved := upgrade_profiles(CFG, CONFIG_PATH)):
        log(f"PROFILE {moved} MOVED TO THE CURRENT PRESET")
    if not args.demo:
        STATE["lhm"] = LhmHost(CFG["lhm_url"])
        STATE["lhm"].start()
    STATE["versions"] = Versions(exe=FROZEN and not args.demo)
    STATE["version"] = VersionWatch()
    if not args.demo:
        STATE["version"].start()
    if FROZEN and not args.demo:
        Updater().start()
        log(f"AUTO UPDATE {'ON' if CFG.get('auto_update') else 'OFF'}")
    collector = DemoCollector(CFG) if args.demo else Collector(CFG)
    STATE["demo"] = args.demo
    STATE["specs"] = Specs(demo=args.demo)
    STATE["specs"].start()
    threading.Thread(target=collector.loop, daemon=True).start()

    ThreadingHTTPServer.request_queue_size = 64
    server = ThreadingHTTPServer(("127.0.0.1", CFG["port"]), Handler)
    server.handle_error = lambda req, addr: None if isinstance(sys.exc_info()[1], ConnectionError) else log(f"HTTP ERROR: {traceback.format_exc().rstrip()}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    phone_sync()
    url = f"http://127.0.0.1:{CFG['port']}/" + ("?nolive" if args.poll else "")
    print(f"> MERRICKBRO MONITOR ONLINE AT {url}")

    if args.server:
        threading.Event().wait()
    elif args.browser:
        import webbrowser
        webbrowser.open(url)
        threading.Event().wait()
    elif not open_window(CFG, url):
        threading.Event().wait()


# -= Let the program list's self-kill reach shutdown, looked up when it runs =-
QUIT[0] = lambda why: shutdown(why)
bloat.SAVE[0] = save_key
services.SAVE[0] = save_key
win11.SAVE[0] = save_key


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        log("CRASH: " + traceback.format_exc().replace("\n", " | "))
        raise
