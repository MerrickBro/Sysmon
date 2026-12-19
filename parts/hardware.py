import ctypes
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from pathlib import Path
from xml.etree import ElementTree

import psutil

from parts.core import APP_DIR, CFG, DATA_DIR, FROZEN, IS_WIN, log, num

# --== LIBREHARDWAREMONITOR ==--

LHM_SEEN = [0.0]
LHM_MISS = [0.0, None, False]
LHM_RETRY_S = 3


# -= Fetch LHM tree, noting when it last answered; with wait_out, a miss is retried in the background so the caller never waits on it twice =-
def fetch_lhm(url, wait_out=False):
    if wait_out and LHM_MISS[1] == url and LHM_MISS[0]:
        if time.time() >= LHM_MISS[0] and not LHM_MISS[2]:
            LHM_MISS[2] = True
            threading.Thread(target=lhm_retry, args=(url,), daemon=True).start()
        return None
    try:
        with urllib.request.urlopen(url, timeout=0.8) as resp:
            tree = json.loads(resp.read().decode("utf-8", "replace"))
        LHM_SEEN[0] = time.time()
        LHM_MISS[0] = 0.0
        return tree
    except Exception:
        LHM_MISS[:2] = [time.time() + LHM_RETRY_S, url]
        return None


# -= One background try at a sensor program that did not answer =-
def lhm_retry(url):
    try:
        fetch_lhm(url)
    finally:
        LHM_MISS[2] = False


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
    WATCH = ("started", "not needed")
    HANG, GRACE, TRIES, SPAN = 30, 60, 3, 600

    def __init__(self, url, roots=None):
        self.url, self.proc, self.status, self.busy = url, None, "idle", False
        self.roots = roots or (APP_DIR / "tools", DATA_DIR / "tools", DATA_DIR)
        self.since, self.tries = time.time(), []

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
        threading.Thread(target=self.keep, daemon=True).start()

    # -= Start it, then bring it back whenever it crashes or stops answering =-
    def keep(self):
        self.run()
        if not IS_WIN or not CFG.get("lhm_auto") or self.port() is None:
            return
        while True:
            time.sleep(5)
            why = self.check(time.time())
            if why:
                self.restart(why)

    # -= Why LHM needs a restart now, or None =-
    def check(self, now):
        if self.busy:
            return None
        if self.status == "gave up" and LHM_SEEN[0] > self.since:
            self.status, self.tries = "not needed", []
            if self.proc is not None and self.proc.poll() is not None:
                self.proc = None
            log("LHM: answering again")
        if self.status not in self.WATCH:
            return None
        quiet = now - max(LHM_SEEN[0], self.since)
        if self.proc is not None and self.proc.poll() is not None:
            why = f"exited with code {self.proc.poll()}"
        elif quiet >= self.HANG and now - self.since >= self.GRACE:
            why = f"no answer for {quiet:.0f} s"
        else:
            return None
        self.tries = [t for t in self.tries if now - t < self.SPAN]
        if len(self.tries) >= self.TRIES:
            self.status = "gave up"
            log(f"LHM: {why}, but it was restarted {self.TRIES} times in {self.SPAN // 60} minutes; waiting for it to answer on its own")
            return None
        self.tries.append(now)
        return why

    # -= Close our copy if it hangs, then start again =-
    def restart(self, why):
        log(f"LHM: {why}, restarting it")
        proc = self.proc
        self.stop()
        if proc:
            try:
                proc.wait(5)
            except (OSError, subprocess.SubprocessError):
                pass
        self.run()

    def run(self):
        self.since = time.time()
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
    return str(windowed if windowed.exists() else exe), [str(script or APP_DIR / "monitor.py")] + argv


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


# -= One temperature per core, in core order, when the CPU reports them (Intel does, most Ryzen chips do not) =-
def core_temps(sensors):
    found = {}
    for s in sensors:
        if not s["group"].lower().startswith("temp") or s["value"] is None:
            continue
        hit = re.fullmatch(r"(?:cpu )?(?:p-|e-)?core #(\d+)", str(s["name"]).strip(), re.I)
        if hit:
            found[int(hit.group(1))] = round(s["value"], 1)
    return [found[k] for k in sorted(found)]


# -= Every fan LHM reports: name, RPM and its control percent when one shares its number =-
def all_fans(hw):
    out = []
    for h in hw:
        fans = [s for s in h["sensors"] if s["group"].lower().startswith("fan") and s["value"] is not None]
        ctrl = [s for s in h["sensors"] if s["group"].lower().startswith("control") and s["value"] is not None]
        for f in fans:
            num_of = lambda s: (re.findall(r"\d+", str(s["name"])) or [""])[-1]
            hit = next((c for c in ctrl if num_of(c) == num_of(f)), None)
            pct = hit["value"] if hit else None
            name = str(f["name"]).strip()
            if h["kind"] == "gpu" and "gpu" not in name.lower():
                name = f"GPU {name}"
            out.append({"name": name, "rpm": round(f["value"]), "pct": None if pct is None else round(pct), "ctl": (hit.get("id") or None) if hit else None})
    return out[:12]


# -= Name of the sensor pick would use, upper case =-
def pick_name(sensors, group, *names, agg=None):
    pool = [s for s in sensors if s["group"].lower().startswith(group.lower()) and s["value"] is not None]
    if agg:
        hits = [s for s in pool if re.search(agg, s["name"], re.I)]
        return f"{len(hits)} CORES, FASTEST" if hits else None
    for pattern in names:
        for s in pool:
            if re.search(pattern, s["name"], re.I):
                return str(s["name"]).upper()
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


# --== DRIVE FILL ==--

# -= When a filling drive runs out of space at its rate over the last hours =-
class DriveFill:
    STEP, SPAN, MIN_SPAN, HORIZON = 60, 6 * 3600, 3600, 14 * 86400

    def __init__(self):
        self.seen = {}

    # -= Least-squares bytes per second, or None =-
    @staticmethod
    def slope(points):
        n = len(points)
        if n < 3:
            return None
        mt = sum(t for t, _ in points) / n
        mu = sum(u for _, u in points) / n
        den = sum((t - mt) ** 2 for t, _ in points)
        return sum((t - mt) * (u - mu) for t, u in points) / den if den else None

    # -= Seconds until full for one drive, or None =-
    def eta(self, key, used, total, now):
        pts = self.seen.setdefault(key, deque())
        if not pts or now - pts[-1][0] >= self.STEP:
            pts.append((now, used))
        while pts and now - pts[0][0] > self.SPAN:
            pts.popleft()
        if not total or now - pts[0][0] < self.MIN_SPAN:
            return None
        grew = pts[-1][1] - pts[0][1]
        rate = self.slope(pts)
        if not rate or rate <= 0 or grew < max(1 << 30, total * 0.002):
            return None
        left = (total - used) / rate
        return round(left) if left <= self.HORIZON else None

    # -= Add full_in (seconds) to each drive in a storage list =-
    def mark(self, disks, now=None):
        now = now or time.time()
        for d in disks:
            d["full_in"] = self.eta(d["mount"][:2].upper(), d.get("used") or 0, d.get("total") or 0, now)
        return disks


# --== DISK ACTIVITY (PDH) ==--

class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("pad", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]


class DiskActivity:
    FMT = 0x00000200 | 0x00008000

    STUCK = 8

    def __init__(self):
        self.query = None
        self.drives = {}
        self.same = {}
        self.pdh = None
        if IS_WIN:
            self.pdh = ctypes.windll.pdh
            self.pdh.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            self.pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
            self.pdh.PdhGetFormattedCounterValue.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(PDH_FMT_COUNTERVALUE)]
            self.open()

    # -= Open a new, empty query =-
    def open(self):
        handle = ctypes.c_void_p()
        self.query = handle if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(handle)) == 0 else None
        self.drives, self.same = {}, {}

    # -= Throw the query away and start over, after a failed collect or numbers that stopped moving =-
    def reset(self, why):
        log(f"DRIVE ACTIVITY RESTARTED: {why}")
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
        self.open()
        self.cache = {}
        return {}

    # -= True when a busy drive has given the very same numbers too many times in a row =-
    def stuck(self, letter, row):
        key = (row["active"], row["read"], row["write"])
        last, count = self.same.get(letter, (None, 0))
        count = count + 1 if key == last and ((row["read"] or 0) > 0 or (row["write"] or 0) > 0) else 0
        self.same[letter] = (key, count)
        return count >= self.STUCK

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
        failed = self.pdh.PdhCollectQueryData(self.query)
        if fresh:
            self.cache = {}
            return {}
        if failed:
            return self.reset(f"COLLECT FAILED 0x{failed & 0xFFFFFFFF:08X}")
        out = {}
        for letter in letters:
            c = self.drives.get(letter, {})
            idle = self.value(c["idle"]) if "idle" in c else None
            out[letter] = {
                "active": None if idle is None else max(0.0, min(100.0, 100.0 - idle)),
                "read": self.value(c["read"]) if "read" in c else None,
                "write": self.value(c["write"]) if "write" in c else None,
            }
        frozen = [l for l in letters if self.stuck(l, out[l])]
        if frozen:
            return self.reset(f"{', '.join(frozen)} GAVE THE SAME NUMBERS {self.STUCK} TIMES")
        self.cache = out
        return out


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
        allocations = self.array(self.mem)
        self.processMiB = sum(v for _, v in allocations) / 1048576 if allocations else None
        for inst, val in allocations:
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
