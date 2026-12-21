# --== FAN CONTROL ==--
import json
import math
import re
import threading
import time
import urllib.parse
import urllib.request

from parts.core import DATA_DIR, log


# -= Manual fan speeds through LibreHardwareMonitor: locked until the user unlocks it, never under the floor except case fans switched off, back to automatic on exit, heat or lock =-
class FanControl:
    FILE = DATA_DIR / "fans_set.json"
    FLOOR = 30
    PANIC = 85
    STOP_PANIC = 75
    RESUME = 15
    AVERAGE = 4
    STEP, DROP, HOLD, RETRY = 2, 3, 5, 30
    SOURCES = ("cpu", "gpu", "max")
    KEEP = re.compile(r"cpu|pump|aio|opt|gpu|vrm|chipset|pch", re.I)

    def __init__(self):
        self.set = {}
        self.lock = threading.Lock()
        self.send = self.ask
        self.checked = False
        self.temps = []
        self.sent = {}
        self.fails = {}
        self.resume = None
        self.told = None
        self.closed = False

    # -= One Set call to the LHM web server; value None hands the fan back to the board =-
    def ask(self, lhm_url, sid, value):
        base = lhm_url.rsplit("/", 1)[0]
        query = urllib.parse.urlencode({"action": "Set", "id": sid, "value": "null" if value is None else str(int(value))})
        try:
            with urllib.request.urlopen(f"{base}/Sensor?{query}", timeout=2) as resp:
                return json.loads(resp.read().decode("utf-8", "replace")).get("result") == "ok"
        except Exception:
            return False

    # -= Remember which fans are on manual, so a crash can be undone at the next start =-
    def save(self):
        try:
            self.FILE.write_text(json.dumps(sorted(self.set)), encoding="utf-8")
        except OSError as err:
            log(f"COULD NOT SAVE FAN LIST: {err}")

    # -= True for a case fan: not the fan Sysmon reads as the CPU fan, and not named like a CPU, pump, GPU or board cooler =-
    @classmethod
    def can_stop(cls, name, cpu_fan=None):
        name = str(name or "").strip()
        return bool(name) and not cls.KEEP.search(name) and name.upper() != str(cpu_fan or "").strip().upper()

    # -= A curve as it is stored: 2 to 8 points, hotter never slower, never under the floor. None when it is not one =-
    @classmethod
    def clean_curve(cls, curve):
        try:
            points = [(float(t), float(p)) for t, p in curve["points"]]
            src = curve["src"]
        except (KeyError, TypeError, ValueError):
            return None
        if src not in cls.SOURCES or not 2 <= len(points) <= 8 or not all(math.isfinite(v) for point in points for v in point):
            return None
        out, low = [], cls.FLOOR
        for t, p in points:
            t, low = round(max(20, min(100, t))), round(max(low, min(100, p)))
            if out and t <= out[-1][0]:
                return None
            out.append([t, low])
        return {"src": src, "points": out}

    # -= Percent a curve asks for at a temperature =-
    @staticmethod
    def curve_at(points, temp):
        if temp <= points[0][0]:
            return points[0][1]
        for (t0, p0), (t1, p1) in zip(points, points[1:]):
            if temp <= t1:
                return round(p0 + (p1 - p0) * (temp - t0) / (t1 - t0))
        return points[-1][1]

    # -= Saved curves that are valid, by fan =-
    @classmethod
    def curves(cls, cfg):
        saved = cfg.get("fan_curves")
        found = {str(sid): cls.clean_curve(c) for sid, c in saved.items()} if isinstance(saved, dict) else {}
        return {sid: c for sid, c in found.items() if c}

    # -= Temperature a curve follows, averaged over a few seconds; None when a sensor it needs is missing =-
    def felt(self, src):
        keys = ("cpu", "gpu") if src == "max" else (src,)
        out = []
        for key in keys:
            if not self.temps or self.temps[-1][1].get(key) is None:
                return None
            seen = [t[key] for _, t in self.temps if t.get(key) is not None]
            out.append(sum(seen) / len(seen))
        return max(out)

    # -= Forget what a curve last sent, so the next reading sets the fan afresh =-
    def renew(self, ids):
        with self.lock:
            for sid in ids:
                self.sent.pop(sid, None)
                self.fails.pop(sid, None)

    # -= Move every fan with a curve: up at once, down only after the PC has cooled a little =-
    def follow(self, snap, cfg, now, demo=False):
        known = {f.get("ctl") for f in snap.get("fans") or [] if f.get("ctl")}
        for sid, curve in self.curves(cfg).items():
            if sid not in known or now < self.fails.get(sid, 0):
                continue
            temp = self.felt(curve["src"])
            with self.lock:
                if self.closed or not cfg.get("fan_control") or sid not in self.curves(cfg):
                    continue
                if temp is None:
                    if sid in self.set and (demo or self.send(cfg["lhm_url"], sid, None)):
                        self.set.pop(sid, None)
                        self.sent.pop(sid, None)
                        if not demo:
                            self.save()
                        log(f"FAN {sid} BACK TO AUTOMATIC (NO TEMPERATURE TO FOLLOW)")
                    continue
                want, last = self.curve_at(curve["points"], temp), self.sent.get(sid)
                if last:
                    up = want > last[0] and (want - last[0] >= self.STEP or want == 100)
                    down = want < last[0] and temp <= last[1] - self.DROP and now - last[2] >= self.HOLD
                    if not (up or down):
                        continue
                if not demo and sid not in self.set:
                    self.set[sid] = want
                    self.save()
                if not demo and not self.send(cfg["lhm_url"], sid, want):
                    self.fails[sid] = now + self.RETRY
                    log(f"FAN {sid} DID NOT TAKE ITS CURVE, NEXT TRY IN {self.RETRY} S")
                    continue
                self.set[sid] = want
                self.sent[sid] = (want, temp, now)

    # -= Set one fan to a percent, or None for automatic. Only ids the last reading listed are taken; 0 only where stop allows it =-
    def apply(self, sid, pct, cfg, known, demo=False, stop=False):
        if not cfg.get("fan_control"):
            return {"ok": False, "error": "FAN CONTROL IS LOCKED"}
        if sid not in known:
            return {"ok": False, "error": "NO SUCH FAN"}
        if pct is not None:
            pct = 0 if stop and int(pct) <= 0 else max(self.FLOOR, min(100, int(pct)))
        with self.lock:
            if not demo and not self.send(cfg["lhm_url"], sid, pct):
                return {"ok": False, "error": "LIBREHARDWAREMONITOR DID NOT TAKE IT"}
            if pct is None:
                self.set.pop(sid, None)
            else:
                self.set[sid] = pct
            if not demo:
                self.save()
        log(f"FAN {sid} {'AUTO' if pct is None else f'{pct}%'}")
        return {"ok": True, "pct": pct}

    # -= Hand every fan Sysmon set back to the board =-
    def release(self, cfg, why="", demo=False):
        with self.lock:
            ids = list(self.set)
            for sid in ids:
                if demo or self.send(cfg["lhm_url"], sid, None):
                    self.set.pop(sid, None)
            if ids and not demo:
                self.save()
        if ids:
            log(f"FANS BACK TO AUTOMATIC{f' ({why})' if why else ''}: {len(ids) - len(self.set)} OF {len(ids)}")
        return ids

    # -= Each reading: undo what a crash left behind once, and let go of the fans when the PC gets hot =-
    def tick(self, snap, cfg, hist=None, now=None, demo=False):
        if not snap.get("lhm"):
            self.sent.clear()
            return None
        if not self.checked:
            self.checked = True
            try:
                left = [str(x) for x in json.loads(self.FILE.read_text(encoding="utf-8"))] if self.FILE.exists() else []
            except (OSError, ValueError):
                left = []
            with self.lock:
                for sid in left:
                    self.set.setdefault(sid, self.FLOOR)
            if left:
                self.release(cfg, "LEFT OVER FROM THE LAST RUN")
                return "left"
        at = time.time() if now is None else now
        self.temps = [x for x in self.temps if 0 <= at - x[0] <= self.AVERAGE] + [(at, {k: (snap.get(k) or {}).get("temp") for k in ("cpu", "gpu")})]
        curves = bool(cfg.get("fan_control") and self.curves(cfg))
        if not self.set and not curves:
            return None
        hot = max((snap.get("cpu") or {}).get("temp") or 0, (snap.get("gpu") or {}).get("temp") or 0)
        limit = self.STOP_PANIC if 0 in self.set.values() else self.PANIC
        if hot >= limit or not cfg.get("fan_control"):
            if hot >= limit:
                self.resume = limit - self.RESUME
            if not self.set:
                return None
            self.release(cfg, f"{round(hot)} C" if hot >= limit else "LOCKED", demo=demo)
            self.sent.clear()
            if hot >= limit and hist and (self.told is None or not curves or at - self.told > 600):
                self.told = at
                hist.event("FANS BACK TO AUTOMATIC", None, f"The PC reached {round(hot)}°C, so Sysmon let go of the fans.", cfg, now)
            return "hot" if hot >= limit else "locked"
        if self.resume is not None and hot > self.resume:
            return None
        self.resume = None
        if curves:
            self.follow(snap, cfg, at, demo)
        return None
