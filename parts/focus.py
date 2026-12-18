import ctypes
import os
import time

import psutil

# --== FOCUS WATCH ==--

IS_WIN = os.name == "nt"
MB = 1048576


# -= Pid of the program whose window is in front =-
def front_pid():
    if not IS_WIN:
        return 0
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


# -= Sysmon and everything it started =-
def own_pids():
    try:
        me = psutil.Process()
        return {me.pid} | {p.pid for p in me.children(recursive=True)}
    except psutil.Error:
        return {os.getpid()}


# -= Pages Windows reads back from disk per second, from its own counter =-
class PagesIn:
    def __init__(self):
        self.query, self.counter, self.pdh = None, ctypes.c_void_p(), None
        if not IS_WIN:
            return
        try:
            self.pdh = ctypes.windll.pdh
            self.pdh.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            self.pdh.PdhGetFormattedCounterValue.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
            handle = ctypes.c_void_p()
            if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(handle)) == 0 and self.pdh.PdhAddEnglishCounterW(handle, "\\Memory\\Pages Input/sec", None, ctypes.byref(self.counter)) == 0:
                self.query = handle
        except (OSError, AttributeError):
            self.query = None

    # -= Start the measuring window =-
    def mark(self):
        if self.query:
            self.pdh.PdhCollectQueryData(self.query)

    # -= Average pages per second since mark, or None =-
    def rate(self):
        if not self.query or self.pdh.PdhCollectQueryData(self.query) != 0:
            return None
        val = (ctypes.c_ulonglong * 2)()
        if self.pdh.PdhGetFormattedCounterValue(self.counter, 0x200, None, ctypes.byref(val)) != 0:
            return None
        return ctypes.cast(ctypes.byref(val, 8), ctypes.POINTER(ctypes.c_double)).contents.value


# -= Bytes read and page faults of every program right now =-
def sample():
    procs = {}
    for p in psutil.process_iter(["pid", "name"]):
        try:
            io, mem = p.io_counters(), p.memory_info()
            procs[p.info["pid"]] = (p.info["name"] or "?", io.read_bytes, getattr(mem, "num_page_faults", 0))
        except (psutil.Error, OSError, AttributeError):
            continue
    try:
        disk = psutil.disk_io_counters().read_bytes
    except (AttributeError, OSError, RuntimeError):
        disk = 0
    return {"procs": procs, "disk": disk}


# -= One log line from two samples taken around the click =-
def report(a, b, own, pages, secs):
    read, faults, mine, others = 0, 0, {}, {}
    for pid, (name, rd, pf) in b["procs"].items():
        if pid not in a["procs"]:
            continue
        d_read, d_faults = max(0, rd - a["procs"][pid][1]), max(0, pf - a["procs"][pid][2])
        short = name.lower().removesuffix(".exe")
        if pid in own:
            read, faults = read + d_read, faults + d_faults
            mine[short] = mine.get(short, 0) + d_faults
        else:
            others[short] = others.get(short, 0) + d_read
    top = sorted(others.items(), key=lambda x: -x[1])[:3]
    paged = "NOT MEASURED" if pages is None else f"{pages * secs * 4096 / MB:.0f} MB"
    return (f"FOCUS {secs:.0f} S AFTER THE CLICK // SYSMON READ {read / MB:.1f} MB, {faults} PAGE FAULTS ("
            + ", ".join(f"{k} {v}" for k, v in sorted(mine.items(), key=lambda x: -x[1])) + f") // PC PAGED IN {paged} // "
            f"ALL DISK READS {max(0, b['disk'] - a['disk']) / MB:.0f} MB // OTHER READERS "
            + (", ".join(f"{k} {v / MB:.1f} MB" for k, v in top if v) or "NONE"))


class FocusWatch:
    WAIT, GAP, STEP = 8.0, 60, 0.3

    def __init__(self, log, front=front_pid, own=own_pids, take=sample, pages=None, sleep=time.sleep, clock=time.time):
        self.log, self.front, self.own, self.take, self.sleep, self.clock = log, front, own, take, sleep, clock
        self.pages, self.mine, self.last, self.owned, self.owned_at = pages, True, -1e9, set(), -1e9

    # -= Our own pids, looked up again every 30 s =-
    def pids(self):
        if self.clock() - self.owned_at >= 30:
            self.owned, self.owned_at = self.own(), self.clock()
        return self.owned

    # -= One look at who is in front; measures when Sysmon just got the focus =-
    def tick(self):
        own = self.pids()
        mine, was = self.front() in own, self.mine
        self.mine = mine
        if not mine or was or self.clock() - self.last < self.GAP:
            return None
        self.last = self.clock()
        if self.pages:
            self.pages.mark()
        a = self.take()
        self.sleep(self.WAIT)
        line = report(a, self.take(), self.own() | own, self.pages.rate() if self.pages else None, self.WAIT)
        self.log(line)
        return line

    # -= Watch for as long as Sysmon runs =-
    def loop(self):
        self.pages = self.pages or PagesIn()
        while True:
            try:
                self.tick()
            except Exception as e:
                self.log(f"FOCUS WATCH FAILED {type(e).__name__}: {e}")
                return
            self.sleep(self.STEP)
