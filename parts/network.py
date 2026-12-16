import ctypes
import socket
import threading
import time
from collections import deque

import psutil

from parts.core import IS_WIN, log
from parts.hardware import is_admin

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
                    fails = 0 if ms is not None else (self.results.get(host) or {}).get("fails", 0) + 1
                    self.results[host] = {"addr": addr, "ms": ms, "loss": lost * 100 / len(seen), "sent": len(seen), "fails": fails}
            time.sleep(1)

    # -= Latest results =-
    def read(self):
        return [{"name": "ROUTER" if h == "gateway" else h, **self.results[h]} for h in self.hosts if h in self.results]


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
