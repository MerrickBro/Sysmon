# --== FAN CONTROL ==--
import json
import re
import threading
import urllib.parse
import urllib.request

from parts.core import DATA_DIR, log


# -= Manual fan speeds through LibreHardwareMonitor: locked until the user unlocks it, never under the floor except case fans switched off, back to automatic on exit, heat or lock =-
class FanControl:
    FILE = DATA_DIR / "fans_set.json"
    FLOOR = 30
    PANIC = 85
    STOP_PANIC = 75
    KEEP = re.compile(r"cpu|pump|aio|opt|gpu|vrm|chipset|pch", re.I)

    def __init__(self):
        self.set = {}
        self.lock = threading.Lock()
        self.send = self.ask
        self.checked = False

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
    def tick(self, snap, cfg, hist=None, now=None):
        if not snap.get("lhm"):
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
        if not self.set:
            return None
        hot = max((snap.get("cpu") or {}).get("temp") or 0, (snap.get("gpu") or {}).get("temp") or 0)
        limit = self.STOP_PANIC if 0 in self.set.values() else self.PANIC
        if hot >= limit or not cfg.get("fan_control"):
            self.release(cfg, f"{round(hot)} C" if hot >= limit else "LOCKED")
            if hot >= limit and hist:
                hist.event("FANS BACK TO AUTOMATIC", None, f"The PC reached {round(hot)}°C, so Sysmon let go of the fans.", cfg, now)
            return "hot" if hot >= limit else "locked"
        return None
