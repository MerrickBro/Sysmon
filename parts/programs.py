import ctypes
import os
import re
import struct
import threading
import time
import zlib
from collections import deque

import psutil

from parts import bloat
from parts import services
from parts.core import CFG, IS_WIN, UI_DIR, log

# -= Quit Sysmon; monitor.py points QUIT at its shutdown =-
QUIT = [lambda why: None]


def shutdown(why="QUIT REQUESTED"):
    QUIT[0](why)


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

# -= Top programs (80, or all with cap None), then up to 60 service rows =-
def top_rows(ranked, cap=80):
    return [kv for kv in ranked if not kv[0].startswith("svc:")][:cap] + [kv for kv in ranked if kv[0].startswith("svc:")][:60]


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


# --== EFFICIENCY MODE AND PRIORITY ==--

class _Throttle(ctypes.Structure):
    _fields_ = [("version", ctypes.c_ulong), ("control", ctypes.c_ulong), ("state", ctypes.c_ulong)]


class Modes:
    KINDS = ("eco", "low", "normal")

    def __init__(self):
        self.lock = threading.Lock()
        self.modes = {}
        self.done = {}

    # -= Turn Windows efficiency mode on or off for one process =-
    @staticmethod
    def throttle(pid, on):
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.OpenProcess(0x0200, False, pid)
        if not handle:
            return False
        state = _Throttle(1, 1 if on else 0, 1 if on else 0)
        try:
            return bool(k32.SetProcessInformation(handle, 4, ctypes.byref(state), ctypes.sizeof(state)))
        finally:
            k32.CloseHandle(handle)

    # -= Put one process into a mode =-
    def apply(self, pid, mode):
        proc = psutil.Process(pid)
        if IS_WIN:
            prio = {"eco": psutil.IDLE_PRIORITY_CLASS, "low": psutil.BELOW_NORMAL_PRIORITY_CLASS}.get(mode, psutil.NORMAL_PRIORITY_CLASS)
            proc.nice(prio)
            self.throttle(pid, mode == "eco")
        else:
            proc.nice({"eco": 19, "low": 10}.get(mode, 0))

    # -= Set a program's mode from the right-click menu =-
    def set(self, watch, name, mode):
        if mode not in self.KINDS or not name:
            return {"ok": False, "error": "UNKNOWN MODE"}
        if name.lower() in ProcWatch.PROTECTED or name.startswith("svc:") or name == ProcTable.SELF:
            return {"ok": False, "error": "WINDOWS NEEDS THIS ONE AS IT IS"}
        with self.lock:
            if mode == "normal":
                self.modes.pop(name, None)
            else:
                self.modes[name] = mode
            self.done.pop(name, None)
        if watch is None:
            return {"ok": True, "mode": mode, "count": 0}
        changed, denied = 0, 0
        for pid in watch.pids.get(name, []):
            try:
                self.apply(pid, mode)
                changed += 1
            except psutil.NoSuchProcess:
                pass
            except (psutil.AccessDenied, OSError):
                denied += 1
        with self.lock:
            if mode != "normal":
                self.done[name] = set(watch.pids.get(name, []))
        log(f"MODE {name} -> {mode.upper()}: {changed} changed, {denied} denied")
        if not changed:
            return {"ok": False, "error": "ACCESS DENIED" if denied else "NOT RUNNING"}
        return {"ok": True, "mode": mode, "count": changed, "denied": denied}

    # -= Put new processes of a moded program into its mode; returns name -> mode =-
    def keep(self, pids):
        with self.lock:
            todo = dict(self.modes)
        for name, mode in todo.items():
            seen = self.done.setdefault(name, set())
            for pid in pids.get(name, []):
                if pid in seen:
                    continue
                seen.add(pid)
                try:
                    self.apply(pid, mode)
                except (psutil.Error, OSError):
                    pass
            alive = set(pids.get(name, []))
            self.done[name] = seen & alive
        return todo

    # -= Current modes, for demo mode =-
    def view(self):
        with self.lock:
            return dict(self.modes)


MODES = Modes()


class ProcWatch:
    SKIP = {"system idle process", "system", "registry", "memory compression", ""}
    PROTECTED = {"csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "smss.exe",
                 "svchost.exe", "dwm.exe", "fontdrvhost.exe", "lsaiso.exe", "sihost.exe", "ctfmon.exe"}

    def __init__(self, window=3):
        self.window = window
        self.samples = deque()
        self.pids = {}
        self.last = {}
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
        self.last = totals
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
                "all": [{"name": n, "bytes": b, "delta": deltas.get(n, 0), "count": len(self.pids.get(n, []))} for n, b in top_rows(full, None)],
                "growers": self.growth.read(cur, now), "growers_mins": self.growth.mins(now),
                "suspended": frozen, "bloat": {**bloat.view(cur), "svc": services.view(table.rows)}, "modes": MODES.keep(self.pids)}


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
