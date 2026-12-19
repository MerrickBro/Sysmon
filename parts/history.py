import json
import threading
import time

from parts.core import log


class HistoryStore:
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
                self.tiers[name]["acc"] = {k: [avg * int(cnt), int(cnt)] for k, (avg, cnt) in (t.get("acc") or {}).items() if int(cnt) > 0}
        self.alerts = data.get("alerts") or []
        for event in self.alerts:
            if event.get("end") is None:
                event["end"] = event.get("seen") or event["start"]
                event["interrupted"] = True
        self.days = {d: {k: [avg * n, n] for k, (avg, n) in v.items()} for d, v in (data.get("cooling") or {}).items()}
        day, hour = self.tiers["24h"], self.tiers["1h"]
        if hour["cur"] is None and day["cur"] is not None:
            hour["cur"] = day["cur"] * 6
            hour["series"] = {k: [x for x in v[-120:] for _ in range(6)] for k, v in day["series"].items()}

    SAVING = threading.Lock()

    # -= Write history.json, one save at a time =-
    def save(self):
        with self.SAVING:
            self.write()

    # -= Snapshot under the lock, then write through a temp file =-
    def write(self):
        with self.lock:
            data = {"tiers": {n: {"cur": t["cur"], "series": {k: list(v) for k, v in t["series"].items()},
                                  "acc": {k: [total / count, count] for k, (total, count) in t["acc"].items() if count}}
                              for n, t in self.tiers.items()},
                    "alerts": [dict(e) for e in self.alerts[-300:]],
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
            done = {k: round(total / count, 2) for k, (total, count) in t["acc"].items() if count}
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


# -= Snapshot to flat metric keys, same names as the UI =-
def flatten(s):
    c, g, r, n = s.get("cpu") or {}, s.get("gpu") or {}, s.get("ram") or {}, s.get("net") or {}
    out = {"cpu.load": c.get("load"), "cpu.temp": c.get("temp"), "cpu.clock": c.get("clock"), "cpu.power": c.get("power"),
           "gpu.load": g.get("load"), "gpu.temp": g.get("temp"), "gpu.clock": g.get("clock"), "gpu.power": g.get("power"),
           "gpu.hot": g.get("hotspot"), "gpu.fan": g.get("fan_pct"), "gpu.mem": g.get("mem_clock"), "gpu.enc": g.get("enc"), "gpu.dec": g.get("dec"), "cpu.cool": c.get("cool"), "gpu.cool": g.get("cool"),
           "net.down": n.get("down"), "net.up": n.get("up"),
           "ram.load": r.get("load"), "ram.used": r.get("used"), "ram.swap": r.get("swap_used"), "ram.commit": r.get("commit_used"),
           "fps": (s.get("fps") or {}).get("fps")}
    for label, component in (("cpu", c), ("gpu", g)):
        if component.get("throttle") is not None:
            out[label + ".throttle"] = int(component["throttle"]) * 100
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


# -= Lowest, average and highest of every reading since the last reset =-
class Tally:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self, now=None):
        with self.lock:
            self.since, self.rows = now or time.time(), {}
        return {"ok": True}

    def add(self, flat):
        with self.lock:
            for k, v in flat.items():
                r = self.rows.get(k)
                if r is None:
                    self.rows[k] = [v, v, v, 1, v]
                else:
                    r[0], r[1], r[2], r[3], r[4] = min(r[0], v), max(r[1], v), r[2] + v, r[3] + 1, v
            for k in set(self.rows) - set(flat):
                self.rows[k][4] = None

    def view(self):
        with self.lock:
            return {"since": self.since, "rows": [{"key": k, "min": r[0], "max": r[1], "avg": r[2] / r[3], "now": r[4]} for k, r in self.rows.items()]}
