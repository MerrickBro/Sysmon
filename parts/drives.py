import base64
import ctypes
import json
import mmap
import os
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path

from parts.core import DATA_DIR, log
from parts.network import EVENT_TRACE_LOGFILEW, EVENT_TRACE_PROPERTIES, GUID

# --== VARIABLES ==--

IS_WIN = os.name == "nt"
MB = 1048576
TEST_MB = 1024
CHUNK = 8 * MB
ROOM = 2 * 1024 * MB
TEST_FILE = "sysmon-speed-test.tmp"
RESULTS = DATA_DIR / "drivetest.json"
HEALTH_EVERY = 1800
SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$out = @(Get-PhysicalDisk | ForEach-Object {
  $r = $_ | Get-StorageReliabilityCounter
  [pscustomobject]@{ n = "$($_.DeviceId)"; h = "$($_.HealthStatus)"; m = "$($_.FriendlyName)"; w = $r.Wear;
    re = $r.ReadErrorsUncorrected; we = $r.WriteErrorsUncorrected; rt = $r.ReadErrorsTotal; wt = $r.WriteErrorsTotal }
})
ConvertTo-Json -InputObject $out -Compress
"""
HEALTH_NAMES = {"0": "HEALTHY", "1": "WARNING", "2": "UNHEALTHY", "5": "UNKNOWN", "HEALTHY": "HEALTHY", "WARNING": "WARNING", "UNHEALTHY": "UNHEALTHY"}
DEMO = {"health": {"0": {"h": "HEALTHY", "re": 0, "we": 0, "w": 8}, "1": {"h": "HEALTHY", "re": 0, "we": 0, "w": None}},
        "tests": {}, "busy": None}


# --== HEALTH ==--

# -= Number to int, or None =-
def num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# -= Rows of the PowerShell answer by disk number =-
def parse_health(text):
    text = (text or "").strip().lstrip("\ufeff")
    if "[" not in text and "{" not in text:
        return {}
    try:
        rows = json.loads(text[min(i for i in (text.find("["), text.find("{")) if i >= 0):])
    except ValueError:
        return {}
    rows = rows if isinstance(rows, list) else [rows]
    out = {}
    for r in rows:
        if not isinstance(r, dict) or r.get("n") in (None, ""):
            continue
        out[str(r["n"])] = {"h": HEALTH_NAMES.get(str(r.get("h", "")).upper(), "UNKNOWN"), "re": num(r.get("re")), "we": num(r.get("we")),
                            "w": num(r.get("w")), "m": str(r.get("m") or "")}
    return out


# -= GOOD, CAUTION or BAD with the reason, like a drive health tool would say it =-
def verdict(win, life):
    win = win or {}
    errors = (win.get("re") or 0) + (win.get("we") or 0)
    if life is None and win.get("w") is not None:
        life = max(0, 100 - win["w"])
    if win.get("h") == "UNHEALTHY":
        return "BAD", "hot", life
    if win.get("h") == "WARNING" or errors or (life is not None and life < 10):
        return "CAUTION", "warn", life
    if win.get("h") == "HEALTHY" or life is not None:
        return "GOOD", "ok", life
    return "UNKNOWN", "", life


class Health:
    def __init__(self):
        self.disks, self.at, self.busy, self.error = {}, 0, False, None

    # -= Read again in the background when the last read is old =-
    def refresh(self, demo=False):
        if demo or not IS_WIN or self.busy or time.time() - self.at < HEALTH_EVERY:
            return
        self.busy = True
        threading.Thread(target=self.read, daemon=True).start()

    # -= Ask Windows for health and error counts of every physical disk =-
    def read(self):
        try:
            shell = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
            code = base64.b64encode(SCRIPT.encode("utf-16-le")).decode()
            done = subprocess.run([shell if os.path.exists(shell) else "powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
                                  capture_output=True, timeout=60, creationflags=0x08000000)
            self.disks = parse_health(done.stdout.decode("utf-8", "replace"))
            self.error = None if self.disks else "NO ANSWER FROM WINDOWS"
            log(f"DRIVE HEALTH // " + ", ".join(f"DISK {k} {v['h']} errors {v['re']}/{v['we']} wear {v['w']}" for k, v in self.disks.items()))
        except Exception as err:
            self.error = "COULD NOT READ DRIVE HEALTH"
            log(f"DRIVE HEALTH FAILED: {err!r}")
        finally:
            self.at, self.busy = time.time(), False

    # -= Health of one physical disk =-
    def get(self, number, demo=False):
        src = DEMO["health"] if demo else self.disks
        return src.get(str(number)) if number is not None else None


# --== SPEED TEST ==--

# -= Folder on this drive the test may write to =-
def test_folder(letter):
    data = str(DATA_DIR)
    if data[:2].upper() == letter.upper():
        return Path(data)
    return Path(f"{letter}\\") if IS_WIN else Path(data)


# -= Unbuffered Windows file handle, so the drive is measured and not the memory cache =-
def raw_open(path, write):
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    flags = 0x20000000 | (0x80000000 if write else 0x08000000)
    h = k32.CreateFileW(str(path), 0x40000000 if write else 0x80000000, 0, None, 2 if write else 3, 0x80 | flags, None)
    if h in (None, ctypes.c_void_p(-1).value):
        err = k32.GetLastError()
        raise (PermissionError if err == 5 else OSError)(err, f"CANNOT OPEN {path}")
    return h


# -= Write then read the whole file, MB/s for each =-
def run_test(path, mb):
    buf = mmap.mmap(-1, CHUNK)
    buf.write(random.randbytes(CHUNK) if hasattr(random, "randbytes") else os.urandom(CHUNK))
    chunks = max(1, mb * MB // CHUNK)
    if IS_WIN:
        k32 = ctypes.windll.kernel32
        k32.WriteFile.argtypes = k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        addr = ctypes.addressof(ctypes.c_char.from_buffer(buf))
        done = ctypes.c_uint32(0)
        h = raw_open(path, True)
        start = time.perf_counter()
        try:
            for _ in range(chunks):
                if not k32.WriteFile(h, addr, CHUNK, ctypes.byref(done), None) or done.value != CHUNK:
                    raise OSError("WRITE STOPPED")
        finally:
            k32.CloseHandle(h)
        wrote = time.perf_counter() - start
        h = raw_open(path, False)
        start = time.perf_counter()
        try:
            for _ in range(chunks):
                if not k32.ReadFile(h, addr, CHUNK, ctypes.byref(done), None) or done.value != CHUNK:
                    raise OSError("READ STOPPED")
        finally:
            k32.CloseHandle(h)
        read = time.perf_counter() - start
    else:
        start = time.perf_counter()
        with open(path, "wb", buffering=0) as f:
            for _ in range(chunks):
                f.write(buf)
            os.fsync(f.fileno())
        wrote = time.perf_counter() - start
        start = time.perf_counter()
        with open(path, "rb", buffering=0) as f:
            while f.readinto(buf):
                pass
        read = time.perf_counter() - start
    buf.close()
    size = chunks * CHUNK / MB
    return round(size / max(read, 1e-6)), round(size / max(wrote, 1e-6))


class SpeedTest:
    def __init__(self):
        self.busy, self.results, self.error = None, {}, {}
        try:
            self.results = json.loads(RESULTS.read_text())
        except (OSError, ValueError):
            self.results = {}

    # -= Start a test on one drive in the background =-
    def start(self, letter, demo=False, mb=TEST_MB, folder=None):
        letter = letter.upper()[:2]
        if len(letter) != 2 or not letter[0].isalpha() or letter[1] != ":":
            return {"ok": False, "error": "NO SUCH DRIVE"}
        if self.busy or (demo and DEMO["busy"]):
            return {"ok": False, "error": f"TESTING {self.busy or DEMO['busy']}"}
        if demo:
            DEMO["busy"] = letter
            threading.Timer(3, lambda: (DEMO["tests"].__setitem__(letter, {"read": 512, "write": 468, "at": time.time(), "mb": mb}), DEMO.__setitem__("busy", None))).start()
            return {"ok": True}
        where = Path(folder) if folder else test_folder(letter)
        try:
            free = shutil.disk_usage(where).free
        except OSError:
            return {"ok": False, "error": f"CANNOT REACH {letter}"}
        if free < mb * MB + ROOM:
            return {"ok": False, "error": f"NEEDS {(mb * MB + ROOM) / 1024 / MB:.0f} GB FREE ON {letter}"}
        self.busy, self.error[letter] = letter, None
        threading.Thread(target=self.go, args=(letter, where / TEST_FILE, mb), daemon=True).start()
        return {"ok": True}

    # -= Test thread: measure, keep the result, always remove the file =-
    def go(self, letter, path, mb):
        try:
            read, write = run_test(path, mb)
            self.results[letter] = {"read": read, "write": write, "at": time.time(), "mb": mb}
            log(f"SPEED TEST {letter} read {read} MB/s write {write} MB/s ({mb} MB at {path.parent})")
            try:
                RESULTS.write_text(json.dumps(self.results))
            except OSError:
                pass
        except Exception as err:
            self.error[letter] = "NO WRITE ACCESS" if isinstance(err, PermissionError) or getattr(err, "errno", 0) in (5, 13) else "TEST FAILED"
            log(f"SPEED TEST {letter} FAILED: {err!r}")
        finally:
            try:
                path.unlink()
            except OSError:
                pass
            self.busy = None

    # -= Last result and state for one drive =-
    def view(self, letter, demo=False):
        letter = letter.upper()[:2]
        if demo:
            return {"busy": DEMO["busy"] == letter, "last": DEMO["tests"].get(letter), "error": None}
        return {"busy": self.busy == letter, "last": self.results.get(letter), "error": self.error.get(letter)}


# --== FILES ==--

# -= Volume device name to drive letter, such as \Device\HarddiskVolume3 to C: =-
def volume_letters():
    out = {}
    if not IS_WIN:
        return out
    k32 = ctypes.windll.kernel32
    buf = ctypes.create_unicode_buffer(512)
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if k32.QueryDosDeviceW(f"{c}:", buf, 512):
            out[buf.value.lower()] = f"{c}:"
    return out


# -= Kernel path to a drive path, and its drive =-
def dos_path(path, volumes):
    low = path.lower()
    for dev, letter in volumes.items():
        if low.startswith(dev + "\\"):
            return letter, letter + path[len(dev):]
    if len(path) > 1 and path[1] == ":":
        return path[:2].upper(), path
    return None, path


class FileWatch:
    SESSION = "SysmonFiles"
    PROVIDER = (0xEDD08927, 0x9CC4, 0x4E65, (0xB9, 0x70, 0xC2, 0x56, 0x0F, 0xB5, 0xC2, 0x89))
    KEYWORDS = 0x10 | 0x80 | 0x100 | 0x200
    IDLE = 15
    KEEP = 4000

    def __init__(self):
        self.status, self.lock, self.wanted, self.handle = "off", threading.Lock(), 0, None
        self.names, self.acc, self.rates, self.at = {}, {}, {}, time.time()
        self.volumes = {}

    # -= The page wants the list; starts the trace, which stops itself when nobody asks =-
    def want(self, admin):
        self.wanted = time.time()
        if not IS_WIN:
            return
        if not admin:
            self.status = "admin"
            return
        if self.status in ("off", "exited", "stopped"):
            self.status = "starting"
            self.volumes = volume_letters()
            threading.Thread(target=self.run, daemon=True).start()
            threading.Thread(target=self.idle, daemon=True).start()

    # -= Trace properties with the session name appended =-
    def props(self):
        size = ctypes.sizeof(EVENT_TRACE_PROPERTIES) + 2 * (len(self.SESSION) + 1)
        buf = ctypes.create_string_buffer(size)
        p = ctypes.cast(buf, ctypes.POINTER(EVENT_TRACE_PROPERTIES)).contents
        p.BufferSize, p.Flags, p.ClientContext, p.LogFileMode, p.FlushTimer = size, 0x00020000, 1, 0x00000100, 1
        p.LoggerNameOffset = ctypes.sizeof(EVENT_TRACE_PROPERTIES)
        return buf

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
                log(f"FILE TRACE FAILED TO START ({err})")
                return
            self.handle = handle.value
            d1, d2, d3, d4 = self.PROVIDER
            guid = GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))
            err = adv.EnableTraceEx2(handle.value, ctypes.byref(guid), 1, 5, self.KEYWORDS, 0, 0, None)
            if err:
                self.status = "error"
                log(f"FILE TRACE ENABLE FAILED ({err})")
                self.stop()
                return
            self.callback = ctypes.WINFUNCTYPE(None, ctypes.c_void_p)(self.on_event)
            lf = EVENT_TRACE_LOGFILEW()
            lf.LoggerName = self.SESSION
            lf.ProcessTraceMode = 0x00000100 | 0x10000000
            lf.EventRecordCallback = ctypes.cast(self.callback, ctypes.c_void_p)
            trace = adv.OpenTraceW(ctypes.byref(lf))
            if trace == 0xFFFFFFFFFFFFFFFF:
                self.status = "error"
                log("FILE TRACE OPEN FAILED")
                self.stop()
                return
            self.status = "on"
            log("FILE TRACE ON")
            adv.ProcessTrace(ctypes.byref(ctypes.c_ulonglong(trace)), 1, None, None)
            if self.status == "on":
                self.status = "exited"
        except Exception as err:
            self.status = "error"
            log(f"FILE TRACE ERROR: {err!r}")

    # -= Stop the trace once the pop-out has not asked for a while =-
    def idle(self):
        while self.status in ("starting", "on"):
            time.sleep(2)
            if time.time() - self.wanted > self.IDLE:
                self.stop()
                log("FILE TRACE OFF")
                return

    # -= End the session =-
    def stop(self):
        if IS_WIN:
            self.status = "stopped"
            ctypes.windll.advapi32.ControlTraceW(0, self.SESSION, self.props(), 1)
        with self.lock:
            self.names, self.acc = {}, {}

    # -= Name events fill the file map, read and write events count bytes =-
    def on_event(self, rec):
        try:
            eid = ctypes.c_ushort.from_address(rec + 40).value
            data = ctypes.c_void_p.from_address(rec + 96).value
            if not data:
                return
            if eid in (15, 16):
                obj, key = ctypes.c_void_p.from_address(data + 16).value, ctypes.c_void_p.from_address(data + 24).value
                size, pid = ctypes.c_uint32.from_address(data + 36).value, ctypes.c_uint32.from_address(rec + 12).value
                with self.lock:
                    slot = self.acc.setdefault((pid, obj, key), [0, 0])
                    slot[eid - 15] += size
            elif eid == 12:
                obj = ctypes.c_void_p.from_address(data + 8).value
                self.remember(obj, ctypes.wstring_at(data + 32))
            elif eid == 10:
                key = ctypes.c_void_p.from_address(data).value
                self.remember(key, ctypes.wstring_at(data + 8))
        except Exception:
            pass

    # -= Keep a file name for a file object or file key =-
    def remember(self, ref, name):
        if not ref or not name:
            return
        with self.lock:
            if len(self.names) > self.KEEP:
                self.names.clear()
            self.names[ref] = name

    # -= Busiest files on one drive: program, file, read and write per second =-
    def read(self, letter, prog_names):
        now = time.time()
        with self.lock:
            acc, self.acc, names = self.acc, {}, dict(self.names)
        dt = max(0.5, now - self.at)
        self.at = now
        totals = {}
        for (pid, obj, key), (rd, wr) in acc.items():
            raw = names.get(obj) or names.get(key)
            drive, path = dos_path(raw, self.volumes) if raw else (None, "")
            if raw and drive != letter:
                continue
            row = totals.setdefault((prog_names.get(pid) or ("SYSTEM" if pid in (0, 4) else f"PID {pid}"), path or "?"), [0.0, 0.0])
            row[0] += rd / dt
            row[1] += wr / dt
        for k in list(self.rates):
            old = self.rates[k]
            new = totals.get(k, [0.0, 0.0])
            self.rates[k] = [old[0] * 0.5 + new[0] * 0.5, old[1] * 0.5 + new[1] * 0.5, now if any(new) else old[2]]
        for k, (rd, wr) in totals.items():
            if k not in self.rates:
                self.rates[k] = [rd, wr, now]
        self.rates = {k: v for k, v in self.rates.items() if now - v[2] < 20}
        rows = sorted(self.rates.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:25]
        return [{"name": n, "file": f, "read": round(r), "write": round(w)} for (n, f), (r, w, _) in rows]


# --== DEMO FILES ==--

DEMO_FILES = [("game.exe", "\\Games\\Game\\Data\\pak03.pak", 22e6, 0), ("MsMpEng.exe", "\\Windows\\System32\\windows.storage.dll", 1.4e6, 0),
              ("chrome.exe", "\\Users\\Me\\AppData\\Local\\Google\\Chrome\\User Data\\Default\\Cache\\data_3", 6.4e5, 1.1e6),
              ("SearchIndexer.exe", "\\ProgramData\\Microsoft\\Search\\Data\\Windows.edb", 9.6e4, 4e4)]


# -= Fake busiest files for demo mode =-
def demo_files(letter):
    return [{"name": n, "file": letter + f, "read": round(r * random.uniform(0.6, 1.2)), "write": round(w * random.uniform(0.6, 1.2))} for n, f, r, w in DEMO_FILES]
