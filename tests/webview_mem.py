import subprocess
import sys
import time
from pathlib import Path

import psutil

# --== WEBVIEW2 MEMORY REPORT ==--

ROOT = Path(__file__).resolve().parent.parent


# -= WebView2 process role from its command line =-
def role(proc):
    try:
        cmd = proc.cmdline()
    except psutil.Error:
        return "?"
    kind = next((a.split("=", 1)[1] for a in cmd if a.startswith("--type=")), None)
    if kind == "utility":
        sub = next((a.split("=", 1)[1] for a in cmd if a.startswith("--utility-sub-type=")), "utility")
        kind = "utility " + sub.split(".")[0]
    return kind or "browser"


# -= Launch the demo window and print the tree, then the renderer every 30 s =-
def measure(label, extra=(), wait=40, steps=6):
    proc = subprocess.Popen([sys.executable, str(ROOT / "monitor.py"), "--demo", *extra], cwd=ROOT)
    time.sleep(wait)
    root = psutil.Process(proc.pid)
    tree = [root] + root.children(recursive=True)
    print(f"> MERSYSMON DEMO WINDOW AFTER {wait} S // {label}")
    tot, page = [0, 0, 0], None
    for p in tree:
        try:
            m = p.memory_full_info()
            name = p.name()
        except psutil.Error:
            continue
        kind = role(p) if "webview" in name.lower() else ""
        if kind == "renderer" and (page is None or m.private > page[1]):
            page = (p, m.private)
        tot = [tot[0] + m.wset, tot[1] + m.uss, tot[2] + m.private]
        print(f"  {name:22s} {kind:28s} ws {m.wset / 2**20:7.1f} MB  private ws {m.uss / 2**20:7.1f} MB  commit {m.private / 2**20:7.1f} MB")
    print(f"  {'TOTAL':51s} ws {tot[0] / 2**20:7.1f} MB  private ws {tot[1] / 2**20:7.1f} MB  commit {tot[2] / 2**20:7.1f} MB  ({len(tree)} processes)")
    for i in range(steps if page else 0):
        time.sleep(30)
        try:
            m = page[0].memory_full_info()
            print(f"  RENDERER +{(i + 1) * 30:3d} S  private ws {m.uss / 2**20:7.1f} MB  commit {m.private / 2**20:7.1f} MB", flush=True)
        except psutil.Error:
            break
    for p in reversed(tree):
        try:
            p.kill()
        except psutil.Error:
            pass
    time.sleep(3)


measure("LIVE SOCKET")
measure("REQUEST PER READING", ["--poll"])
