import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

# --== PERFORMANCE REPORT ==--
# Starts the real backend of one source folder and measures start time, CPU with nothing watching and with a live page, and memory

PORT = 8790
URL = f"http://127.0.0.1:{PORT}"
PHASE_S = float(os.environ.get("PERF_SECONDS", "30"))


# -= CPU seconds per process and total memory of a process and everything it started =-
def usage(root):
    cpu, mem = {}, 0
    for p in [root] + root.children(recursive=True):
        try:
            t = p.cpu_times()
            cpu[p.pid] = t.user + t.system
            mem += getattr(p.memory_full_info(), "uss", 0) or p.memory_info().rss
        except psutil.Error:
            continue
    return cpu, mem / 2**20


# -= CPU seconds spent between two looks, by the processes alive at both =-
def spent(a, b):
    return sum(b[pid] - a[pid] for pid in a if pid in b)


# -= Milliseconds until the backend answers with a good snapshot =-
def wait_ready(began, limit=90):
    while time.perf_counter() - began < limit:
        try:
            with urllib.request.urlopen(f"{URL}/api/stats", timeout=2) as res:
                if json.loads(res.read()).get("ok"):
                    return (time.perf_counter() - began) * 1000
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    raise SystemExit("> THE BACKEND NEVER ANSWERED")


# -= Watch the live feed like the page does and count the snapshots it pushes =-
def watch(seconds):
    sock = socket.create_connection(("127.0.0.1", PORT), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall(f"GET /api/live HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: {URL}\r\n\r\n".encode())
    buf, frames, stop = b"", 0, time.perf_counter() + seconds
    sock.settimeout(0.5)
    while time.perf_counter() < stop:
        try:
            buf += sock.recv(1 << 20)
        except socket.timeout:
            continue
        if b"\r\n\r\n" in buf and buf.startswith(b"HTTP"):
            buf = buf.split(b"\r\n\r\n", 1)[1]
        while len(buf) >= 2:
            n, head = buf[1] & 127, 2
            if n == 126:
                if len(buf) < 4:
                    break
                n, head = int.from_bytes(buf[2:4], "big"), 4
            elif n == 127:
                if len(buf) < 10:
                    break
                n, head = int.from_bytes(buf[2:10], "big"), 10
            if len(buf) < head + n:
                break
            frames += b'"stats"' in buf[head:head + 12]
            buf = buf[head + n:]
    sock.close()
    return frames


# -= One source folder, measured =-
def measure(src):
    env = {**os.environ, "SYSMON_DATA": tempfile.mkdtemp()}
    began = time.perf_counter()
    quiet = subprocess.DEVNULL
    proc = subprocess.Popen([sys.executable, "monitor.py", "--server", "--no-admin"], cwd=src, env=env, stdout=quiet, stderr=quiet)
    root = psutil.Process(proc.pid)
    try:
        out = {"start_ms": round(wait_ready(began))}
        time.sleep(12)
        c0, _ = usage(root)
        time.sleep(PHASE_S)
        c1, mem = usage(root)
        out["alone_cpu"] = round(spent(c0, c1) / PHASE_S * 100, 2)
        frames = watch(PHASE_S)
        c2, _ = usage(root)
        out.update({"watched_cpu": round(spent(c1, c2) / PHASE_S * 100, 2), "frames": frames, "mem_mb": round(mem, 1)})
        with urllib.request.urlopen(f"{URL}/api/stats", timeout=5) as res:
            out["snap_ms"] = round((json.loads(res.read()).get("self") or {}).get("ms") or 0, 1)
        return out
    finally:
        for p in root.children(recursive=True) + [root]:
            try:
                p.kill()
            except psutil.Error:
                pass
        time.sleep(1.5)


LAPS = """
import json, sys, time
import monitor
monitor.CFG["panels"] = json.loads(sys.argv[1])
c, tot, n = monitor.Collector(monitor.CFG), {}, 24
c.collect()
for _ in range(n):
    time.sleep(0.25)
    t = time.perf_counter()
    c.collect()
    tot["all"] = tot.get("all", 0) + (time.perf_counter() - t) * 1000
    for k, v in c.lap.items():
        tot[k] = tot.get(k, 0) + v
print(json.dumps({k: round(v / n, 2) for k, v in tot.items()}))
"""


# -= Average milliseconds per part of one reading, with a given set of panels on the main screen =-
def laps(src, panels):
    env = {**os.environ, "SYSMON_DATA": tempfile.mkdtemp()}
    got = subprocess.run([sys.executable, "-c", LAPS, json.dumps(panels)], cwd=src, env=env, capture_output=True, text=True, timeout=120)
    try:
        return json.loads(got.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": (got.stderr or got.stdout)[-300:]}


if __name__ == "__main__":
    rows = {}
    for arg in sys.argv[1:]:
        label, _, src = arg.partition("=")
        src = str(Path(src).resolve())
        rows[label] = measure(src)
        print(f"> {label.upper()} {json.dumps(rows[label])}", flush=True)
        print(f"> {label.upper()} PARTS OF ONE READING, ALL PANELS {json.dumps(laps(src, ['clock', 'fps', 'procs', 'cpu', 'gpu', 'ram', 'net', 'storage']))}", flush=True)
        print(f"> {label.upper()} PARTS OF ONE READING, CPU GPU RAM ONLY {json.dumps(laps(src, ['cpu', 'gpu', 'ram']))}", flush=True)
    keys = [("start_ms", "START TO FIRST READING, MS"), ("alone_cpu", "CPU WITH NOTHING WATCHING, % OF ONE CORE"), ("watched_cpu", "CPU WITH A LIVE PAGE, % OF ONE CORE"),
            ("frames", f"READINGS PUSHED IN {PHASE_S:.0f} S"), ("snap_ms", "ONE READING, MS"), ("mem_mb", "BACKEND MEMORY, MB")]
    print("> " + "".ljust(44) + "".join(k.upper().rjust(12) for k in rows))
    for key, text in keys:
        print("> " + text.ljust(44) + "".join(str(r[key]).rjust(12) for r in rows.values()))
