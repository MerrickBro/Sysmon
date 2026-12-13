import argparse
import atexit
import base64
import csv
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
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree

import psutil

# --== VARIABLES ==--

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
UI_DIR = RES_DIR / "ui"


# -= Build stamp from CI, else the git commit =-
SHIPPED = ("monitor.py", "ui", "assets", "requirements.txt", "*.bat", "config.example.json", ".github/workflows/build.yml")


# -= One git answer from the app folder =-
def git_out(*args):
    out = subprocess.run(["git", *args], cwd=APP_DIR, capture_output=True, text=True, timeout=3,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    if out.returncode or not out.stdout.strip():
        raise ValueError(out.stderr.strip())
    return out.stdout.strip()


# -= "v2.1.3 (abc1234)" from the build stamp, or worked out from git the same way the build does =-
def app_version():
    try:
        return (UI_DIR / "version.txt").read_text().strip()
    except OSError:
        pass
    try:
        head = git_out("rev-parse", "--short", "HEAD")
    except (OSError, subprocess.SubprocessError, ValueError):
        return "dev"
    try:
        base = (APP_DIR / "VERSION").read_text().strip()
        bump = git_out("log", "-1", "--format=%H", "--", "VERSION")
        fixes = git_out("rev-list", "--count", f"{bump}..HEAD", "--", *SHIPPED)
        return f"v{base}.{int(fixes)} (git {head})"
    except (OSError, subprocess.SubprocessError, ValueError):
        return f"git {head}"


APP_VERSION = app_version()
IS_WIN = sys.platform == "win32"
DATA_FILES = ("config.json", "history.json", "parsec_session.json")


# -= One folder for settings and history, shared by Sysmon.exe and the source copy =-
def data_dir(app_dir=APP_DIR, env=os.environ, win=IS_WIN):
    if env.get("SYSMON_DATA"):
        return Path(env["SYSMON_DATA"])
    return Path(env["LOCALAPPDATA"]) / "MerrickBro" / "Sysmon" if win and env.get("LOCALAPPDATA") else Path(app_dir)


# -= First run with the shared folder: bring over the files that sat next to the app =-
def adopt_data(src, dst):
    moved = []
    try:
        Path(dst).mkdir(parents=True, exist_ok=True)
        for name in DATA_FILES:
            if (Path(src) / name).exists() and not (Path(dst) / name).exists():
                shutil.copy2(Path(src) / name, Path(dst) / name)
                moved.append(name)
    except OSError:
        return None
    return moved


# -= The log sits next to the app, or with the settings when that folder cannot be written =-
def log_dir(app_dir=APP_DIR, data=None):
    try:
        probe = Path(app_dir) / ".sysmon-write-test"
        probe.write_text("")
        probe.unlink()
        return Path(app_dir)
    except OSError:
        return Path(DATA_DIR if data is None else data)


DATA_DIR = data_dir()
LOG_DIR = log_dir()
ADOPTED = adopt_data(APP_DIR, DATA_DIR) if DATA_DIR != APP_DIR else []
if ADOPTED is None:
    DATA_DIR, ADOPTED = APP_DIR, []
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULT_CONFIG = {
    "port": 8790,
    "refresh_ms": 500,
    "anim_fps": 25,
    "fps_ms": 125,
    "smoke": True,
    "sparks": True,
    "roll_numbers": False,
    "breathe": True,
    "spring_gauges": True,
    "typewriter": True,
    "haze": True,
    "packet_flow": True,
    "drive_leds": True,
    "fan_spin": True,
    "grid_drift": True,
    "icons": True,
    "kind_symbols": True,
    "group_helpers": True,
    "split_services": True,
    "service_min_mb": 8,
    "hover_card": True,
    "hover_ms": 250,
    "detail_range": "1m",
    "graph_scale": "full",
    "parsec_s": 30,
    "fps_source": "games",
    "fps_switch_s": 2,
    "show_throttle": True,
    "show_frozen": True,
    "debug_log": False,
    "memory_trace": False,
    "auto_update": False,
    "update_check": True,
    "cpu_limit": 0,
    "lhm_url": "http://localhost:8085/data.json",
    "lhm_auto": True,
    "pawnio_skip": False,
    "monitor": 2,
    "fullscreen": True,
    "on_top": False,
    "tray": True,
    "width": 1920,
    "height": 1080,
    "ram_label": "",
    "board_label": "",
    "cpu_fan": "",
    "nic": "",
    "drives": [],
    "presentmon": "PresentMon.exe",
    "obs_url": "ws://127.0.0.1:4455",
    "obs_password": "",
    "parsec_watch": [],
    "hotkey": "ctrl+alt+m",
    "profile_hotkey": "ctrl+alt+p",
    "profile_custom": [],
    "auto_profile": False,
    "auto_profile_to": "low",
    "auto_profile_on": "both",
    "ping_hosts": ["gateway", "1.1.1.1"],
    "alerts": {"cpu_temp": 90, "gpu_temp": 85, "ram": 90, "commit": 90, "disk_full": 97, "ping_loss": 25},
    "temp_warn": {"cpu": 70, "gpu": 75},
    "temp_hot": {"cpu": 85, "gpu": 85},
}

STATE = {"stats": {}, "lock": threading.Lock(), "procs": None}
TOKEN = os.urandom(16).hex()
WINDOW_API = {}
NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


# --== HELPERS ==--

# -= Print and append to sysmon.log =-
def log(text):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} > {text}"
    print(line)
    path = LOG_DIR / "sysmon.log"
    try:
        if path.exists() and path.stat().st_size > 2_000_000:
            path.replace(LOG_DIR / "sysmon.old.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


# -= Load config =-
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            for key, val in json.loads(CONFIG_PATH.read_text(encoding="utf-8")).items():
                if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(val)
                else:
                    cfg[key] = val
        except (OSError, ValueError) as err:
            print(f"> CONFIG ERROR: {err}, using defaults")
    return cfg


# -= Committed bytes and the commit limit (RAM + page files) =-
def commit_charge():
    if not IS_WIN:
        return 0, 0
    class MemStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("phys", "phys_free", "limit", "free", "virt", "virt_free", "ext")]
    st = MemStatus(length=ctypes.sizeof(MemStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return 0, 0
    return st.limit - st.free, st.limit


# -= Parse number from LHM value =-
def num(text):
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = NUM_RE.search(str(text).replace("\u00a0", ""))
    return float(m.group().replace(",", ".")) if m else None


# -= Round or None =-
def rnd(value, digits=0):
    if value is None:
        return None
    return round(value, digits) if digits else int(round(value))


# --== LIBREHARDWAREMONITOR ==--

# -= Fetch LHM tree =-
def fetch_lhm(url):
    try:
        with urllib.request.urlopen(url, timeout=0.8) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None


# -= 0 when Windows trusts the file's signature, else the WinVerifyTrust error code =-
def signature_error(path):
    class Guid(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

    class FileInfo(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("path", ctypes.c_wchar_p), ("handle", ctypes.c_void_p), ("subject", ctypes.c_void_p)]

    class TrustData(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("policy", ctypes.c_void_p), ("sip", ctypes.c_void_p), ("ui", ctypes.c_ulong), ("revocation", ctypes.c_ulong),
                    ("choice", ctypes.c_ulong), ("file", ctypes.POINTER(FileInfo)), ("action", ctypes.c_ulong), ("state", ctypes.c_void_p),
                    ("url", ctypes.c_wchar_p), ("flags", ctypes.c_ulong), ("context", ctypes.c_ulong), ("settings", ctypes.c_void_p)]

    try:
        info = FileInfo(ctypes.sizeof(FileInfo), str(path), None, None)
        data = TrustData(size=ctypes.sizeof(TrustData), ui=2, choice=1, file=ctypes.pointer(info))
        verify = Guid(0x00AAC56B, 0xCD44, 0x11D0, (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
        return ctypes.windll.wintrust.WinVerifyTrust(None, ctypes.byref(verify), ctypes.byref(data)) & 0xFFFFFFFF
    except (AttributeError, OSError):
        return 0xFFFFFFFF


# -= A folder helpers can sit in without locking ours =-
AWAY = os.environ.get("SystemRoot") if IS_WIN else None


# -= Helpers put in this Windows job die with Sysmon, however it ends =-
class KillJob:
    handle = None

    @classmethod
    def add(cls, proc):
        if not IS_WIN:
            return False
        try:
            k = ctypes.windll.kernel32
            if cls.handle is None:
                class Basic(ctypes.Structure):
                    _fields_ = [("a", ctypes.c_longlong), ("b", ctypes.c_longlong), ("flags", ctypes.c_uint32), ("c", ctypes.c_size_t),
                                ("d", ctypes.c_size_t), ("e", ctypes.c_uint32), ("f", ctypes.c_size_t), ("g", ctypes.c_uint32), ("h", ctypes.c_uint32)]

                class Extended(ctypes.Structure):
                    _fields_ = [("basic", Basic), ("io", ctypes.c_ulonglong * 6), ("m", ctypes.c_size_t * 4)]

                k.CreateJobObjectW.restype = ctypes.c_void_p
                job = k.CreateJobObjectW(None, None)
                info = Extended()
                info.basic.flags = 0x2000
                if not job or not k.SetInformationJobObject(ctypes.c_void_p(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
                    return False
                cls.handle = job
            return bool(k.AssignProcessToJobObject(ctypes.c_void_p(cls.handle), ctypes.c_void_p(int(proc._handle))))
        except (AttributeError, OSError, ValueError):
            return False


# -= True when the PawnIO driver, which LibreHardwareMonitor reads sensors through, is installed =-
def pawnio_installed():
    if not IS_WIN:
        return False
    import winreg
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO", 0, winreg.KEY_READ | view))
            return True
        except OSError:
            pass
    return False


# -= Starts the LibreHardwareMonitor that ships in tools/ when nothing answers on the LHM address =-
class LhmHost:
    EXE = "LibreHardwareMonitor.exe"
    PAWNIO = "https://github.com/namazso/PawnIO.Setup/releases/latest/download/PawnIO_setup.exe"
    KEYS = {"runWebServerMenuItem": "true", "startMinMenuItem": "true", "minTrayMenuItem": "true", "minCloseMenuItem": "true"}

    def __init__(self, url, roots=None):
        self.url, self.proc, self.status, self.busy = url, None, "idle", False
        self.roots = roots or (APP_DIR / "tools", DATA_DIR / "tools", DATA_DIR)

    # -= Port of a local LHM address, None for another machine =-
    def port(self):
        parts = urllib.parse.urlsplit(self.url)
        return (parts.port or 80) if parts.hostname in ("localhost", "127.0.0.1") else None

    def find(self):
        return next((r / "LibreHardwareMonitor" / self.EXE for r in self.roots if (r / "LibreHardwareMonitor" / self.EXE).exists()), None)

    @classmethod
    def running(cls):
        return any((p.info.get("name") or "").lower() == cls.EXE.lower() for p in psutil.process_iter(["name"]))

    # -= Web server on, start hidden in the tray; other settings in the file are kept =-
    def configure(self, exe, port):
        path = Path(exe).with_suffix(".config")
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError):
            root = ElementTree.Element("configuration")
        box = root.find("appSettings")
        if box is None:
            box = ElementTree.SubElement(root, "appSettings")
        for key, value in {**self.KEYS, "listenerPort": str(port)}.items():
            node = next((n for n in box.findall("add") if n.get("key") == key), None)
            if node is None:
                node = ElementTree.SubElement(box, "add", {"key": key})
            node.set("value", value)
        path.write_bytes(ElementTree.tostring(root, encoding="utf-8", xml_declaration=True))
        return path

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        port, exe = self.port(), self.find()
        if not IS_WIN or not CFG.get("lhm_auto") or port is None or fetch_lhm(self.url):
            self.status = "not needed"
        elif not exe:
            self.status = "missing"
            log("LHM: nothing answers and no LibreHardwareMonitor in tools/, temperatures will be empty")
        elif self.running():
            self.status = "server off"
            log("LHM: LibreHardwareMonitor is running but its web server does not answer; turn on Options > Remote Web Server > Run")
        elif not is_admin():
            self.status = "admin"
            log("LHM: Sysmon needs to run as admin to start LibreHardwareMonitor")
        elif not pawnio_installed():
            self.status = "pawnio"
            log("LHM: waiting for the PawnIO driver, which LibreHardwareMonitor needs; the screen asks to install it")
        else:
            try:
                self.configure(exe, port)
                self.proc = subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=0x08000000)
                KillJob.add(self.proc)
                self.status = "started"
                log(f"LHM: started {exe} on port {port}")
            except OSError as err:
                self.status = "error"
                log(f"LHM: could not start {exe}: {err}")
        return self.status

    # -= Download the official PawnIO installer, check its signature, run it, then start LHM =-
    def install_pawnio(self):
        if self.status != "pawnio" or self.busy:
            return {"ok": False, "error": "NOT WAITING FOR PAWNIO"}
        self.busy = True
        path = DATA_DIR / "PawnIO_setup.exe"
        try:
            req = urllib.request.Request(self.PAWNIO, headers={"User-Agent": "Sysmon"})
            with urllib.request.urlopen(req, timeout=30) as res, open(path, "wb") as out:
                shutil.copyfileobj(res, out)
            code = signature_error(path)
            log(f"PAWNIO: downloaded {path.stat().st_size} bytes, signature {'valid' if code == 0 else f'error 0x{code:08X}'}")
            if code:
                return {"ok": False, "error": "THE INSTALLER'S SIGNATURE IS NOT VALID"}
            done = subprocess.run([str(path), "-install", "-silent"], timeout=180, creationflags=0x08000000)
            log(f"PAWNIO: installer exit code {done.returncode}, installed {pawnio_installed()}")
            if not pawnio_installed():
                return {"ok": False, "error": f"INSTALLER ENDED WITH CODE {done.returncode}"}
            return {"ok": True, "status": self.run()}
        except (OSError, subprocess.SubprocessError, ValueError) as err:
            log(f"PAWNIO: install failed: {type(err).__name__} {err}")
            return {"ok": False, "error": str(err).upper()[:120]}
        finally:
            self.busy = False
            try:
                path.unlink()
            except OSError:
                pass

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.proc = None


# -= Ask Windows to start this exe again as admin; False when the user says no =-
def launch_line(exe=None, argv=None, frozen=FROZEN, script=None):
    exe, argv = Path(exe or sys.executable), [a for a in (sys.argv[1:] if argv is None else argv) if a != "--no-admin"]
    if frozen:
        return str(exe), argv
    windowed = exe.with_name("pythonw.exe")
    return str(windowed if windowed.exists() else exe), [str(script or Path(__file__).resolve())] + argv


def elevate():
    try:
        exe, argv = launch_line()
        os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        return ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, subprocess.list2cmdline(argv), str(APP_DIR), 1) > 32
    except (AttributeError, OSError):
        return False


# -= Flatten LHM tree into hardware list =-
def lhm_hardware(tree):
    found = []

    def kind_of(node):
        img = (node.get("ImageURL") or "").lower()
        for key, kind in (("cpu", "cpu"), ("nvidia", "gpu"), ("ati", "gpu"), ("amd", "gpu"),
                          ("intel", "gpu"), ("mainboard", "board"), ("chip", "chip"),
                          ("ram", "ram"), ("hdd", "disk"), ("nic", "nic")):
            if key in img.rsplit("/", 1)[-1]:
                return kind
        return None

    def sensors_of(node, group=None, out=None):
        out = [] if out is None else out
        for child in node.get("Children") or []:
            kids = child.get("Children") or []
            if kids:
                if kind_of(child) in ("chip",):
                    sensors_of(child, None, out)
                elif kind_of(child) is None:
                    sensors_of(child, child.get("Text"), out)
            elif group:
                out.append({
                    "group": group,
                    "id": child.get("SensorId") or "",
                    "name": child.get("Text", ""),
                    "type": child.get("Type") or group,
                    "value": num(child.get("Value")),
                    "raw": child.get("Value"),
                })
        return out

    def walk(node):
        kind = kind_of(node)
        if kind and kind != "chip":
            found.append({"kind": kind, "name": node.get("Text", ""),
                          "img": node.get("ImageURL", ""), "sensors": sensors_of(node),
                          "node": node})
        for child in node.get("Children") or []:
            walk(child)

    walk(tree)
    for hw in found:
        del hw["node"]
        sid = next((x["id"] for x in hw["sensors"] if x["id"]), "")
        hw["id"] = "/".join(sid.split("/")[:3])
    return found


# -= Find a sensor by group and name patterns =-
def pick(sensors, group, *names, agg=None):
    pool = [s for s in sensors if s["group"].lower().startswith(group.lower()) and s["value"] is not None]
    if agg:
        hits = [s["value"] for s in pool if re.search(agg, s["name"], re.I)]
        if hits:
            return max(hits)
        return None
    for pattern in names:
        for s in pool:
            if re.search(pattern, s["name"], re.I):
                return s["value"]
    return None


# -= Find a data sensor in MB =-
def pick_mb(sensors, *names):
    for pattern in names:
        for s in sensors:
            if s["group"].lower().startswith("data") and s["value"] is not None and re.search(pattern, s["name"], re.I):
                unit = str(s["raw"]).upper()
                return s["value"] * (1024 if "GB" in unit else 1 / 1024 if "KB" in unit else 1)
    return None


# -= LHM value string to bytes =-
def to_bytes(value, raw):
    if value is None:
        return None
    unit = str(raw).upper()
    for tag, mult in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if tag in unit:
            return value * mult
    return value * 1e9


# -= SMART summary from an LHM storage device =-
def drive_health(hw):
    s = hw["sensors"]
    life = pick(s, "level", r"life", r"remaining")
    used_pct = pick(s, "level", r"percentage used")
    if life is None and used_pct is not None:
        life = max(0, 100 - used_pct)
    data = {x["name"].lower(): x for x in s if x["group"].lower().startswith("data")}
    grab = lambda key: to_bytes(data[key]["value"], data[key]["raw"]) if key in data else None
    return {"model": hw["name"].strip(), "temp": pick(s, "temp", r"."), "life": life,
            "hours": pick(s, "factor", r"power on hours"), "starts": pick(s, "factor", r"power on count"),
            "written": grab("data written"), "read": grab("data read"),
            "used_pct": pick(s, "load", r"used space"), "num": int(hw["id"].rsplit("/", 1)[-1]) if hw["id"][-1:].isdigit() else None}


# --== WINDOWS INFO ==--

# -= Physical drive number behind a drive letter =-
DRIVE_NUM = {}
def drive_number(letter):
    if not IS_WIN:
        return None
    if letter in DRIVE_NUM:
        return DRIVE_NUM[letter]
    num = None
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    k32.DeviceIoControl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                                    ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.CreateFileW(f"\\\\.\\{letter}", 0, 3, None, 3, 0, None)
    if h and h != ctypes.c_void_p(-1).value:
        buf, ret = (ctypes.c_uint32 * 3)(), ctypes.c_uint32(0)
        if k32.DeviceIoControl(h, 0x2D1080, None, 0, buf, 12, ctypes.byref(ret), None):
            num = buf[1]
        k32.CloseHandle(h)
    DRIVE_NUM[letter] = num
    return num


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", ctypes.c_ushort),
        ("dmDriverVersion", ctypes.c_ushort), ("dmSize", ctypes.c_ushort),
        ("dmDriverExtra", ctypes.c_ushort), ("dmFields", ctypes.c_ulong),
        ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long),
        ("dmDisplayOrientation", ctypes.c_ulong), ("dmDisplayFixedOutput", ctypes.c_ulong),
        ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short), ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", ctypes.c_ushort), ("dmBitsPerPel", ctypes.c_ulong),
        ("dmPelsWidth", ctypes.c_ulong), ("dmPelsHeight", ctypes.c_ulong),
        ("dmDisplayFlags", ctypes.c_ulong), ("dmDisplayFrequency", ctypes.c_ulong),
        ("dmICMMethod", ctypes.c_ulong), ("dmICMIntent", ctypes.c_ulong),
        ("dmMediaType", ctypes.c_ulong), ("dmDitherType", ctypes.c_ulong),
        ("dmReserved1", ctypes.c_ulong), ("dmReserved2", ctypes.c_ulong),
        ("dmPanningWidth", ctypes.c_ulong), ("dmPanningHeight", ctypes.c_ulong),
    ]


# -= Running elevated =-
def is_admin():
    if not IS_WIN:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


# -= Primary display refresh rate =-
HZ_CACHE = [0, None]


def refresh_rate():
    if not IS_WIN:
        return None
    if time.time() - HZ_CACHE[0] < 5:
        return HZ_CACHE[1]
    HZ_CACHE[0] = time.time()
    mode = DEVMODEW()
    mode.dmSize = ctypes.sizeof(DEVMODEW)
    if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):
        HZ_CACHE[1] = int(mode.dmDisplayFrequency)
    return HZ_CACHE[1]


# -= Registry string =-
def reg_value(path, name):
    if not IS_WIN:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, name)[0]).strip()
    except OSError:
        return None


# -= Static machine names =-
def machine_names():
    cpu = reg_value(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    maker = reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardManufacturer") or ""
    board = reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardProduct") or ""
    return {
        "cpu": cpu or platform.processor() or "CPU",
        "board": f"{maker} {board}".strip() or socket.gethostname(),
    }


# --== PRETTY NAMES ==--

# -= Shorten CPU name =-
def short_cpu(name):
    name = re.sub(r"\((R|TM)\)|CPU|Processor|\w+-Core|with Radeon.*|@.*", "", name, flags=re.I)
    name = name.replace("AMD ", "").replace("Intel ", "").replace("Core ", "")
    return re.sub(r"\s+", " ", name).strip()


# -= Shorten GPU name =-
def short_gpu(name):
    name = re.sub(r"NVIDIA|GeForce|AMD|Radeon|\(TM\)|Graphics", "", name, flags=re.I)
    return re.sub(r"\s+", " ", name).strip()


# --== DISK ACTIVITY (PDH) ==--

class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("pad", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]


class DiskActivity:
    FMT = 0x00000200 | 0x00008000

    def __init__(self):
        self.query = None
        self.drives = {}
        if IS_WIN:
            self.pdh = ctypes.windll.pdh
            self.pdh.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            self.pdh.PdhGetFormattedCounterValue.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(PDH_FMT_COUNTERVALUE)]
            handle = ctypes.c_void_p()
            if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(handle)) == 0:
                self.query = handle

    # -= Add counters for one drive letter =-
    def add(self, letter):
        counters = {}
        for key, name in (("idle", "% Idle Time"), ("read", "Disk Read Bytes/sec"), ("write", "Disk Write Bytes/sec")):
            handle = ctypes.c_void_p()
            path = f"\\LogicalDisk({letter})\\{name}"
            if self.pdh.PdhAddEnglishCounterW(self.query, path, None, ctypes.byref(handle)) == 0:
                counters[key] = handle
        self.drives[letter] = counters

    # -= Read one counter =-
    def value(self, handle):
        val = PDH_FMT_COUNTERVALUE()
        if self.pdh.PdhGetFormattedCounterValue(handle, self.FMT, None, ctypes.byref(val)) != 0:
            return None
        return val.doubleValue if val.CStatus in (0, 1) else None

    # -= Sample all drives =-
    def sample(self, letters):
        if not self.query:
            return {}
        fresh = [l for l in letters if l not in self.drives]
        for letter in fresh:
            self.add(letter)
        now = time.time()
        if not fresh and now - getattr(self, "at", 0) < 0.97:
            return getattr(self, "cache", {})
        self.at = now
        self.pdh.PdhCollectQueryData(self.query)
        if fresh:
            self.cache = {}
            return {}
        out = {}
        for letter in letters:
            c = self.drives.get(letter, {})
            idle = self.value(c["idle"]) if "idle" in c else None
            out[letter] = {
                "active": None if idle is None else max(0.0, min(100.0, 100.0 - idle)),
                "read": self.value(c["read"]) if "read" in c else None,
                "write": self.value(c["write"]) if "write" in c else None,
            }
        self.cache = out
        return out


# --== PING ==--

class ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [("Address", ctypes.c_ulong), ("Status", ctypes.c_ulong), ("RoundTripTime", ctypes.c_ulong),
                ("DataSize", ctypes.c_ushort), ("Reserved", ctypes.c_ushort), ("Data", ctypes.c_void_p),
                ("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]


class Pinger:
    def __init__(self, hosts):
        self.hosts = hosts
        self.results = {}
        self.seen = {}
        self.handle = None
        if IS_WIN:
            self.icmp = ctypes.windll.iphlpapi
            self.icmp.IcmpCreateFile.restype = ctypes.c_void_p
            self.icmp.IcmpSendEcho.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ushort,
                                               ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
            self.handle = self.icmp.IcmpCreateFile()

    # -= Resolve gateway as the .1 of our subnet =-
    def resolve(self, host, ip):
        if host == "gateway":
            if not ip or ip.count(".") != 3:
                return None
            return ip.rsplit(".", 1)[0] + ".1"
        return host

    # -= One ping in ms =-
    def ping(self, addr):
        if self.handle:
            try:
                dest = int.from_bytes(socket.inet_aton(socket.gethostbyname(addr)), "little")
            except OSError:
                return None
            buf = ctypes.create_string_buffer(ctypes.sizeof(ICMP_ECHO_REPLY) + 64)
            if self.icmp.IcmpSendEcho(self.handle, dest, b"sysmon", 6, None, buf, len(buf), 1000):
                reply = ICMP_ECHO_REPLY.from_buffer(buf)
                return float(reply.RoundTripTime) if reply.Status == 0 else None
            return None
        start = time.perf_counter()
        try:
            with socket.create_connection((addr, 53), timeout=1):
                return (time.perf_counter() - start) * 1000
        except OSError:
            return None

    # -= Ping every host forever, keeping a minute of replies for the loss rate =-
    def loop(self, get_ip):
        while True:
            ip = get_ip()
            for host in self.hosts:
                addr = self.resolve(host, ip)
                if addr:
                    ms, now = self.ping(addr), time.time()
                    seen = self.seen.setdefault(host, deque())
                    seen.append((now, ms is not None))
                    while seen and now - seen[0][0] > 60:
                        seen.popleft()
                    lost = sum(1 for _, ok in seen if not ok)
                    self.results[host] = {"addr": addr, "ms": ms, "loss": lost * 100 / len(seen), "sent": len(seen)}
            time.sleep(1)

    # -= Latest results =-
    def read(self):
        return [{"name": "ROUTER" if h == "gateway" else h, **self.results[h]} for h in self.hosts if h in self.results]


# --== PROCESS TABLE ==--

class ProcTable:
    SKIP = {"system idle process", "idle", ""}
    SELF = "MerSysmon.exe"
    LAUNCHERS = {"pyw.exe", "py.exe", "cmd.exe"}
    APART = {"system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe",
             "explorer.exe", "userinit.exe", "sihost.exe", "runtimebroker.exe", "taskhostw.exe", "dllhost.exe", "wmiprvse.exe",
             "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "openconsole.exe", "windowsterminal.exe", "taskmgr.exe",
             "applicationframehost.exe", "startmenuexperiencehost.exe", "searchhost.exe", "shellexperiencehost.exe"}

    def __init__(self):
        self.rows = {}
        self.parents = {}
        self.created = {}
        self.own = set()
        self.mine = set()
        self.raw = {}
        self.lead = {}
        self.solo = set()
        self.services = None
        self.nt = IS_WIN and ctypes.sizeof(ctypes.c_void_p) == 8
        self.size = 1 << 20
        self.buf = None
        self.mode = None
        self.retry = (0, 0)
        self.nt_ok = False
        self.time = 0

    # -= One NtQuerySystemInformation call for every process, into a buffer kept between scans =-
    def nt_scan(self):
        ntdll = ctypes.windll.ntdll
        need = ctypes.c_ulong(0)
        while True:
            if self.buf is None or len(self.buf) < self.size:
                self.buf = None
                self.buf = ctypes.create_string_buffer(self.size)
            status = ntdll.NtQuerySystemInformation(5, self.buf, self.size, ctypes.byref(need)) & 0xFFFFFFFF
            if status == 0xC0000004:
                self.size = max(self.size * 2, need.value + 65536)
                continue
            if status != 0:
                raise OSError(f"NtQuerySystemInformation {status:#x}")
            break
        return self.parse(self.buf, min(need.value or self.size, self.size))

    # -= Walk SYSTEM_PROCESS_INFORMATION entries (x64 layout) in place; memory is the private working set, as in Task Manager =-
    ENTRY = struct.Struct("<IIQ16xQQQH6xQ8xQQ48xQ80xQQ")
    THREAD = struct.Struct("<II")

    def parse(self, buf, end):
        off, rows, parents, created = 0, {}, {}, {}
        entry, thread = self.ENTRY.unpack_from, self.THREAD.unpack_from
        while off + 248 <= end:
            nxt, nthreads, private, born, user, kernel, nlen, nptr, pid, parent, ws, rd, wr = entry(buf, off)
            name = ctypes.string_at(nptr, nlen).decode("utf-16-le", "replace") if nptr and nlen else ""
            parents[pid] = parent
            created[pid] = born
            susp = nthreads > 0
            for t in range(nthreads):
                to = off + 324 + t * 80
                if to + 8 > end or thread(buf, to) != (5, 5):
                    susp = False
                    break
            rows[pid] = (name, private or ws, (user + kernel) / 1e7, susp, rd, wr)
            if not nxt:
                break
            off += nxt
        self.parents, self.created = parents, created
        return rows

    # -= psutil fallback =-
    def ps_scan(self):
        rows, parents, created = {}, {}, {}
        for proc in psutil.process_iter(["name", "memory_info", "cpu_times", "ppid", "create_time", "io_counters"]):
            info = proc.info
            parents[proc.pid] = info.get("ppid") or 0
            created[proc.pid] = info.get("create_time") or 0
            mem, ct, io = info.get("memory_info"), info.get("cpu_times"), info.get("io_counters")
            rows[proc.pid] = (info.get("name") or "", (getattr(mem, "private", 0) or mem.rss) if mem else 0,
                              (ct.user + ct.system) if ct else 0.0, False, io.read_bytes if io else 0, io.write_bytes if io else 0)
        self.parents, self.created = parents, created
        return rows

    # -= Our own process tree: this process, its launcher, WebView2, nvidia-smi, PresentMon =-
    def own_tree(self, rows):
        me = os.getpid()
        mine = {me}
        born = self.created
        up = self.parents.get(me)
        if up in rows and rows[up][0].lower() in self.LAUNCHERS and born.get(up, 0) <= born.get(me, 0):
            mine.add(up)
        kids = {}
        for pid, parent in self.parents.items():
            if pid != parent and pid in rows and born.get(pid, 0) >= born.get(parent, 0):
                kids.setdefault(parent, []).append(pid)
        todo = [me]
        while todo:
            for kid in kids.get(todo.pop(), []):
                if kid not in mine:
                    mine.add(kid)
                    todo.append(kid)
        return mine

    # -= Name each process after the app that launched it, as Task Manager groups them =-
    def grouped(self, rows, mine):
        parents, born, roots, lead = self.parents, self.created, {}, {}

        def root(pid):
            chain = []
            while pid not in roots:
                chain.append(pid)
                up = parents.get(pid)
                if (rows[pid][0].lower() in self.solo or up is None or up == pid or up not in rows or up in mine or up in chain
                        or born.get(up, 0) > born.get(pid, 0) or rows[up][0].lower() in self.APART):
                    roots[pid] = pid
                    break
                pid = up
            top = roots[pid]
            for p in chain:
                roots[p] = top
            return top

        out = {}
        for pid, row in rows.items():
            if pid in mine:
                out[pid] = row
                continue
            top = root(pid)
            name = rows[top][0]
            out[pid] = row if top == pid else (name,) + row[1:]
            lead.setdefault(name, top)
        self.lead = lead
        return out

    # -= NT scan, checked against our own name until it has worked once =-
    def try_nt(self):
        rows = self.nt_scan()
        if len(rows) < 5:
            raise OSError("too few processes")
        if not self.nt_ok:
            me = rows.get(os.getpid(), ("",))[0].lower()
            if me != psutil.Process().name().lower():
                raise OSError(f"self check failed ({me!r})")
            self.nt_ok = True
        return rows

    # -= Refresh the table: a failed NT scan after it once worked is retried after a backoff =-
    def scan(self):
        rows, mode, now = None, "psutil", time.time()
        if self.nt and now >= self.retry[0]:
            try:
                rows, mode = self.try_nt(), "nt"
                if self.retry[1]:
                    log(f"NT SCAN WORKING AGAIN AFTER {self.retry[1]} FAILURES")
                    self.retry = (0, 0)
            except Exception as err:
                rows = None
                pressure = isinstance(err, MemoryError) or getattr(err, "winerror", None) in (8, 14, 1455)
                if not (self.nt_ok or pressure):
                    log(f"NT SCAN FAILED, USING PSUTIL: {err!r}")
                    self.nt = False
                else:
                    fails = self.retry[1] + 1
                    wait = min(15 * 2 ** (fails - 1), 120)
                    self.retry = (now + wait, fails)
                    log(f"NT SCAN FAILED ({err!r}), PSUTIL FOR {wait} S")
        if rows is None:
            try:
                rows = self.ps_scan()
            except Exception as err:
                if not self.rows:
                    raise
                log(f"PROCESS SCAN FAILED ({err!r}), KEEPING THE LAST LIST")
                return self.rows
        if mode != self.mode:
            self.mode = mode
            log(f"PROCS VIA {mode.upper()} ({len(rows)} processes)")
        rows = {pid: r for pid, r in rows.items() if r[0].strip().lower() not in self.SKIP}
        mine = self.own_tree(rows)
        self.own = mine
        self.raw = {pid: r[0] for pid, r in rows.items()}
        if CFG.get("group_helpers", True):
            rows = self.grouped(rows, mine)
        else:
            self.lead = {}
            for pid, r in rows.items():
                self.lead.setdefault(r[0], pid)
        if self.services and CFG.get("split_services", True):
            for pid, r in rows.items():
                if r[0].lower() == "svchost.exe":
                    rows[pid] = (self.services.row_name(pid, r[1]),) + r[1:]
        names = {rows[p][0] for p in mine if p in rows}
        if names != self.mine:
            log(f"MERSYSMON TREE: {', '.join(sorted(names))}")
            self.mine = names
        for pid in mine:
            if pid in rows:
                rows[pid] = (self.SELF,) + rows[pid][1:]
        self.rows = rows
        self.time = time.time()
        return self.rows


# --== PROGRAM DESCRIPTIONS ==--

# -= FileDescription from an exe's version info, the name Task Manager shows =-
def file_description(path):
    return version_strings(path, ("FileDescription",)).get("FileDescription")


# -= Strings from an exe's version resource, such as FileDescription or CompanyName =-
def version_strings(path, keys):
    if not IS_WIN:
        return {}
    ver = ctypes.windll.version
    ver.GetFileVersionInfoSizeW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p]
    ver.GetFileVersionInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
    ver.VerQueryValueW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)]
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return {}
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return {}
    ptr, n = ctypes.c_void_p(), ctypes.c_uint()
    langs = []
    if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(n)) and n.value >= 4:
        raw = ctypes.string_at(ptr.value, n.value)
        langs = [struct.unpack_from("<HH", raw, i) for i in range(0, len(raw) - 3, 4)]
    out = {}
    for key in keys:
        for lang, page in langs + [(0x409, 1200), (0x409, 1252), (0, 1200)]:
            if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang:04x}{page:04x}\\{key}", ctypes.byref(ptr), ctypes.byref(n)) and n.value:
                text = "".join(ch for ch in ctypes.wstring_at(ptr.value, n.value).split("\0")[0] if ch.isprintable()).strip()
                if text:
                    out[key] = text
                    break
    return out


# -= Minimal PNG writer for 8-bit RGBA pixels =-
def png_bytes(width, height, rgba):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    rows = b"".join(b"\0" + bytes(rgba[y * width * 4:(y + 1) * width * 4]) for y in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")


# -= Sysmon's own icon =-
def own_icon():
    try:
        return (UI_DIR / "favicon.png").read_bytes()
    except OSError:
        return None


# -= An exe's own icon as a PNG, or None when it has none =-
def exe_icon(path, size=64):
    if not IS_WIN:
        return None

    class ICONINFO(ctypes.Structure):
        _fields_ = [("icon", ctypes.c_int), ("x", ctypes.c_ulong), ("y", ctypes.c_ulong), ("mask", ctypes.c_void_p), ("color", ctypes.c_void_p)]

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.PrivateExtractIconsW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
                                            ctypes.POINTER(ctypes.c_uint), ctypes.c_uint, ctypes.c_uint]
    user32.GetIconInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(ICONINFO)]
    user32.DestroyIcon.argtypes = [ctypes.c_void_p]
    user32.GetDC.restype = ctypes.c_void_p
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    hicon, iid = ctypes.c_void_p(), ctypes.c_uint()
    got = user32.PrivateExtractIconsW(path, 0, size, size, ctypes.byref(hicon), ctypes.byref(iid), 1, 0)
    if got in (0, 0xFFFFFFFF) or not hicon.value:
        return None
    info, dc = ICONINFO(), None
    try:
        if not user32.GetIconInfo(hicon, ctypes.byref(info)) or not info.color:
            return None
        dc = user32.GetDC(None)
        header = struct.pack("<IiiHHIIiiII", 40, size, -size, 1, 32, 0, 0, 0, 0, 0, 0)

        def bits(bitmap):
            buf = ctypes.create_string_buffer(size * size * 4)
            bmi = ctypes.create_string_buffer(header, 64)
            return bytearray(buf.raw) if gdi32.GetDIBits(dc, bitmap, 0, size, buf, bmi, 0) else None

        px = bits(info.color)
        if px is None:
            return None
        if not any(px[3::4]):
            mask = bits(info.mask) if info.mask else None
            px[3::4] = bytes(0 if m else 255 for m in mask[0::4]) if mask else b"\xff" * (size * size)
        px[0::4], px[2::4] = px[2::4], px[0::4]
        return png_bytes(size, size, px) if any(px[3::4]) else None
    finally:
        if dc:
            user32.ReleaseDC(None, dc)
        for handle in (info.color, info.mask):
            if handle:
                gdi32.DeleteObject(handle)
        user32.DestroyIcon(hicon)


class ServiceMap:
    big = 0
    CRITICAL = {"rpcss", "rpceptmapper", "dcomlaunch", "plugplay", "power", "lsm", "brokerinfrastructure", "systemeventsbroker", "gpsvc",
                "profsvc", "schedule", "coremessagingregistrar", "usermanager", "samss", "eventlog", "eventsystem", "nsi", "bfe", "mpssvc",
                "dhcp", "dnscache", "nlasvc", "netprofm", "wcmsvc", "staterepository", "timebrokersvc", "keyiso", "vaultsvc", "sens",
                "wudfsvc", "deviceinstall", "winmgmt", "cryptsvc", "lanmanworkstation", "lanmanserver", "appinfo", "wscsvc", "sgrmbroker",
                "textinputmanagementservice", "userdatasvc", "cdpusersvc", "wpnuserservice"}
    USER_TAIL = re.compile(r"_[0-9a-f]{4,8}$", re.I)

    def __init__(self):
        self.by_pid = {}
        self.named = set()
        self.notes = {}
        self.lock = threading.Lock()
        if IS_WIN:
            threading.Thread(target=self.loop, daemon=True).start()

    # -= Every running Win32 service with its pid, via the service manager =-
    def scan(self):
        class SSP(ctypes.Structure):
            _fields_ = [(f, ctypes.c_ulong) for f in ("type", "state", "accept", "exit", "svc_exit", "check", "wait", "pid", "flags")]

        class ESSP(ctypes.Structure):
            _fields_ = [("name", ctypes.c_wchar_p), ("display", ctypes.c_wchar_p), ("status", SSP)]

        adv = ctypes.windll.advapi32
        adv.OpenSCManagerW.restype = ctypes.c_void_p
        adv.EnumServicesStatusExW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                                              ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.c_wchar_p]
        adv.CloseServiceHandle.argtypes = [ctypes.c_void_p]
        scm = adv.OpenSCManagerW(None, None, 0x0004)
        if not scm:
            raise OSError("OpenSCManager failed")
        try:
            size, out, ok = 256 * 1024, {}, False
            for kinds in (0xF0, 0x30):
                while True:
                    buf = ctypes.create_string_buffer(size)
                    need, count, resume = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
                    ok = adv.EnumServicesStatusExW(scm, 0, kinds, 1, buf, size, ctypes.byref(need), ctypes.byref(count), ctypes.byref(resume), None)
                    if ok or ctypes.GetLastError() != 234 or need.value <= size:
                        break
                    size = need.value + 4096
                if ok:
                    break
            if not ok:
                raise OSError("EnumServicesStatusEx failed")
            tail = self.USER_TAIL
            for e in ctypes.cast(buf, ctypes.POINTER(ESSP))[:count.value]:
                if e.status.pid:
                    out.setdefault(e.status.pid, []).append((tail.sub("", e.name or ""), tail.sub("", e.display or e.name or ""), e.name or ""))
            return {pid: sorted(v, key=lambda x: x[0].lower()) for pid, v in out.items()}
        finally:
            adv.CloseServiceHandle(scm)

    # -= Rescan every 15 s =-
    def loop(self):
        while True:
            try:
                found = self.scan()
                with self.lock:
                    self.by_pid = found
            except Exception as err:
                log(f"SERVICE SCAN FAILED: {err!r}")
            time.sleep(15)

    # -= Row name for a service host process; small hosts share one OTHER row =-
    def row_name(self, pid, private):
        svcs = self.by_pid.get(pid)
        if not svcs:
            return "svc:other"
        key = "svc:" + svcs[0][0].lower()
        big = CFG.get("service_min_mb", 8) * 2**20
        if big != self.big:
            self.big = big
            self.named.clear()
        if private >= big:
            self.named.add(key)
        return key if key in self.named else "svc:other"

    # -= True when a service row must not be killed: unknown, shared leftovers, or anything Windows cannot run without =-
    def locked(self, name, pids):
        if name == "svc:other" or not pids:
            return True
        for pid in pids:
            svcs = self.by_pid.get(pid)
            if not svcs or any(sv[0].lower() in self.CRITICAL for sv in svcs):
                return True
        return False

    # -= Display names for service rows =-
    def titles(self, names):
        by_key = {"svc:" + v[0][0].lower(): v for v in self.by_pid.values()}
        out = {}
        for name in names:
            if name == "svc:other":
                out[name] = "Other small services"
            elif name in by_key:
                v = by_key[name]
                out[name] = v[0][1] + (f" +{len(v) - 1}" if len(v) > 1 else "")
        return out

    # -= Service description from the service manager, cached =-
    def note(self, name):
        if name in self.notes or not IS_WIN:
            return self.notes.get(name, "")
        text = ""
        adv = ctypes.windll.advapi32
        adv.OpenSCManagerW.restype = ctypes.c_void_p
        adv.OpenServiceW.restype = ctypes.c_void_p
        adv.OpenServiceW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_ulong]
        adv.QueryServiceConfig2W.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
        adv.CloseServiceHandle.argtypes = [ctypes.c_void_p]
        scm = adv.OpenSCManagerW(None, None, 0x0001)
        if scm:
            svc = adv.OpenServiceW(scm, name, 0x0001)
            if svc:
                buf, need = ctypes.create_string_buffer(8192), ctypes.c_ulong()
                if adv.QueryServiceConfig2W(svc, 1, buf, 8192, ctypes.byref(need)):
                    ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_wchar_p))[0]
                    text = (ptr or "").strip()
                    if text.startswith("@"):
                        text = ""
                adv.CloseServiceHandle(svc)
            adv.CloseServiceHandle(scm)
        self.notes[name] = text
        return text


class NameBook:
    KNOWN = {"system": "Windows kernel", "registry": "Windows registry", "memory compression": "Compressed memory",
             "secure system": "Windows secure kernel", "smss.exe": "Windows Session Manager", "csrss.exe": "Client Server Runtime",
             "wininit.exe": "Windows Start-Up", "services.exe": "Services and Controller", "lsass.exe": "Local Security Authority",
             "vmmem": "Virtual machine memory", "mersysmon.exe": "MerSysmon"}
    GAME_DIRS = ("\\steamapps\\common\\", "\\epic games\\", "\\riot games\\", "\\xboxgames\\", "\\gog galaxy\\games\\",
                 "\\gog games\\", "\\ubisoft game launcher\\games\\", "\\origin games\\", "\\ea games\\")
    NOT_GAME = ("\\launcher\\", "\\riot client\\", "\\steamworks shared\\", "easyanticheat", "crashreport", "crashhandler")

    def __init__(self):
        self.titles = {}
        self.where = {}
        self.windir = os.environ.get("SystemRoot", "C:\\Windows").lower() + "\\"
        self.todo = {}
        self.lock = threading.Lock()
        self.wake = threading.Event()
        if IS_WIN:
            threading.Thread(target=self.loop, daemon=True).start()

    # -= Descriptions for these programs; unknown ones are looked up in the background =-
    def read(self, pids, lead=None):
        out = {}
        for name, plist in pids.items():
            key = name.lower()
            if key in self.KNOWN:
                out[name] = self.KNOWN[key]
            elif key in self.titles:
                if self.titles[key]:
                    out[name] = self.titles[key]
            elif IS_WIN and plist:
                with self.lock:
                    self.todo[key] = (lead or {}).get(name, plist[0])
                self.wake.set()
        return out

    # -= Where an exe lives: the Windows folder, a game library, or elsewhere =-
    def place(self, path):
        low = (path or "").lower()
        if low.startswith(self.windir):
            return "win"
        if any(d in low for d in self.GAME_DIRS) and not any(d in low for d in self.NOT_GAME):
            return "game"
        return ""

    # -= Resolve queued names from the exe path of one of their processes =-
    def loop(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            with self.lock:
                todo, self.todo = self.todo, {}
            for key, pid in todo.items():
                text = None
                try:
                    path = psutil.Process(pid).exe()
                    self.where[key] = self.place(path)
                    text = file_description(path)
                except psutil.AccessDenied:
                    self.where.setdefault(key, "win")
                except (psutil.Error, OSError):
                    pass
                self.titles[key] = text if text and text.lower() not in (key, key.rsplit(".", 1)[0]) else ""
                time.sleep(0.005)


# --== CPU USERS ==--

# -= Top 80 programs, then every service row =-
def top_rows(ranked):
    return [kv for kv in ranked if not kv[0].startswith("svc:")][:80] + [kv for kv in ranked if kv[0].startswith("svc:")][:60]


class CpuWatch:
    def __init__(self):
        self.prev = None
        self.count = psutil.cpu_count() or 1

    # -= Top programs by CPU share =-
    def read(self, table):
        now = (table.time, {pid: r[2] for pid, r in table.rows.items()})
        prev, self.prev = self.prev, now
        if not prev or now[0] <= prev[0]:
            return []
        span = (now[0] - prev[0]) * self.count
        totals = {}
        for pid, cpu in now[1].items():
            old = prev[1].get(pid)
            if old is None or cpu < old:
                continue
            name = table.rows[pid][0]
            totals[name] = totals.get(name, 0) + (cpu - old) / span * 100
        ranked = top_rows(sorted(totals.items(), key=lambda kv: kv[1], reverse=True))
        return [{"name": n, "pct": min(100.0, p)} for n, p in ranked]


# --== READS AND WRITES PER PROGRAM ==--

class IoWatch:
    def __init__(self):
        self.prev = None

    # -= Bytes a second each program read and wrote since the last scan, busiest first =-
    def read(self, table):
        now = (table.time, {pid: (r[4], r[5]) for pid, r in table.rows.items()})
        prev, self.prev = self.prev, now
        if not prev or now[0] <= prev[0]:
            return []
        span, totals = now[0] - prev[0], {}
        for pid, (rd, wr) in now[1].items():
            old = prev[1].get(pid)
            if old is None or rd < old[0] or wr < old[1]:
                continue
            name = table.rows[pid][0]
            if pid in table.own:
                continue
            got = totals.setdefault(name, [0, 0])
            got[0] += (rd - old[0]) / span
            got[1] += (wr - old[1]) / span
        ranked = top_rows(sorted(((n, v[0] + v[1]) for n, v in totals.items() if v[0] + v[1] >= 1024), key=lambda kv: kv[1], reverse=True))
        return [{"name": n, "read": totals[n][0], "write": totals[n][1]} for n, _ in ranked]


# --== GPU THROTTLE REASONS ==--

class GpuLimits:
    REASONS = {0x4: "POWER", 0x8: "HW SLOWDOWN", 0x40: "THERMAL", 0x80: "HW THERMAL", 0x100: "POWER BRAKE"}
    HARD = 0x8 | 0x40 | 0x80 | 0x100

    def __init__(self):
        self.mask = 0
        self.at = 0
        self.video = (None, None, 0)

    # -= Locate nvidia-smi =-
    def find(self):
        for cand in (shutil.which("nvidia-smi"), r"C:\Windows\System32\nvidia-smi.exe",
                     r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
            if cand and Path(cand).exists():
                return cand
        return None

    # -= Start the reader thread =-
    def start(self):
        exe = self.find() if IS_WIN else None
        if exe:
            threading.Thread(target=self.run, args=(exe,), daemon=True).start()
            threading.Thread(target=self.run_video, args=(exe,), daemon=True).start()

    # -= Stream encoder and decoder use once a second from nvidia-smi dmon =-
    def run_video(self, exe):
        try:
            proc = subprocess.Popen([exe, "dmon", "-s", "u", "-d", "1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=0x08000000, cwd=AWAY)
        except OSError:
            return
        KillJob.add(proc)
        cols = None
        for line in proc.stdout:
            cols = self.video_line(line, cols)
        log("NVIDIA-SMI VIDEO READER EXITED")

    # -= One dmon line: a "# gpu sm mem enc dec" header names the columns, data rows fill them =-
    def video_line(self, line, cols):
        parts = line.split()
        if parts[:1] == ["#"]:
            names = [p.lower() for p in parts[1:]]
            return (names.index("enc"), names.index("dec")) if "enc" in names and "dec" in names else cols
        if cols and len(parts) > max(cols) and parts[0] == "0":
            enc, dec = (float(parts[i]) if parts[i].replace(".", "", 1).isdigit() else None for i in cols)
            self.video = (enc, dec, time.time())
        return cols

    # -= Encoder and decoder load in %, or None when nvidia-smi gives none =-
    def read_video(self):
        enc, dec, at = self.video
        return (enc, dec) if time.time() - at <= 5 else (None, None)

    # -= Stream throttle reasons once a second =-
    def run(self, exe):
        for field in ("clocks_event_reasons.active", "clocks_throttle_reasons.active"):
            try:
                proc = subprocess.Popen([exe, f"--query-gpu={field}", "--format=csv,noheader", "-lms", "1000"],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=0x08000000, cwd=AWAY)
            except OSError:
                return
            KillJob.add(proc)
            good = False
            for line in proc.stdout:
                try:
                    self.mask = int(line.strip().split(",")[0], 16)
                    self.at = time.time()
                    good = True
                except ValueError:
                    if not good:
                        break
            proc.kill()
            if good:
                log("NVIDIA-SMI READER EXITED")
                return

    # -= Active limits and whether any is a real throttle =-
    def read(self):
        if time.time() - self.at > 5:
            return [], False
        return [n for bit, n in self.REASONS.items() if self.mask & bit], bool(self.mask & self.HARD)


# --== NETWORK PER PROGRAM ==--

class GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort), ("d4", ctypes.c_ubyte * 8)]


class EVENT_TRACE_PROPERTIES(ctypes.Structure):
    _fields_ = [("BufferSize", ctypes.c_uint32), ("ProviderId", ctypes.c_uint32), ("HistoricalContext", ctypes.c_ulonglong),
                ("TimeStamp", ctypes.c_longlong), ("Guid", GUID), ("ClientContext", ctypes.c_uint32), ("Flags", ctypes.c_uint32),
                ("LogBufferSize", ctypes.c_uint32), ("MinimumBuffers", ctypes.c_uint32), ("MaximumBuffers", ctypes.c_uint32),
                ("MaximumFileSize", ctypes.c_uint32), ("LogFileMode", ctypes.c_uint32), ("FlushTimer", ctypes.c_uint32),
                ("EnableFlags", ctypes.c_uint32), ("AgeLimit", ctypes.c_int32), ("NumberOfBuffers", ctypes.c_uint32),
                ("FreeBuffers", ctypes.c_uint32), ("EventsLost", ctypes.c_uint32), ("BuffersWritten", ctypes.c_uint32),
                ("LogBuffersLost", ctypes.c_uint32), ("RealTimeBuffersLost", ctypes.c_uint32), ("LoggerThreadId", ctypes.c_void_p),
                ("LogFileNameOffset", ctypes.c_uint32), ("LoggerNameOffset", ctypes.c_uint32)]


class EVENT_TRACE_LOGFILEW(ctypes.Structure):
    _fields_ = [("LogFileName", ctypes.c_wchar_p), ("LoggerName", ctypes.c_wchar_p), ("CurrentTime", ctypes.c_longlong),
                ("BuffersRead", ctypes.c_uint32), ("ProcessTraceMode", ctypes.c_uint32), ("CurrentEvent", ctypes.c_ulonglong * 11),
                ("LogfileHeader", ctypes.c_ulonglong * 35), ("BufferCallback", ctypes.c_void_p), ("BufferSize", ctypes.c_uint32),
                ("Filled", ctypes.c_uint32), ("EventsLost", ctypes.c_uint32), ("EventRecordCallback", ctypes.c_void_p),
                ("IsKernelTrace", ctypes.c_uint32), ("Context", ctypes.c_void_p)]


class NetWatch:
    SESSION = "SysmonNet"
    PROVIDER = (0x7DD42A49, 0x5329, 0x4832, (0x8D, 0xFD, 0x43, 0xD9, 0x79, 0x15, 0x3A, 0x88))
    RECV = {11, 27, 43, 59}
    SEND = {10, 26, 42, 58}
    V6 = {26, 27, 58, 59}

    def __init__(self):
        self.status = "off"
        self.lock = threading.Lock()
        self.acc = {}
        self.last = time.time()
        self.rates = {}
        self.cache = []
        self.read_at = 0
        self.handle = None
        self.nic_ips = frozenset()
        self.nic_at = (None, 0)

    # -= Addresses of the adapter shown on screen, as raw bytes =-
    def set_nic(self, nic):
        if not nic or (nic == self.nic_at[0] and time.time() - self.nic_at[1] < 15):
            return
        self.nic_at = (nic, time.time())
        out = set()
        for a in psutil.net_if_addrs().get(nic, []):
            fam = a.family if a.family in (socket.AF_INET, socket.AF_INET6) else None
            if fam:
                try:
                    out.add(socket.inet_pton(fam, a.address.split("%")[0]))
                except (OSError, ValueError):
                    pass
        self.nic_ips = frozenset(out)

    # -= Trace properties with the session name appended =-
    def props(self):
        size = ctypes.sizeof(EVENT_TRACE_PROPERTIES) + 2 * (len(self.SESSION) + 1)
        buf = ctypes.create_string_buffer(size)
        p = ctypes.cast(buf, ctypes.POINTER(EVENT_TRACE_PROPERTIES)).contents
        p.BufferSize = size
        p.Flags = 0x00020000
        p.ClientContext = 1
        p.LogFileMode = 0x00000100
        p.FlushTimer = 1
        p.LoggerNameOffset = ctypes.sizeof(EVENT_TRACE_PROPERTIES)
        return buf

    # -= Start the kernel network ETW session =-
    def start(self):
        if not IS_WIN:
            return
        if not is_admin():
            self.status = "admin"
            return
        threading.Thread(target=self.run, daemon=True).start()

    # -= Session thread: create, enable, consume =-
    def run(self):
        try:
            adv = ctypes.windll.advapi32
            adv.StartTraceW.argtypes = [ctypes.POINTER(ctypes.c_ulonglong), ctypes.c_wchar_p, ctypes.c_void_p]
            adv.ControlTraceW.argtypes = [ctypes.c_ulonglong, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_ulong]
            adv.EnableTraceEx2.argtypes = [ctypes.c_ulonglong, ctypes.POINTER(GUID), ctypes.c_ulong, ctypes.c_ubyte,
                                           ctypes.c_ulonglong, ctypes.c_ulonglong, ctypes.c_ulong, ctypes.c_void_p]
            adv.OpenTraceW.argtypes = [ctypes.POINTER(EVENT_TRACE_LOGFILEW)]
            adv.OpenTraceW.restype = ctypes.c_ulonglong
            adv.ProcessTrace.argtypes = [ctypes.POINTER(ctypes.c_ulonglong), ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
            adv.ControlTraceW(0, self.SESSION, self.props(), 1)
            handle = ctypes.c_ulonglong(0)
            err = adv.StartTraceW(ctypes.byref(handle), self.SESSION, self.props())
            if err:
                self.status = "error"
                log(f"NET TRACE FAILED TO START ({err})")
                return
            self.handle = handle.value
            d1, d2, d3, d4 = self.PROVIDER
            guid = GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))
            err = adv.EnableTraceEx2(handle.value, ctypes.byref(guid), 1, 5, 0x30, 0, 0, None)
            if err:
                self.status = "error"
                log(f"NET TRACE ENABLE FAILED ({err})")
                return
            self.callback = ctypes.WINFUNCTYPE(None, ctypes.c_void_p)(self.on_event)
            lf = EVENT_TRACE_LOGFILEW()
            lf.LoggerName = self.SESSION
            lf.ProcessTraceMode = 0x00000100 | 0x10000000
            lf.EventRecordCallback = ctypes.cast(self.callback, ctypes.c_void_p)
            trace = adv.OpenTraceW(ctypes.byref(lf))
            if trace == 0xFFFFFFFFFFFFFFFF:
                self.status = "error"
                log("NET TRACE OPEN FAILED")
                return
            self.status = "on"
            log("NET TRACE ON")
            adv.ProcessTrace(ctypes.byref(ctypes.c_ulonglong(trace)), 1, None, None)
            self.status = "exited"
        except Exception as err:
            self.status = "error"
            log(f"NET TRACE ERROR: {err}")

    # -= One send or receive event =-
    def on_event(self, rec):
        try:
            eid = ctypes.c_ushort.from_address(rec + 40).value
            if eid not in self.RECV and eid not in self.SEND:
                return
            data = ctypes.c_void_p.from_address(rec + 96).value
            if not data:
                return
            pid, size = ctypes.c_ulong.from_address(data).value, ctypes.c_ulong.from_address(data + 4).value
            n = 16 if eid in self.V6 else 4
            dst, src = ctypes.string_at(data + 8, n), ctypes.string_at(data + 8 + n, n)
            ips = self.nic_ips
            if ips:
                if (dst in ips) == (src in ips):
                    return
            elif dst[:1] == b"\x7f" or dst == b"\0" * 15 + b"\1":
                return
            slot = 0 if eid in self.RECV else 1
            with self.lock:
                acc = self.acc.get(pid)
                if acc is None:
                    acc = self.acc[pid] = [0, 0]
                acc[slot] += size
        except Exception:
            pass

    # -= Stop the session on exit =-
    def stop(self):
        if self.handle and IS_WIN:
            ctypes.windll.advapi32.ControlTraceW(0, self.SESSION, self.props(), 1)

    # -= Down and up rate per program name =-
    def read(self, names, every=1):
        if self.status != "on":
            return []
        now = time.time()
        if now - self.read_at < every:
            return self.cache
        with self.lock:
            acc, self.acc = self.acc, {}
        dt = max(0.2, now - self.last)
        self.last = self.read_at = now
        totals = {}
        for pid, (rx, tx) in acc.items():
            name = names.get(pid) or ("SYSTEM" if pid in (0, 4) else f"PID {pid}")
            t = totals.setdefault(name, [0, 0])
            t[0] += rx / dt
            t[1] += tx / dt
        for name in list(self.rates):
            if name not in totals:
                totals[name] = [0, 0]
        out = {}
        for name, (rx, tx) in totals.items():
            prev = self.rates.get(name, (0, 0, now))
            down, up = prev[0] * 0.4 + rx * 0.6, prev[1] * 0.4 + tx * 0.6
            seen = now if rx or tx else prev[2]
            if now - seen < 30:
                out[name] = (down, up, seen)
        self.rates = out
        rows = sorted(out.items(), key=lambda kv: kv[1][0] + kv[1][1], reverse=True)
        self.cache = [{"name": n, "down": d, "up": u} for n, (d, u, _) in rows[:30]]
        return self.cache


# --== GPU USERS (PDH) ==--

class PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", PDH_FMT_COUNTERVALUE)]


class GpuWatch:
    PID_RE = re.compile(r"pid_(\d+)_.*engtype_([\w ]+)", re.I)

    def __init__(self):
        self.query = None
        if not IS_WIN:
            return
        self.pdh = ctypes.windll.pdh
        self.pdh.PdhGetFormattedCounterArrayW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                                         ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
        handle = ctypes.c_void_p()
        if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(handle)) != 0:
            return
        self.query = handle
        self.util = ctypes.c_void_p()
        self.mem = ctypes.c_void_p()
        self.pdh.PdhAddEnglishCounterW(handle, "\\GPU Engine(*)\\Utilization Percentage", None, ctypes.byref(self.util))
        self.pdh.PdhAddEnglishCounterW(handle, "\\GPU Process Memory(*)\\Dedicated Usage", None, ctypes.byref(self.mem))
        self.pdh.PdhCollectQueryData(handle)

    # -= Read a wildcard counter as name -> value =-
    def array(self, counter):
        size, count = ctypes.c_ulong(0), ctypes.c_ulong(0)
        fmt = 0x00000200 | 0x00008000
        self.pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return []
        buf = (ctypes.c_byte * size.value)()
        if self.pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), buf) != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
        return [(items[i].szName or "", items[i].FmtValue.doubleValue) for i in range(count.value)]

    # -= Programs by GPU load and VRAM, every few seconds =-
    def read(self, names, every=3):
        if not self.query:
            return []
        if time.time() - getattr(self, "last", 0) < every:
            return self.cache
        self.last = time.time()
        self.cache = self.fresh(names)
        return self.cache

    # -= Read the counters now =-
    def fresh(self, names):
        self.pdh.PdhCollectQueryData(self.query)
        engines, vram = {}, {}
        for inst, val in self.array(self.util):
            m = self.PID_RE.search(inst)
            if m:
                key = (int(m.group(1)), m.group(2).strip())
                engines[key] = engines.get(key, 0) + val
        for inst, val in self.array(self.mem):
            m = re.search(r"pid_(\d+)", inst, re.I)
            if m:
                pid = int(m.group(1))
                vram[pid] = vram.get(pid, 0) + val
        per_pid = {}
        for (pid, _), val in engines.items():
            per_pid[pid] = max(per_pid.get(pid, 0), val)
        totals = {}
        for pid in set(per_pid) | set(vram):
            name = names.get(pid)
            if not name:
                continue
            t = totals.setdefault(name, {"name": name, "pct": 0.0, "vram": 0.0})
            t["pct"] += per_pid.get(pid, 0)
            t["vram"] += vram.get(pid, 0)
        ranked = sorted(totals.values(), key=lambda t: (t["pct"], t["vram"]), reverse=True)
        return [t for t in ranked if t["pct"] >= 0.1 or t["vram"] >= 1048576][:30]


# --== FPS (PRESENTMON) ==--

class FpsReader:
    UI_APPS = {"spotify.exe", "discord.exe", "claude.exe", "opera.exe", "opera_gx.exe", "chrome.exe", "msedge.exe", "firefox.exe",
               "brave.exe", "vivaldi.exe", "msedgewebview2.exe", "githubdesktop.exe", "explorer.exe", "obs64.exe", "emeet studio.exe",
               "code.exe", "steamwebhelper.exe", "steam.exe", "textinputhost.exe", "applicationframehost.exe", "searchhost.exe",
               "searchapp.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "nvidia overlay.exe", "parsecd.exe",
               "voicemoddesktop.exe", "slack.exe", "teams.exe", "ms-teams.exe", "notepad.exe", "windowsterminal.exe", "sysmon.exe",
               "epicgameslauncher.exe", "battle.net.exe", "riotclientux.exe", "epicwebhelper.exe", "lghub.exe", "icue.exe"}

    WINDOW = 1000
    LAG = 0.25
    HOLD = 5.0
    KEEP = 6.0

    def __init__(self, exe):
        self.exe = exe
        self.frames = {}
        self.clock = 0.0
        self.clock_wall = 0.0
        self.names = {}
        self.lock = threading.Lock()
        self.status = "off"
        self.own = set()
        self.own_time = 0
        self.focus = None
        self.fg_new = (None, 0)
        self.shown = None
        self.seen = {}
        self.read_lock = threading.Lock()
        self.last = (0, (None, None))
        self.want = threading.Event()
        self.done = threading.Event()
        self.worker = None
        self.focus_ms = 0
        self.pin = None
        self.counts = {}
        self.games = set()
        self.lead = (None, 0)
        self.focus_name = None
        self.valid = None

    # -= Locate PresentMon =-
    def find(self):
        for cand in (APP_DIR / self.exe, APP_DIR / "tools" / self.exe, DATA_DIR / self.exe):
            if cand.exists():
                return str(cand)
        return shutil.which(self.exe)

    # -= Start reader thread =-
    def start(self):
        exe = self.find() if IS_WIN else None
        if not exe:
            self.status = "missing"
            return
        if not is_admin():
            self.status = "admin"
            log("PRESENTMON NEEDS SYSMON TO RUN AS ADMIN")
            return
        threading.Thread(target=self.supervise, args=(exe,), daemon=True).start()

    # -= Restart PresentMon if it exits =-
    def supervise(self, exe):
        quick = 0
        while True:
            t0 = time.time()
            self.run(exe)
            quick = quick + 1 if time.time() - t0 < 10 else 0
            time.sleep(2 if 0 < quick <= 3 else 15)

    # -= Read PresentMon CSV from stdout =-
    def run(self, exe):
        args = [exe, "--output_stdout", "--stop_existing_session",
                "--session_name", "MBMonitor", "--no_console_stats", "--v1_metrics",
                "--no_track_gpu", "--no_track_input"]
        try:
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, creationflags=0x08000000, cwd=AWAY)
        except OSError as err:
            self.status = "error"
            log(f"PRESENTMON FAILED TO START: {err}")
            return
        KillJob.add(proc)
        self.status = "on"
        reader = csv.reader(proc.stdout)
        header = None
        with self.lock:
            self.frames.clear()
            self.clock, self.clock_wall = 0.0, time.time()
        for row in reader:
            if not row:
                continue
            if header is None or row[0].lower() == "application":
                header = [h.strip().lower() for h in row]
                continue
            self.feed(dict(zip(header, row)))
        self.status = "exited"
        err = (proc.stderr.read() or "").strip().replace("\n", " | ")
        log(f"PRESENTMON EXITED ({proc.wait()}): {err[:300]}")

    # -= One PresentMon row, filed by when the frame was presented, not when the row arrived =-
    def feed(self, rec, now=None):
        now = time.time() if now is None else now
        t, ms = num(rec.get("timeinseconds")), num(rec.get("msbetweenpresents"))
        app = rec.get("application", "?")
        with self.lock:
            if t is None:
                t = self.clock + max(0.0, now - self.clock_wall) if self.clock_wall else 0.0
            if t > self.clock:
                self.clock, self.clock_wall = t, now
            if not ms or ms <= 0 or app.lower() in ("dwm.exe", "explorer.exe"):
                return
            try:
                pid = int(rec.get("processid") or 0)
            except ValueError:
                pid = 0
            self.names[pid] = app
            q = self.frames.setdefault((pid, rec.get("swapchainaddress", "")), deque())
            q.append((t, ms))
            while len(q) > 4000 or (q and self.clock - q[0][0] > self.KEEP):
                q.popleft()

    # -= Present-time clock: rows come in batches, so time only moves on by itself after a second of silence =-
    def now_pm(self, now):
        return self.clock + max(0.0, now - self.clock_wall - 1.0)

    # -= FPS over the last second of present time, partial frames counted in part =-
    def rate(self, q, ref):
        start, frames, busy, newest = ref - self.WINDOW / 1000, 0.0, 0.0, None
        for t, ms in reversed(q):
            if t > ref:
                continue
            if t <= start:
                break
            part = min(ms, (t - start) * 1000)
            frames += part / ms
            busy += part
            newest = t if newest is None else newest
        if newest is None:
            return 0.0
        return frames * 1000 / max(busy + (ref - newest) * 1000, self.WINDOW)

    # -= Sysmon and its webview processes =-
    def own_pids(self):
        table = getattr(self, "table", None)
        if table is not None and table.own:
            return table.own
        if time.time() - self.own_time > 5:
            self.own_time = time.time()
            me = psutil.Process()
            try:
                self.own = {me.pid} | {c.pid for c in me.children(recursive=True)}
            except psutil.Error:
                self.own = {me.pid}
        return self.own

    # -= Process that owns the focused window =-
    def focused_pid(self):
        if not IS_WIN:
            return None
        t0 = time.perf_counter()
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        hwnd = user32.GetForegroundWindow()
        pid = ctypes.c_ulong(0)
        if hwnd:
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        self.focus_ms = (time.perf_counter() - t0) * 1000
        return pid.value or None

    # -= Cached read, safe from any thread: waits at most 250 ms, then hands back the last value =-
    def read(self):
        if time.time() - self.last[0] <= 0.05:
            return self.last[1]
        with self.read_lock:
            if self.worker is None:
                self.worker = threading.Thread(target=self.work, daemon=True)
                self.worker.start()
        self.done.clear()
        self.want.set()
        self.done.wait(0.25)
        return self.last[1]

    # -= Compute on request in its own thread, so a stuck system call never holds up a snapshot =-
    def work(self):
        while True:
            self.want.wait()
            self.want.clear()
            t0 = time.perf_counter()
            try:
                self.last = (time.time(), self.compute())
            except Exception as err:
                log(f"FPS READ FAILED: {err!r}")
                self.last = (time.time(), (None, None))
            self.done.set()
            ms = (time.perf_counter() - t0) * 1000
            if ms > 1000:
                log(f"SLOW FPS READ {ms:.0f} ms (focus check {self.focus_ms:.0f} ms)")

    # -= FPS of the focused app, else the busiest other app =-
    def compute(self):
        now = time.time()
        own = self.own_pids()
        fg = self.focused_pid()
        if fg and fg not in own and fg != self.focus:
            if self.fg_new[0] != fg:
                self.fg_new = (fg, now)
            elif now - self.fg_new[1] >= 1.5:
                self.focus = fg
                self.focus_name = self.name_of(fg)
        counts = {}
        with self.lock:
            pm = self.now_pm(now)
            ref = pm - self.LAG
            for key, q in list(self.frames.items()):
                while q and pm - q[0][0] > self.KEEP:
                    q.popleft()
                if not q:
                    del self.frames[key]
                    continue
                pid = key[0]
                if pid in own or pm - q[-1][0] > self.HOLD:
                    continue
                counts[pid] = max(counts.get(pid, 0), self.rate(q, ref))
            for pid in counts:
                self.seen[pid] = (self.names.get(pid, "?"), now)
            live = {k[0] for k in self.frames}
            for pid in list(self.names):
                if pid not in live:
                    del self.names[pid]
        for pid, (_, t) in list(self.seen.items()):
            if now - t > 10:
                del self.seen[pid]
        by_name = {}
        for p, f in counts.items():
            by_name[self.seen[p][0]] = max(f, by_name.get(self.seen[p][0], 0))
        self.counts = by_name
        self.games.update(n.lower() for n, f in by_name.items() if f >= 20 and n.lower() not in self.UI_APPS)
        mine = {p: f for p, f in counts.items() if self.pin and self.seen[p][0].lower() == self.pin}
        if mine:
            pid = max(mine, key=mine.get)
        elif self.pin and any(n.lower() == self.pin for n, _ in self.seen.values()):
            return 0, next(n for n, _ in self.seen.values() if n.lower() == self.pin)
        elif counts:
            pid = self.auto(counts, now)
        else:
            return None, None
        self.shown = pid
        return round(counts.get(pid, 0)), self.seen[pid][0]


    # -= Rank a candidate: focused game, any game, focused app, OBS, anything else =-
    def rank(self, pid, counts):
        name = self.seen[pid][0].lower()
        game = name not in self.UI_APPS and (counts[pid] >= 5 or name in self.games)
        focused = pid == self.focus
        tier = 4 if game and focused else 3 if game else 2 if focused else 1 if name == "obs64.exe" else 0
        return tier, counts[pid]

    # -= Exe name of a pid, lower case =-
    def name_of(self, pid):
        try:
            return psutil.Process(pid).name().lower()
        except (psutil.Error, OSError):
            return None

    # -= Follow the last focused app that was presenting frames =-
    def by_focus(self, counts):
        name = self.focus_name
        if name and any(self.seen[p][0].lower() == name for p in counts):
            self.valid = name
        mine = [p for p in counts if self.seen[p][0].lower() == self.valid]
        return max(mine, key=counts.get) if mine else max(counts, key=lambda p: self.rank(p, counts))

    # -= Automatic pick, switching only when a better tier holds for the set time =-
    def auto(self, counts, now):
        if CFG.get("fps_source") == "focus":
            self.lead = (None, 0)
            return self.by_focus(counts)
        best = max(counts, key=lambda p: self.rank(p, counts))
        cur = self.shown if self.shown in counts else None
        if cur is None or best == cur:
            self.lead = (None, 0)
            return best
        if self.rank(best, counts)[0] <= self.rank(cur, counts)[0]:
            self.lead = (None, 0)
            return cur
        if self.lead[0] != best:
            self.lead = (best, now)
        return best if now - self.lead[1] >= CFG.get("fps_switch_s", 2) else cur

    # -= Apps presenting frames right now, busiest first =-
    def apps(self):
        return [{"name": n, "fps": round(f)} for n, f in sorted(self.counts.items(), key=lambda x: -x[1])][:12]

    # -= Follow one app by name, or None for automatic =-
    def set_pin(self, name):
        self.pin = (name or "").strip().lower() or None
        self.last = (0, self.last[1])
        log(f"FPS PINNED TO {name}" if self.pin else "FPS BACK TO AUTO")


# --== RAM CONSUMERS ==--

class GrowthWatch:
    STEP, KEEP, MIN_MINS = 60, 60, 20

    def __init__(self):
        self.samples = deque(maxlen=self.KEEP)
        self.found = []

    # -= Minutes of history so far =-
    def mins(self, now):
        return round((now - self.samples[0][0]) / 60) if self.samples else 0

    # -= Programs whose memory climbed steadily over the last hour, sampled once a minute =-
    def read(self, cur, now):
        if self.samples and now - self.samples[-1][0] < self.STEP:
            return self.found
        self.samples.append((now, dict(cur)))
        out, n = [], len(self.samples)
        if n > self.MIN_MINS:
            cuts = [self.samples[round(i * (n - 1) / 6)] for i in range(7)]
            hours = (cuts[-1][0] - cuts[0][0]) / 3600
            for name, last in cuts[-1][1].items():
                seq = [c[1].get(name) for c in cuts]
                if None in seq:
                    continue
                grew, ups = last - seq[0], sum(1 for a, b in zip(seq, seq[1:]) if b > a)
                if ups >= 5 and grew >= 48 * 2**20 and grew >= seq[0] * 0.15:
                    out.append({"name": name, "grew": grew, "per_h": round(grew / hours), "now": last})
            out.sort(key=lambda g: -g["grew"])
        self.found = out[:5]
        return self.found


class ProcWatch:
    SKIP = {"system idle process", "system", "registry", "memory compression", ""}
    PROTECTED = {"csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "smss.exe",
                 "svchost.exe", "dwm.exe", "fontdrvhost.exe", "lsaiso.exe", "sihost.exe", "ctfmon.exe"}

    def __init__(self, window=3):
        self.window = window
        self.samples = deque()
        self.pids = {}
        self.services = None
        self.frozen = None
        self.states = {}
        self.rise, self.deltas, self.rise_at = (None, 0), {}, 0
        self.growth = GrowthWatch()

    # -= RAM per program name =-
    def snapshot(self, table):
        totals, pids, susp = {}, {}, {}
        for pid, (name, rss, _, frozen, _, _) in table.rows.items():
            if name.lower() in self.SKIP:
                continue
            totals[name] = totals.get(name, 0) + rss
            pids.setdefault(name, []).append(pid)
            susp[name] = susp.get(name, True) and frozen
        self.pids = pids
        self.frozen = {n for n, f in susp.items() if f} if table.mode == "nt" else None
        return totals

    # -= pid -> program name from the last snapshot =-
    def pid_names(self):
        return {pid: name for name, pids in self.pids.items() for pid in pids}

    # -= True when every process of a program is suspended (psutil path: stops at the first running one, cached 10 s) =-
    def suspended(self, name):
        if self.frozen is not None:
            return name in self.frozen
        now = time.time()
        hit = self.states.get(name)
        if hit and now - hit[0] < 10:
            return hit[1]
        stopped = None
        for pid in self.pids.get(name, []):
            try:
                if psutil.Process(pid).status() != psutil.STATUS_STOPPED:
                    stopped = False
                    break
                stopped = True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self.states = {n: v for n, v in self.states.items() if now - v[0] < 10}
        self.states[name] = (now, bool(stopped))
        return bool(stopped)

    # -= Kill every process with this name =-
    def kill(self, name):
        if not name or name.lower() in self.PROTECTED or name.lower() in self.SKIP:
            return {"ok": False, "error": "PROTECTED"}
        if name.startswith("svc:") and (not self.services or self.services.locked(name, self.pids.get(name, []))):
            return {"ok": False, "error": "WINDOWS NEEDS THIS SERVICE"}
        if name == ProcTable.SELF:
            log("KILL MerSysmon: closing itself")
            threading.Thread(target=shutdown, args=("QUIT REQUESTED FROM THE PROGRAM LIST",), daemon=True).start()
            return {"ok": True, "killed": len(self.pids.get(name, [])), "denied": 0, "quit": True}
        me = os.getpid()
        killed, denied = 0, 0
        for pid in self.pids.get(name, []):
            if pid == me:
                continue
            try:
                psutil.Process(pid).kill()
                killed += 1
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                denied += 1
        log(f"KILL {name}: {killed} killed, {denied} denied")
        if not killed:
            return {"ok": False, "error": "ACCESS DENIED" if denied else "NOT RUNNING"}
        return {"ok": True, "killed": killed, "denied": denied}

    # -= Top user and biggest riser =-
    def read(self, table):
        now = time.time()
        cur = self.snapshot(table)
        self.samples.append((now, cur))
        while len(self.samples) > 1 and now - self.samples[1][0] >= self.window:
            self.samples.popleft()
        top = max(cur.items(), key=lambda kv: kv[1], default=(None, 0))
        old_t, old = self.samples[0]
        if now - self.rise_at >= self.window - 0.25 and now - old_t >= self.window - 0.5:
            rise = (None, 0)
            for name, used in cur.items():
                delta = used - old.get(name, 0)
                if delta > rise[1]:
                    rise = (name, delta)
            self.rise, self.deltas, self.rise_at = rise, {n: b - old.get(n, b) for n, b in cur.items()}, now
        rise, deltas = self.rise, self.deltas
        full = sorted(cur.items(), key=lambda kv: kv[1], reverse=True)
        ranked = full[:6]
        shown = {n for n, _ in ranked} | ({rise[0]} if rise[0] else set())
        frozen = sorted(n for n in shown if self.suspended(n))
        return {"top": top[0], "top_bytes": top[1], "rise": rise[0], "rise_bytes": rise[1],
                "rise_total": cur.get(rise[0], 0) if rise[0] else 0,
                "list": [{"name": n, "bytes": b} for n, b in ranked],
                "all": [{"name": n, "bytes": b, "delta": deltas.get(n, 0), "count": len(self.pids.get(n, []))} for n, b in top_rows(full)],
                "growers": self.growth.read(cur, now), "growers_mins": self.growth.mins(now),
                "suspended": frozen}


# --== FROZEN APPS ==--

class HangWatch:
    def __init__(self):
        self.lock = threading.Lock()
        self.hung = {}
        self.since = {}
        self.names = {}
        self.windowed = set()

    # -= Start the window scan thread =-
    def start(self):
        if IS_WIN:
            threading.Thread(target=self.loop, daemon=True).start()

    # -= pid of every visible top-level window that stopped answering =-
    def scan(self):
        user32 = ctypes.windll.user32
        user32.IsHungAppWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetWindow.restype = ctypes.c_void_p
        user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        dwm = ctypes.windll.dwmapi
        dwm.DwmGetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
        pids, open_ = set(), set()
        proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):
                pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if not pid.value:
                    return True
                if user32.IsHungAppWindow(hwnd):
                    pids.add(pid.value)
                cloaked = ctypes.c_int(0)
                dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
                if user32.GetWindowTextLengthW(hwnd) and not user32.GetWindowLongW(hwnd, -20) & 0x80 and not cloaked.value:
                    open_.add(pid.value)
            return True
        user32.EnumWindows(proto(each), None)
        self.windowed = open_
        return pids

    # -= Rescan every 2 s =-
    def loop(self):
        while True:
            try:
                pids = self.scan()
                names = self.names
                now = time.time()
                with self.lock:
                    cur = {names.get(pid) or f"PID {pid}" for pid in pids}
                    for name in cur - set(self.since):
                        self.since[name] = now
                        log(f"NOT RESPONDING: {name}")
                    for name in set(self.since) - cur:
                        log(f"RESPONDING AGAIN: {name} after {now - self.since[name]:.0f} s")
                        del self.since[name]
            except Exception as err:
                log(f"HANG SCAN FAILED: {err}")
                time.sleep(30)
            time.sleep(2)

    # -= Programs not responding, with seconds frozen =-
    def read(self, names):
        self.names = names
        now = time.time()
        with self.lock:
            return [{"name": n, "secs": round(now - t)} for n, t in sorted(self.since.items(), key=lambda kv: kv[1])]


# --== OBS ==--

class ObsWatch:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.data = None
        self.status = "off"
        self.sock = None
        self.buf = b""
        self.rec_hist = deque()

    # -= Start the connect loop =-
    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    # -= Latest stats, or just the status =-
    def read(self):
        with self.lock:
            return dict(self.data, status="on") if self.status == "on" and self.data else {"status": self.status}

    # -= Reconnect forever, quietly while OBS is closed =-
    def loop(self):
        while True:
            try:
                self.session()
            except PermissionError:
                self.set_status("auth", "OBS PASSWORD REJECTED // SET IT IN SETTINGS > SOURCES")
            except (OSError, ValueError, KeyError) as err:
                was = self.status
                self.set_status("off", f"OBS DISCONNECTED ({err})" if was == "on" else None)
            finally:
                try:
                    self.sock and self.sock.close()
                except OSError:
                    pass
                self.sock = None
            time.sleep(30 if self.status == "auth" else 5)

    # -= Change status and log it once =-
    def set_status(self, status, msg=None):
        with self.lock:
            changed = status != self.status
            self.status = status
            if status != "on":
                self.data = None
        if changed and msg:
            log(msg)

    # -= Raw bytes from the socket =-
    def take(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    # -= Send one masked text or control frame =-
    def send_frame(self, payload, op=1):
        head = bytes([0x80 | op])
        n = len(payload)
        head += bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + n.to_bytes(2, "big") if n < 65536 else bytes([0xFF]) + n.to_bytes(8, "big")
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    # -= One JSON message =-
    def send(self, op, d):
        self.send_frame(json.dumps({"op": op, "d": d}).encode())

    # -= Next JSON message, answering pings =-
    def recv(self):
        parts = []
        while True:
            b0, b1 = self.take(2)
            n = b1 & 0x7F
            n = int.from_bytes(self.take(2 if n == 126 else 8), "big") if n >= 126 else n
            mask = self.take(4) if b1 & 0x80 else None
            data = self.take(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            op = b0 & 0x0F
            if op == 8:
                code = int.from_bytes(data[:2], "big") if len(data) >= 2 else 0
                if code in (4008, 4009):
                    raise PermissionError(code)
                raise ConnectionError(f"closed {code}")
            if op == 9:
                self.send_frame(data, 0xA)
                continue
            if op in (0, 1):
                parts.append(data)
                if b0 & 0x80:
                    return json.loads(b"".join(parts))

    # -= Connect, log in, then poll once a second =-
    def session(self):
        url = (self.cfg.get("obs_url") or "ws://127.0.0.1:4455").split("://", 1)[-1].strip("/")
        host, _, port = url.partition(":")
        self.buf = b""
        self.sock = socket.create_connection((host or "127.0.0.1", int(port or 4455)), timeout=3)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET / HTTP/1.1\r\nHost: {host}:{port or 4455}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: obswebsocket.json\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("no websocket")
        hello = self.recv()["d"]
        ident = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = hello.get("authentication")
        if auth:
            pw = self.cfg.get("obs_password") or ""
            if not pw:
                raise PermissionError("no password")
            secret = base64.b64encode(hashlib.sha256((pw + auth["salt"]).encode()).digest())
            ident["authentication"] = base64.b64encode(hashlib.sha256(secret + auth["challenge"].encode()).digest()).decode()
        self.send(1, ident)
        if self.recv().get("op") != 2:
            raise ConnectionError("not identified")
        self.set_status("on", f"OBS CONNECTED {host}:{port or 4455} (OBS {hello.get('obsWebSocketVersion', '?')})")
        prev, base, n = None, {}, 0
        while True:
            t0 = time.time()
            n += 1
            for kind in ("GetStats", "GetStreamStatus", "GetRecordStatus"):
                self.send(6, {"requestType": kind, "requestId": f"{kind}{n}"})
            got = {}
            while len(got) < 3:
                msg = self.recv()
                if msg.get("op") == 7 and msg["d"].get("requestId", "").endswith(str(n)):
                    got[msg["d"]["requestType"]] = msg["d"].get("responseData") or {}
            data, prev, base = self.shape(got, prev, base, t0)
            with self.lock:
                self.data = data
            time.sleep(max(0.1, 1 - (time.time() - t0)))

    # -= Bytes a second the recording grows by, averaged over the last minute =-
    def rec_rate(self, rc, rec, now):
        hist = self.rec_hist
        if not rec or rc.get("outputPaused"):
            hist.clear()
            return 0.0
        size = rc.get("outputBytes", 0)
        if hist and size < hist[-1][1]:
            hist.clear()
        hist.append((now, size))
        while now - hist[0][0] > 60:
            hist.popleft()
        span = now - hist[0][0]
        if span >= 5:
            return max(0.0, (size - hist[0][1]) / span)
        secs = (rc.get("outputDuration") or 0) / 1000
        return size / secs if secs >= 5 else 0.0

    # -= Turn the three replies into one snapshot with per second rates =-
    def shape(self, got, prev, base, now):
        st, sm, rc = got.get("GetStats", {}), got.get("GetStreamStatus", {}), got.get("GetRecordStatus", {})
        live, rec = bool(sm.get("outputActive")), bool(rc.get("outputActive"))
        cur = {"render": st.get("renderSkippedFrames", 0), "render_total": st.get("renderTotalFrames", 0),
               "encode": st.get("outputSkippedFrames", 0), "encode_total": st.get("outputTotalFrames", 0),
               "drop": sm.get("outputSkippedFrames", 0) if live else 0, "drop_total": sm.get("outputTotalFrames", 0) if live else 0,
               "bytes": sm.get("outputBytes", 0) if live else 0, "t": now}
        rec_bps, free = self.rec_rate(rc, rec, now), (st.get("availableDiskSpace") or 0) * 1048576
        on = live or rec
        if on and not base.get("on"):
            base = {"on": True, **{k: cur[k] for k in ("render", "render_total", "encode", "encode_total")}}
        elif not on:
            base = {}
        dt = max(0.2, now - prev["t"]) if prev else 1
        per = lambda k: max(0, cur[k] - prev[k]) / dt if prev else 0
        since = lambda k: cur[k] - base.get(k, 0)
        pct = lambda a, b: round(100 * a / b, 2) if b else 0.0
        out = {"live": live, "rec": rec, "paused": bool(rc.get("outputPaused")), "reconnecting": bool(sm.get("outputReconnecting")),
               "live_ms": sm.get("outputDuration", 0) if live else 0, "rec_ms": rc.get("outputDuration", 0) if rec else 0,
               "render": since("render"), "render_pct": pct(since("render"), since("render_total")),
               "encode": since("encode"), "encode_pct": pct(since("encode"), since("encode_total")),
               "drop": cur["drop"], "drop_pct": pct(cur["drop"], cur["drop_total"]),
               "render_ps": round(per("render"), 2), "encode_ps": round(per("encode"), 2), "drop_ps": round(per("drop"), 2),
               "kbps": round(per("bytes") * 8 / 1000, 1) if live else round(rec_bps * 8 / 1000, 1),
               "rec_bps": round(rec_bps), "rec_left_s": round(free / rec_bps) if rec_bps > 0 and free else None,
               "congestion": round(100 * (sm.get("outputCongestion") or 0), 1) if live else 0,
               "cpu": st.get("cpuUsage"), "fps": st.get("activeFps"), "frame_ms": st.get("averageFrameRenderTime"),
               "mem": (st.get("memoryUsage") or 0) * 1048576, "disk_free": (st.get("availableDiskSpace") or 0) * 1048576}
        return out, cur, base


# --== PARSEC ==--

class ParsecWatch:
    API = "https://kessel-api.parsec.app"
    UA = "parsec/150-93b Windows/11 libmatoya/4.0"
    FILE = DATA_DIR / "parsec_session.json"

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.hosts = []
        self.status = "login"
        self.checked = 0
        self.up = {}
        self.events = deque(maxlen=20)
        self.wake = threading.Event()
        try:
            self.session = json.loads(self.FILE.read_text()).get("session_id")
        except (OSError, ValueError):
            self.session = None
        if self.session:
            self.status = "on"

    # -= One HTTPS call to Parsec =-
    def call(self, path, body=None, auth=True):
        req = urllib.request.Request(self.API + path, data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET")
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", self.UA)
        if auth:
            req.add_header("Authorization", f"Bearer {self.session}")
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read() or b"{}")
            except ValueError:
                return err.code, {}

    # -= Log in once; only the session id is kept =-
    def login(self, email, password, tfa=""):
        code, data = self.call("/v1/auth", {"email": email, "password": password, "tfa": tfa or ""}, auth=False)
        if code == 201 and data.get("session_id"):
            self.session = data["session_id"]
            try:
                self.FILE.write_text(json.dumps({"session_id": self.session}))
            except OSError as err:
                log(f"PARSEC SESSION SAVE FAILED: {err}")
            self.status = "on"
            log("PARSEC LOGGED IN")
            self.wake.set()
            return {"ok": True}
        if data.get("tfa_required"):
            return {"ok": False, "tfa": True, "error": "ENTER YOUR 2FA CODE"}
        return {"ok": False, "error": str(data.get("error") or f"LOGIN FAILED (HTTP {code})").upper()}

    # -= Forget the session =-
    def logout(self):
        self.session = None
        with self.lock:
            self.hosts, self.up = [], {}
        self.status = "login"
        try:
            self.FILE.unlink()
        except OSError:
            pass
        log("PARSEC LOGGED OUT")
        return {"ok": True}

    # -= Watched names, lower case, with or without #id =-
    def watched(self):
        return [w.strip().lower() for w in self.cfg.get("parsec_watch") or [] if w.strip()]

    # -= Does a host belong to a watched name =-
    @staticmethod
    def match(host, names):
        u = host.get("user") or {}
        full = f"{u.get('name', '')}#{u.get('id', '')}".lower()
        return next((n for n in names if n == full or n == str(u.get("name", "")).lower()), None)

    # -= Poll the host list on the set interval =-
    def loop(self):
        while True:
            if self.session:
                try:
                    self.poll()
                except (OSError, ValueError) as err:
                    if self.status != "error":
                        log(f"PARSEC POLL FAILED: {err}")
                    self.status = "error"
            self.wake.wait(max(10, CFG.get("parsec_s", 30)))
            self.wake.clear()

    # -= Read hosts and note who came and went =-
    def poll(self):
        code, data = self.call("/v2/hosts?mode=desktop&public=false")
        if code == 401:
            log("PARSEC SESSION EXPIRED // LOG IN AGAIN")
            self.logout()
            self.status = "expired"
            return
        if code != 200:
            raise ValueError(f"HTTP {code} {data.get('error', '')}")
        names = self.watched()
        hosts = []
        for h in data.get("data") or []:
            u = h.get("user") or {}
            hosts.append({"user": u.get("name", "?"), "id": u.get("id"), "host": h.get("name", "?"), "players": h.get("players", 0),
                          "max": h.get("max_players", 0), "online": h.get("online", True), "watch": bool(self.match(h, names))})
        up = {}
        for h in hosts:
            if h["watch"] and h["online"]:
                up.setdefault(h["user"], h["host"])
        now = time.time()
        with self.lock:
            for u, host in up.items():
                if u not in self.up:
                    self.events.append({"t": now, "user": u, "host": host, "up": True})
                    log(f"PARSEC {u} AVAILABLE ON {host}")
            for u in self.up:
                if u not in up:
                    self.events.append({"t": now, "user": u, "host": self.up[u], "up": False})
                    log(f"PARSEC {u} GONE")
            self.hosts, self.up = sorted(hosts, key=lambda h: (not h["watch"], h["user"].lower())), up
            self.checked = now
        self.status = "on"

    # -= Snapshot for the UI =-
    def read(self):
        with self.lock:
            return {"status": self.status, "watch": self.cfg.get("parsec_watch") or [], "up": [{"user": u, "host": h} for u, h in self.up.items()],
                    "hosts": list(self.hosts), "events": list(self.events), "checked": self.checked}


# --== COLLECTOR ==--

class Collector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.names = machine_names()
        self.net_prev = None
        self.recent = deque(maxlen=20)
        self.fps = FpsReader(cfg["presentmon"])
        self.disk_act = DiskActivity()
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
        return out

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
        lhm = fetch_lhm(cfg["lhm_url"])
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
            tctl = pick(s, "temp", r"tctl")
            limit = cfg.get("cpu_limit") or (100 if "intel" in (cpu_hw["name"] or "").lower() else 95)
            edge = tctl if tctl is not None else pick(s, "temp", r"core max", r"package")
            if edge is not None:
                self.cpu_throt = edge >= limit - (4 if self.cpu_throt else 1)
            cpu.update({"tctl": tctl, "limit": limit, "throttle": edge is not None and self.cpu_throt})

        board_temp = None
        if board_hw:
            s = board_hw["sensors"]
            board_temp = pick(s, "temp", r"system|motherboard|mainboard", r".")
            fan_pat = re.escape(cfg["cpu_fan"]) if cfg["cpu_fan"] else None
            cpu["fan"] = (pick(s, "fan", fan_pat) if fan_pat else None) or pick(s, "fan", r"cpu", r"#1|fan 1", r"pump") or None
            if not cpu["fan"]:
                cpu["fan"] = next((x["value"] for x in s if x["group"].lower().startswith("fan") and x["value"]), None)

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
        gpu_users = self.gpu_users.read(self.procs.pid_names()) if gpu else None
        mark("procs")
        net = {**self.network(), "ping": self.pinger.read(), "users": self.net_users.read(self.procs.pid_names()), "users_status": self.net_users.status}
        mark("net")
        disks = self.storage()
        mark("disks")
        self.lap = lap

        return {
            "ok": True,
            "lhm": bool(lhm),
            "host": {"board": cfg["board_label"] or (board_hw["name"] if board_hw else self.names["board"]),
                     "board_temp": board_temp, "hostname": socket.gethostname(), "uptime": uptime},
            "fps": {"fps": fps, "app": fps_app, "hz": hz, "status": self.fps.status, "pin": self.fps.pin, "apps": self.fps.apps()},
            "cpu": {**cpu, "threads": psutil.cpu_percent(None, percpu=True), "users": cpu_users},
            "gpu": {**gpu, "users": gpu_users} if gpu else None,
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
        }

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
        diag = Diag()
        while True:
            delay = max(self.cfg["refresh_ms"], 250) / 1000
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
            with STATE["lock"]:
                STATE["stats"] = snap
            if snap.get("ok"):
                try:
                    HISTORY.add(snap, self.cfg)
                    diag.tick(self, snap, ms)
                except Exception as err:
                    diag.error("HISTORY/DIAG", err)
            time.sleep(max(0.05, delay - ms / 1000))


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
                    "threads": [max(0, w(25, 50)) for _ in range(16)],
                    "users": [{"name": "game.exe", "pct": w(14, 4)}, {"name": "chrome.exe", "pct": w(5, 3)}, {"name": "Discord.exe", "pct": 2.1}, {"name": "Spotify.exe", "pct": 1.2}, {"name": "explorer.exe", "pct": 0.4}, {"name": "svc:dps", "pct": 0.3}]},
            "gpu": {"name": "RX 6900 XT", "load": w(96, 4), "temp": w(79, 2), "hotspot": w(92, 2), "clock": w(2255, 30), "power": w(254, 8), "fan": 1074, "fan_pct": w(62, 4), "mem_clock": 2000,
                    "limits": ["POWER"] if self.t % 40 >= 12 else ["POWER", "THERMAL"], "throttle": self.t % 40 < 12, "vram_used": 5943, "vram_total": 16368, "enc": max(0, round(w(34, 16))), "dec": max(0, round(w(6, 8))),
                    "users": [{"name": "game.exe", "pct": w(88, 6), "vram": 4.1 * 2**30}, {"name": "dwm.exe", "pct": 3.2, "vram": 310 * 2**20}, {"name": "chrome.exe", "pct": 1.4, "vram": 520 * 2**20}, {"name": "Discord.exe", "pct": 0.6, "vram": 140 * 2**20}]},
            "ram": {"load": 39, "used": 12707 * 2**20, "free": 19972 * 2**20, "total": 32679 * 2**20, "label": "DDR4-3800", "swap_used": w(2.1, 0.2) * 2**30, "swap_total": 8 * 2**30, "procs": 214,
                    "commit_used": w(27.5, 0.4) * 2**30, "commit_total": 40 * 2**30, "commit_pct": 68.8},
            "self": {"cpu": w(1.6, 0.4), "mem": 412 * 2**20, "ms": w(62, 8)},
            "procs": {"top": "chrome.exe", "top_bytes": 3.4 * 2**30, "rise": "Discord.exe", "rise_bytes": w(60, 50) * 2**20, "rise_total": 1210 * 2**20,
                    "list": [{"name": n, "bytes": b * 2**20} for n, b in (("chrome.exe", 3480), ("Discord.exe", 1210), ("steamwebhelper.exe", 890), ("Spotify.exe", 640), ("explorer.exe", 310), ("MerSysmon.exe", 96))], "suspended": ["Spotify.exe"],
                    "growers": [{"name": "Discord.exe", "grew": 412 * 2**20, "per_h": 430 * 2**20, "now": 1210 * 2**20}, {"name": "chrome.exe", "grew": 655 * 2**20, "per_h": 655 * 2**20, "now": 3480 * 2**20}], "growers_mins": 58,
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
                      {"mount": "D:\\", "pct": 88, "used": 1.76e12, "total": 2e12, "active": w(48, 30), "read": w(31e6, 20e6), "write": 0,
                       "health": {"model": "WDC WD20EZRZ-00Z5HB0", "temp": 41, "life": None, "hours": 21844, "starts": 912, "written": None, "read": None}},
                      {"mount": "E:\\", "pct": 41, "used": 410e9, "total": 1e12, "active": 0, "read": 0, "write": 0},
                      {"mount": "F:\\", "pct": 0, "used": 2.6e6, "total": 3.6e9, "active": 0, "read": 0, "write": 0}],
        }

    # -= Loop forever =-
    def loop(self):
        HISTORY.save = lambda: None
        HISTORY.fake()
        while True:
            snap = self.collect()
            add_cooling(snap)
            add_app(snap)
            with STATE["lock"]:
                STATE["stats"] = snap
            HISTORY.add(snap, self.cfg)
            time.sleep(max(self.cfg["refresh_ms"], 250) / 1000)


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

# -= Snapshot to flat metric keys, same names as the UI =-
def flatten(s):
    c, g, r, n = s.get("cpu") or {}, s.get("gpu") or {}, s.get("ram") or {}, s.get("net") or {}
    out = {"cpu.load": c.get("load"), "cpu.temp": c.get("temp"), "cpu.clock": c.get("clock"), "cpu.power": c.get("power"),
           "gpu.load": g.get("load"), "gpu.temp": g.get("temp"), "gpu.clock": g.get("clock"), "gpu.power": g.get("power"),
           "gpu.hot": g.get("hotspot"), "gpu.fan": g.get("fan_pct"), "gpu.mem": g.get("mem_clock"), "gpu.enc": g.get("enc"), "gpu.dec": g.get("dec"), "cpu.cool": c.get("cool"), "gpu.cool": g.get("cool"),
           "net.down": n.get("down"), "net.up": n.get("up"),
           "ram.load": r.get("load"), "ram.used": r.get("used"), "ram.swap": r.get("swap_used"), "ram.commit": r.get("commit_used"),
           "fps": (s.get("fps") or {}).get("fps")}
    for a in ((s.get("fps") or {}).get("apps") or [])[:8]:
        if a.get("fps", 0) >= 1:
            out[f"fpsapp.{a['name']}"] = a["fps"]
    for p in n.get("ping") or []:
        out[f"ping.{p['name']}"] = p.get("ms")
    o = s.get("obs") or {}
    if o.get("status") == "on":
        out.update({"obs.render": o.get("render_ps"), "obs.encode": o.get("encode_ps"), "obs.drop": o.get("drop_ps"),
                    "obs.kbps": o.get("kbps"), "obs.cpu": o.get("cpu"), "obs.frame": o.get("frame_ms")})
    for d in s.get("disks") or []:
        k = d["mount"][:2]
        out.update({f"disk.{k}.act": d.get("active"), f"disk.{k}.read": d.get("read"),
                    f"disk.{k}.write": d.get("write"), f"disk.{k}.used": d.get("used")})
    return {k: v for k, v in out.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


class History:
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

    # -= Read history.json =-
    def load(self):
        try:
            data = json.loads(self.FILE.read_text())
        except (OSError, ValueError):
            return
        for name, t in (data.get("tiers") or {}).items():
            if name in self.tiers:
                self.tiers[name]["cur"] = t.get("cur")
                self.tiers[name]["series"] = {k: list(v) for k, v in (t.get("series") or {}).items()}
                self.tiers[name]["acc"] = {k: [avg] * min(int(cnt), 60) for k, (avg, cnt) in (t.get("acc") or {}).items()}
        self.alerts = data.get("alerts") or []
        self.days = {d: {k: [avg * n, n] for k, (avg, n) in v.items()} for d, v in (data.get("cooling") or {}).items()}
        day, hour = self.tiers["24h"], self.tiers["1h"]
        if hour["cur"] is None and day["cur"] is not None:
            hour["cur"] = day["cur"] * 6
            hour["series"] = {k: [x for x in v[-120:] for _ in range(6)] for k, v in day["series"].items()}

    SAVING = threading.Lock()

    # -= Write history.json, one save at a time =-
    def save(self):
        if not self.SAVING.acquire(blocking=False):
            return
        try:
            self.write()
        finally:
            self.SAVING.release()

    # -= Snapshot under the lock, then write through a temp file =-
    def write(self):
        with self.lock:
            data = {"tiers": {n: {"cur": t["cur"], "series": t["series"],
                                  "acc": {k: [round(sum(v) / len(v), 2), len(v)] for k, v in t["acc"].items() if v}}
                              for n, t in self.tiers.items()},
                    "alerts": self.alerts[-300:],
                    "cooling": {d: {k: [round(tot / n, 4), n] for k, (tot, n) in v.items() if n} for d, v in sorted(self.days.items())[-400:]}}
        try:
            tmp = self.FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, separators=(",", ":")))
            tmp.replace(self.FILE)
        except OSError as err:
            log(f"HISTORY SAVE FAILED: {err}")
        self.saved = time.time()

    # -= Close the bucket in progress and pad gaps =-
    def roll(self, t, b, n):
        if t["cur"] is not None and b > t["cur"]:
            done = {k: round(sum(v) / len(v), 2) for k, v in t["acc"].items() if v}
            gap = min(n, b - t["cur"] - 1)
            for k in set(t["series"]) | set(done):
                arr = t["series"].setdefault(k, [None] * n)
                arr.append(done.get(k))
                arr.extend([None] * gap)
                del arr[:-n]
                if k.startswith("fpsapp.") and not any(x is not None for x in arr):
                    del t["series"][k]
            t["acc"] = {}
        t["cur"] = b

    # -= Add one snapshot =-
    def add(self, snap, cfg, now=None):
        now = now or time.time()
        flat = flatten(snap)
        with self.lock:
            for name, (step, n) in self.TIERS.items():
                t = self.tiers[name]
                self.roll(t, int(now // step), n)
                for k, v in flat.items():
                    t["acc"].setdefault(k, []).append(v)
            self.check(snap, cfg, now)
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            for part in COOL_MIN_W:
                v = flat.get(f"{part}.cool")
                if v:
                    acc = self.days.setdefault(today, {}).setdefault(part, [0.0, 0])
                    acc[0] += v
                    acc[1] += 1
        if now - self.saved > 300:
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
                out[k] = arr[1:] + [round(sum(acc) / len(acc), 2) if acc else None]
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
        for name, value, limit, unit in tests:
            ev = self.open.get(name)
            margin = (1 if unit == "%" and name.startswith("DRIVE") else 2) if ev is not None and limit else 0
            hit = value is not None and value >= limit - margin and (limit or value)
            if hit:
                if ev is None:
                    last = next((x for x in reversed(self.alerts) if x["name"] == name), None)
                    if last and last.get("end") and now - last["end"] < 30:
                        ev = last
                        ev["end"] = None
                        self.closing.pop(name, None)
                    else:
                        ev = {"name": name, "start": now, "end": None, "peak": value, "unit": unit, "app": app}
                        log(f"ALERT START {name} {value}{unit} ({app or '-'})")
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


# --== SETTINGS ==--

EDITABLE = ["monitor", "fullscreen", "on_top", "tray", "hotkey", "profile_hotkey", "auto_profile", "auto_profile_to", "auto_profile_on", "refresh_ms", "anim_fps", "fps_ms", "smoke", "sparks", "roll_numbers", "breathe", "spring_gauges", "typewriter", "debug_log", "memory_trace", "auto_update", "update_check", "cpu_limit",
            "haze", "packet_flow", "drive_leds", "fan_spin", "grid_drift", "icons", "kind_symbols", "group_helpers", "split_services", "service_min_mb",
            "hover_card", "hover_ms", "detail_range", "graph_scale", "parsec_s", "fps_source", "fps_switch_s", "show_throttle", "show_frozen",
            "temp_warn", "temp_hot", "alerts", "lhm_url", "lhm_auto", "presentmon", "ping_hosts",
            "cpu_fan", "nic", "drives", "board_label", "ram_label", "port", "obs_url", "obs_password", "parsec_watch"]
RESTART_KEYS = {"fullscreen", "tray", "hotkey", "profile_hotkey", "presentmon", "ping_hosts", "port"}
LIMITS = {"refresh_ms": (250, 5000), "anim_fps": (0, 60), "fps_ms": (50, 2000), "cpu_limit": (0, 115), "port": (1024, 65535), "monitor": (1, 16),
          "service_min_mb": (1, 500), "hover_ms": (0, 3000), "parsec_s": (10, 600), "fps_switch_s": (0, 30), "ping_loss": (0, 100)}
CHOICES = {"detail_range": ("1m", "10m", "30m", "1h", "6h", "12h", "24h", "7d"), "fps_source": ("games", "focus"), "graph_scale": ("full", "zoom"),
           "auto_profile_to": ("minimal", "low", "light"), "auto_profile_on": ("both", "game", "throttle")}
UI_KEYS = ("refresh_ms", "anim_fps", "fps_ms", "auto_update", "smoke", "sparks", "roll_numbers", "breathe", "spring_gauges", "typewriter", "debug_log", "temp_warn", "temp_hot", "alerts",
           "haze", "packet_flow", "drive_leds", "fan_spin", "grid_drift", "icons", "kind_symbols", "hover_card", "hover_ms", "detail_range", "graph_scale", "show_throttle", "show_frozen")


# -= Coerce one value to the type of its default =-
def clean_value(key, value, default):
    if isinstance(default, bool):
        return bool(value)
    if isinstance(default, int):
        lo, hi = LIMITS.get(key, (0, 1000))
        return max(lo, min(hi, int(float(value))))
    if key in CHOICES:
        return value if value in CHOICES[key] else default
    if isinstance(default, str):
        return str(value).strip()[:200]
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
            "monitors": [{"num": m["num"], "label": f"DISPLAY {m['num']}  {m['w']}x{m['h']}" + ("  PRIMARY" if m["primary"] else "")} for m in mons]}


# -= Validate, apply live and write config.json =-
def save_settings(data):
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
    api = WINDOW_API.get("api")
    if api and ("monitor" in changed or "on_top" in changed):
        mon = pick_monitor(list_monitors(), CFG["monitor"])
        if mon and CFG["fullscreen"]:
            api.place(mon)
    return {"ok": True, "changed": sorted(changed), "restart": bool(RESTART_KEYS & set(changed))}


# --== PROFILES ==--

PROFILE_KEYS = ["refresh_ms", "anim_fps", "fps_ms", "icons", "drive_leds", "fan_spin", "packet_flow", "typewriter", "spring_gauges", "smoke", "sparks", "breathe", "grid_drift", "haze", "roll_numbers"]
PROFILES = [
    ["MINIMAL", "READINGS EVERY 2 S // NO MOTION // NO ICONS", [2000, 0, 1000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]],
    ["LOW", "READINGS EVERY 1 S // 10 FPS // DRIVE LIGHTS AND FAN ONLY", [1000, 10, 500, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]],
    ["LIGHT", "READINGS EVERY 750 MS // 15 FPS // SMOKE, SPARKS, PACKETS, GAUGES", [750, 15, 250, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0]],
    ["BALANCED", "READINGS EVERY 500 MS // 25 FPS // ALL MOTION BUT ROLLING NUMBERS", [500, 25, 125, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0]],
    ["HIGH", "READINGS EVERY 500 MS // 30 FPS // ALL MOTION", [500, 30, 100, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]],
    ["MAXIMUM", "READINGS EVERY 250 MS // 60 FPS // ALL MOTION", [250, 60, 50, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]],
]


# -= Profile values as numbers, from a config =-
def profile_values(cfg):
    return [int(cfg[k]) for k in PROFILE_KEYS]


# -= Index of the preset the config matches, or -1 for a custom mix =-
def profile_index(cfg):
    now = profile_values(cfg)
    return next((i for i, p in enumerate(PROFILES) if p[2] == now), -1)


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
        if mode != "throttle" and "game" in ((snap.get("procs") or {}).get("kinds") or {}).values():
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
            if not CFG.get("auto_update") or time.time() < due:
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
    def pick(self, release):
        tag, mine = self.number(release.get("tag_name")), self.number(self.version)
        if not tag or not mine or tag <= mine or release.get("draft") or release.get("prerelease"):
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
    watch = STATE.get("version")
    if watch:
        snap["app"] = watch.view
    if STATE.get("note"):
        snap["note"] = STATE["note"]
    if STATE.get("lhm"):
        snap["setup"] = {"lhm": STATE["lhm"].status, "skip": bool(CFG.get("pawnio_skip")), "admin": is_admin() or not IS_WIN}


# --== HTTP SERVER ==--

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


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    # -= Serve stats or files =-
    def do_GET(self):
        if self.path.startswith("/api/stats"):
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
        if self.path.startswith("/api/sensors"):
            body = json.dumps(STATE.get("sensors") or {}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/next-monitor"):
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
        if self.path.startswith("/api/quit") and self.headers.get("X-Sysmon-Quit") == "1":
            self.send_response(200)
            self.end_headers()
            threading.Thread(target=shutdown, daemon=True).start()
            return
        if not self.path.startswith(("/api/kill", "/api/settings", "/api/restart", "/api/fps-pin", "/api/parsec", "/api/log", "/api/profile", "/api/pawnio", "/api/update", "/api/elevate", "/api/uninstall")):
            self.send_error(404)
            return
        if self.headers.get("X-Sysmon-Token") != TOKEN:
            self.send_error(403)
            return
        if not self.path.startswith("/api/kill"):
            try:
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length) or b"{}")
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
                elif self.path.startswith("/api/elevate"):
                    log("ADMIN RIGHTS ASKED FOR FROM THE SCREEN")
                    result = {"ok": bool(IS_WIN and not is_admin() and elevate())}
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
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            name = json.loads(self.rfile.read(length) or b"{}").get("name")
        except ValueError:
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
        port = CFG["port"]
        if not key or origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            self.send_error(403)
            return
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        self.wfile.flush()
        self.close_connection = True
        self.connection.settimeout(10)
        sent, fps_at = None, 0
        try:
            while True:
                with STATE["lock"]:
                    snap = STATE["stats"]
                    body = json.dumps({"stats": snap}).encode() if snap is not sent and snap else None
                if body:
                    sent = snap
                    self.wfile.write(ws_frame(body))
                now = time.time()
                if now - fps_at >= CFG["fps_ms"] / 1000 and CFG["fps_ms"] < CFG["refresh_ms"]:
                    fps_at = now
                    self.wfile.write(ws_frame(json.dumps({"fps": fps_view()}).encode()))
                self.wfile.flush()
                time.sleep(0.025)
        except OSError:
            pass

    def log_message(self, *args):
        pass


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
    raise_window()
    try:
        import webview
        for win in webview.windows:
            win.evaluate_js("openSettings()")
    except Exception as err:
        log(f"SETTINGS FROM TRAY FAILED: {err}")


# -= Notification area icon =-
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
        pystray.MenuItem("Show", lambda *_: raise_window(), default=True),
        pystray.MenuItem("Next monitor", lambda *_: api.next_monitor()),
        pystray.MenuItem("Settings", lambda *_: open_settings()),
        pystray.MenuItem("Quit", quit_app),
    )
    icon = pystray.Icon("MerrickBroSysmon", Image.open(ICON_PATH), TITLE, menu)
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


# -= Global hotkeys: one cycles monitors, one cycles profiles =-
def hotkey_loop(api, win, move, profile):
    if not IS_WIN:
        return

    def moved():
        where = api.next_monitor()
        log(f"HOTKEY MOVED TO {where}")
        if where:
            win.evaluate_js(f"toast({json.dumps(where)}, {json.dumps(move.upper() + ' AGAIN FOR THE NEXT ONE')})")

    binds = []
    for combo, action in ((move, moved), (profile, cycle_profile)):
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

    def on_shown():
        threading.Thread(target=hotkey_loop, args=(api, win, cfg.get("hotkey"), cfg.get("profile_hotkey")), daemon=True).start()
        if IS_WIN and cfg.get("tray", True):
            threading.Thread(target=tray_loop, args=(api,), daemon=True).start()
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

CFG = load_config()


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
    if not args.demo:
        STATE["lhm"] = LhmHost(CFG["lhm_url"])
        STATE["lhm"].start()
    STATE["version"] = VersionWatch()
    if not args.demo:
        STATE["version"].start()
    if FROZEN and not args.demo:
        Updater().start()
        log(f"AUTO UPDATE {'ON' if CFG.get('auto_update') else 'OFF'}")
    collector = DemoCollector(CFG) if args.demo else Collector(CFG)
    STATE["demo"] = args.demo
    threading.Thread(target=collector.loop, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", CFG["port"]), Handler)
    server.handle_error = lambda req, addr: None if isinstance(sys.exc_info()[1], ConnectionError) else log(f"HTTP ERROR: {traceback.format_exc().rstrip()}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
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


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        log("CRASH: " + traceback.format_exc().replace("\n", " | "))
        raise
