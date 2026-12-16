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


# -= Private memory of the whole tree, and of its WebView2 processes alone =-
def totals(root):
    tot, web = 0, 0
    for p in [root] + root.children(recursive=True):
        try:
            m = p.memory_full_info()
            tot += m.private
            web += m.private if "webview" in p.name().lower() else 0
        except psutil.Error:
            continue
    return tot / 2**20, web / 2**20


# -= Ask the running demo to sleep or wake its page =-
def ask_sleep(on):
    import json
    import urllib.request
    with urllib.request.urlopen("http://127.0.0.1:8790/api/config", timeout=5) as res:
        token = json.loads(res.read())["token"]
    req = urllib.request.Request("http://127.0.0.1:8790/api/sleep", data=json.dumps({"on": on}).encode(), headers={"Content-Type": "application/json", "X-Sysmon-Token": token})
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read())


# -= What sleeping the page gives back, and that it wakes again =-
def sleep_report(root):
    awake = totals(root)
    got = ask_sleep(True)
    if not got.get("ok") or not got.get("asleep"):
        raise SystemExit(f"> SLEEP REFUSED {got}")
    time.sleep(30)
    asleep = totals(root)
    back = ask_sleep(False)
    if back.get("asleep"):
        raise SystemExit(f"> DID NOT WAKE {back}")
    time.sleep(25)
    again = totals(root)
    print(f"> SLEEP WHILE HIDDEN // commit: awake {awake[0]:.0f} MB (webview {awake[1]:.0f}) -> asleep {asleep[0]:.0f} MB (webview {asleep[1]:.0f}) -> awake again {again[0]:.0f} MB (webview {again[1]:.0f}) // FREED {awake[0] - asleep[0]:.0f} MB", flush=True)
    if asleep[1] >= awake[1]:
        raise SystemExit("> SLEEPING FREED NOTHING")
    if again[1] <= asleep[1]:
        raise SystemExit("> THE PAGE DID NOT COME BACK")


# -= Launch the demo window and print the tree, then the renderer every 30 s =-
def measure(label, extra=(), wait=40, steps=6, nap=False):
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
    if nap:
        sleep_report(root)
    for p in reversed(tree):
        try:
            p.kill()
        except psutil.Error:
            pass
    time.sleep(3)


measure("LIVE SOCKET", steps=2, nap=True)
