import base64
import json
import os
import subprocess
import threading
import time

import psutil

from parts.core import IS_WIN, log
from parts.hardware import AWAY

# --== BATTERIES ==--

EVERY, TIMEOUT = 300, 25
SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$key = '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2'
$out = @()
Get-PnpDevice -Class Bluetooth -PresentOnly | ForEach-Object {
  $p = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName $key
  if ($p -and $p.Data -ne $null) { $out += [pscustomobject]@{ name = $_.FriendlyName; pct = [int]$p.Data } }
}
ConvertTo-Json -Compress @($out)
"""


# -= Turn the helper's answer into a clean list: one row per device name, 0 to 100 =-
def parse_devices(text):
    try:
        text = str(text).strip().lstrip("\ufeff")
        data = json.loads(text[text.find("["):]) if "[" in text else []
    except ValueError:
        return []
    out = {}
    for d in data if isinstance(data, list) else []:
        try:
            name, pct = str(d["name"]).strip()[:40], int(d["pct"])
        except (KeyError, TypeError, ValueError):
            continue
        if name and 0 <= pct <= 100:
            out[name] = min(pct, out.get(name, 100))
    return [{"name": n, "pct": p} for n, p in sorted(out.items())]


# -= The laptop battery and any Bluetooth device that reports one; Bluetooth is asked every five minutes =-
class Batteries:
    def __init__(self, ask=None):
        self.ask, self.devices, self.at, self.busy = ask or self.ask_windows, [], 0, False

    def ask_windows(self):
        if not IS_WIN:
            return []
        shell = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        code = base64.b64encode(SCRIPT.encode("utf-16-le")).decode()
        done = subprocess.run([shell if os.path.exists(shell) else "powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
                              capture_output=True, timeout=TIMEOUT, creationflags=0x08000000, cwd=AWAY)
        return parse_devices(done.stdout.decode("utf-8", "replace"))

    def refresh(self):
        try:
            self.devices = self.ask()
        except Exception as err:
            log(f"BATTERY READ FAILED: {err!r}")
        finally:
            self.busy = False

    def laptop(self):
        try:
            b = psutil.sensors_battery()
        except (AttributeError, OSError, NotImplementedError):
            b = None
        return [{"name": "THIS PC", "pct": round(b.percent), "plugged": bool(b.power_plugged)}] if b else []

    # -= Never blocks: starts a background read when the last one is old, hands back what is known =-
    def read(self, now=None, wait=False):
        now = now or time.time()
        if now - self.at >= EVERY and not self.busy:
            self.at, self.busy = now, True
            t = threading.Thread(target=self.refresh, daemon=True)
            t.start()
            if wait:
                t.join()
        return self.laptop() + self.devices
