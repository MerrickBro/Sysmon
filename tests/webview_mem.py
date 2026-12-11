import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

# --== WEBVIEW2 MEMORY REPORT ==--

ROOT = Path(__file__).resolve().parent.parent
VARIANTS = [
    ("NO EXTRA ARGS", ""),
    ("NO SPARE RENDERER + NO BACKGROUND", "--disable-features=SpareRendererForSitePerProcess --renderer-process-limit=1 "
                                          "--disable-background-networking --disable-component-update --disable-sync"),
    ("SAME + GPU IN BROWSER PROCESS", "--disable-features=SpareRendererForSitePerProcess --renderer-process-limit=1 "
                                      "--disable-background-networking --disable-component-update --disable-sync --in-process-gpu"),
]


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


# -= Launch the demo window, wait, and sum the process tree =-
def measure(label, args, wait=40):
    env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=args)
    proc = subprocess.Popen([sys.executable, str(ROOT / "monitor.py"), "--demo"], cwd=ROOT, env=env)
    time.sleep(wait)
    root = psutil.Process(proc.pid)
    tree = [root] + root.children(recursive=True)
    print(f"\n> {label}: {args or '-'}")
    tot = [0, 0, 0]
    for p in tree:
        try:
            m = p.memory_full_info()
            name = p.name()
        except psutil.Error:
            continue
        kind = role(p) if "webview" in name.lower() else ""
        tot = [tot[0] + m.wset, tot[1] + m.uss, tot[2] + m.private]
        print(f"  {name:22s} {kind:28s} ws {m.wset / 2**20:7.1f} MB  private ws {m.uss / 2**20:7.1f} MB  commit {m.private / 2**20:7.1f} MB")
    print(f"  {'TOTAL':51s} ws {tot[0] / 2**20:7.1f} MB  private ws {tot[1] / 2**20:7.1f} MB  commit {tot[2] / 2**20:7.1f} MB  ({len(tree)} processes)")
    for p in reversed(tree):
        try:
            p.kill()
        except psutil.Error:
            pass
    time.sleep(3)


for label, args in VARIANTS:
    measure(label, args)
