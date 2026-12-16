import os
import re
import struct
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from parts.core import IS_WIN, log
from parts.programs import file_description

if IS_WIN:
    import winreg

# --== STARTUP PLACES ==--
# Where Windows starts programs from at sign-in, and the StartupApproved value Task Manager flips for each

APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN32 = r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"
INFO_DIR = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wdi" / "LogFiles" / "StartupInfo"
DEMO_STATE = {}
DEMO = [
    ("run_cu|Discord", "Discord.exe", "DISCORD", True, 2.4, 88),
    ("run_cu|Steam", "steam.exe", "STEAM CLIENT BOOTSTRAPPER", True, 1.9, 41),
    ("run_lm|SecurityHealth", "SecurityHealthSystray.exe", "WINDOWS SECURITY NOTIFICATION ICON", True, 0.1, 0.2),
    ("run_cu|Spotify", "Spotify.exe", "SPOTIFY", True, 0.6, 2.1),
    ("run_lm|RtkAudUService", "RtkAudUService64.exe", "REALTEK HD AUDIO UNIVERSAL SERVICE", True, 0.2, 1.1),
    ("folder_cu|OBS Studio.lnk", "obs64.exe", "OBS STUDIO", False, None, None),
    ("run_cu|OneDrive", "OneDrive.exe", "MICROSOFT ONEDRIVE", True, 0.9, 6.4),
]


# -= Hive, Run key, StartupApproved subkey for each scope =-
def scopes():
    if not IS_WIN:
        return {}
    cu, lm = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
    appdata = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup"
    common = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs\StartUp"
    return {"run_cu": (cu, RUN, "Run"), "run_lm": (lm, RUN, "Run"), "run32_lm": (lm, RUN32, "Run32"),
            "folder_cu": (cu, appdata, "StartupFolder"), "folder_lm": (lm, common, "StartupFolder")}


# --== READING ==--

# -= Every value under one registry key =-
def values(hive, path):
    out = {}
    try:
        with winreg.OpenKey(hive, path) as h:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(h, i)
                except OSError:
                    break
                out[name] = value
                i += 1
    except OSError:
        pass
    return out


# -= Exe path from a Run command line =-
def exe_of(cmd):
    cmd = os.path.expandvars(str(cmd or "")).strip()
    if cmd.startswith('"'):
        return cmd[1:].split('"', 1)[0]
    hit = re.match(r"(.+?\.exe)\b", cmd, re.I)
    return hit.group(1) if hit else cmd.split(" ")[0]


# -= Target path of a .lnk shortcut, from its LinkInfo block =-
def lnk_target(path):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    if len(data) < 0x4C or data[:4] != b"\x4c\x00\x00\x00":
        return None
    flags = struct.unpack_from("<I", data, 0x14)[0]
    pos = 0x4C
    if flags & 0x1:
        pos += 2 + struct.unpack_from("<H", data, pos)[0]
    if not flags & 0x2 or pos + 28 > len(data):
        return None
    info_flags, base = struct.unpack_from("<I", data, pos + 8)[0], struct.unpack_from("<I", data, pos + 16)[0]
    if not info_flags & 0x1:
        return None
    end = data.find(b"\0", pos + base)
    return data[pos + base:end].decode("mbcs" if IS_WIN else "latin-1", "replace") if end > 0 else None


# -= CPU ms and disk bytes per exe from the boot records Task Manager reads =-
def impacts():
    out = {}
    try:
        files = sorted(INFO_DIR.glob("*.xml"), key=lambda f: f.stat().st_mtime)
    except OSError:
        return out
    for f in files:
        try:
            root = ET.parse(f).getroot()
        except (ET.ParseError, OSError):
            continue
        for proc in root.iter():
            if not proc.tag.endswith("Process"):
                continue
            name = os.path.basename(str(proc.get("Name") or "")).lower()
            cpu = disk = 0
            for child in proc:
                tag, text = child.tag.split("}")[-1], (child.text or "0").strip()
                try:
                    num = float(text)
                except ValueError:
                    continue
                if tag == "CpuUsage":
                    cpu = num / (1 if child.get("Unit") == "ms" else 1000)
                elif tag == "DiskUsage":
                    disk = num
            if name:
                out[name] = (cpu, disk)
    return out


# -= HIGH, MEDIUM or LOW, with the cutoffs Task Manager uses =-
def rate(cpu_ms, disk):
    if cpu_ms is None:
        return None
    if cpu_ms > 1000 or disk > 3 * 2**20:
        return "HIGH"
    if cpu_ms > 300 or disk > 300 * 2**10:
        return "MEDIUM"
    return "LOW"


# -= On unless the StartupApproved value's first byte is odd =-
def is_on(approved, name):
    raw = approved.get(name)
    return not (isinstance(raw, bytes) and raw and raw[0] & 1)


# -= Everything that starts with Windows =-
def items(demo=False):
    if demo or not IS_WIN:
        rows = [{"id": i, "exe": e, "what": w, "on": DEMO_STATE.get(i, on), "cpu": c, "disk": None if d is None else d * 2**20, "impact": rate(None if c is None else c * 1000, (d or 0) * 2**20)}
                for i, e, w, on, c, d in DEMO]
        return finish(rows, True)
    rows, cost = [], impacts()
    for scope, (hive, where, sub) in scopes().items():
        approved = values(hive, f"{APPROVED}\\{sub}")
        if scope.startswith("run"):
            found = [(name, exe_of(cmd)) for name, cmd in values(hive, where).items() if name]
        else:
            try:
                found = [(f.name, lnk_target(f) if f.suffix.lower() == ".lnk" else str(f)) for f in where.iterdir() if f.suffix.lower() != ".ini"]
            except OSError:
                found = []
        for name, path in found:
            exe = os.path.basename(path or name)
            cpu, disk = cost.get(exe.lower(), (None, None))
            what = (file_description(path) if path and os.path.isfile(path) else None) or re.sub(r"\.lnk$", "", name, flags=re.I)
            rows.append({"id": f"{scope}|{name}", "exe": exe, "path": path or "", "what": what.upper(), "on": is_on(approved, name),
                         "cpu": None if cpu is None else cpu / 1000, "disk": disk, "impact": rate(cpu, disk or 0)})
    return finish(rows, bool(cost))


# -= Sort and wrap the list =-
def finish(rows, measured):
    rank = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, None: 3}
    rows.sort(key=lambda r: (not r["on"], rank[r["impact"]], -(r["cpu"] or 0), r["exe"].lower()))
    return {"ok": True, "items": rows, "measured": measured}


# --== CHANGING ==--

# -= Turn one item on or off the way Task Manager does =-
def toggle(item_id, on, demo=False):
    scope, _, name = str(item_id).partition("|")
    if demo or not IS_WIN:
        if not any(i == item_id for i, *_ in DEMO):
            return {"ok": False, "error": "NOT ON THE LIST"}
        DEMO_STATE[item_id] = bool(on)
        return {"ok": True, "on": bool(on), "demo": True}
    place = scopes().get(scope)
    if not place or not name:
        return {"ok": False, "error": "NOT ON THE LIST"}
    hive, _, sub = place
    stamp = int((time.time() + 11644473600) * 10**7)
    value = bytes([2, 0, 0, 0]) + bytes(8) if on else bytes([3, 0, 0, 0]) + struct.pack("<Q", stamp)
    try:
        with winreg.CreateKeyEx(hive, f"{APPROVED}\\{sub}", 0, winreg.KEY_SET_VALUE) as h:
            winreg.SetValueEx(h, name, 0, winreg.REG_BINARY, value)
    except PermissionError:
        return {"ok": False, "error": "NEEDS ADMIN"}
    except OSError as err:
        return {"ok": False, "error": str(err).upper()}
    log(f"STARTUP {name} -> {'ON' if on else 'OFF'}")
    return {"ok": True, "on": bool(on)}


# -= Search the web for what an exe is, in the user's own browser =-
def about(exe, demo=False):
    url = "https://duckduckgo.com/?q=" + urllib.parse.quote(f"what is {exe} startup")
    if not demo:
        import webbrowser
        webbrowser.open(url)
    return {"ok": True, "url": url, "demo": demo}
