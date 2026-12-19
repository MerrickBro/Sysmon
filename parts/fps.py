import csv
import ctypes
import shutil
import subprocess
import threading
import time
from collections import deque

import psutil

from parts.core import APP_DIR, CFG, DATA_DIR, IS_WIN, log, num
from parts.hardware import AWAY, KillJob, is_admin

# --== FRAME TIME ==--

# -= Frames that took far longer than the ones before them; hitches close together count once =-
def find_stutters(frames):
    out, avg, n = [], None, 0
    for t, ms in frames:
        if avg is not None and n >= 10 and ms > avg * 2.5 and ms - avg > 8:
            if out and t - out[-1][0] < 0.25:
                if ms > out[-1][1]:
                    out[-1] = (out[-1][0], ms)
            else:
                out.append((t, ms))
            continue
        avg = ms if avg is None else avg + (ms - avg) / min(n + 1, 30)
        n += 1
    return out


# -= The last minute of frame times for the followed app =-
class FrameTrace:
    SPAN, COLS = 60.0, 240

    def __init__(self):
        self.lock = threading.Lock()
        self.peak = 0
        self.q, self.app, self.last = deque(), None, 0.0

    def peakFor(self, app):
        with self.lock:
            peak, self.peak = self.peak, 0
            return round(peak, 2) if peak and self.app == app else None

    def take(self, app, frames):
        with self.lock:
            self.extend(app, frames)

    def extend(self, app, frames):
        if app != self.app:
            self.q.clear()
            self.peak = 0
            self.app, self.last = app, 0.0
        for t, ms in frames:
            if t > self.last:
                self.q.append((t, ms))
                self.peak = max(self.peak, ms)
                self.last = t
        while self.q and self.last - self.q[0][0] > self.SPAN:
            self.q.popleft()

    def view(self):
        with self.lock:
            frames, app, end = list(self.q), self.app, self.last
        if len(frames) < 2:
            return {"app": app, "cols": [], "stutters": []}
        step = self.SPAN / self.COLS
        cols = [None] * self.COLS
        for t, ms in frames:
            i = self.COLS - 1 - int((end - t) / step)
            if 0 <= i and (cols[i] is None or ms > cols[i]):
                cols[i] = round(ms, 2)
        times = sorted(ms for _, ms in frames)
        pick = lambda f: times[min(len(times) - 1, int(len(times) * f))]
        hits = find_stutters(frames)
        percentiles = [round(pick(p), 2) for p in (.5, .9, .95, .99, .999)]
        return {"percentiles": percentiles, "app": app, "cols": cols, "now": round(frames[-1][1], 1), "worst": round(times[-1], 1),
                "avg": round(len(times) * 1000 / sum(times), 1), "low1": round(1000 / pick(0.99), 1), "low01": round(1000 / pick(0.999), 1),
                "secs": round(end - frames[0][0], 1), "stutters": [{"ago": round(end - t, 2), "ms": round(ms, 1)} for t, ms in hits]}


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
        self.trace = FrameTrace()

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
        if CFG.get("frame_time", True):
            self.follow(pid)
        return round(counts.get(pid, 0)), self.seen[pid][0]

    # -= Copy the followed app's new frames into the frame time trace =-
    def follow(self, pid):
        with self.lock:
            qs = [q for (p, _), q in self.frames.items() if p == pid and q]
            q = max(qs, key=len) if qs else ()
            fresh = []
            for item in reversed(q):
                if item[0] <= self.trace.last and self.trace.app == self.seen[pid][0]:
                    break
                fresh.append(item)
        self.trace.take(self.seen[pid][0], reversed(fresh))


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
