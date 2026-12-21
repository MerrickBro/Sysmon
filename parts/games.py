import json
import math
import threading
import time

from parts.core import DATA_DIR, log

# --== GAME HISTORY ==--

GAP, SHORT, KEEP_DAYS, MAX_SESSIONS = 60, 60, 400, 3000


# -= Time played and how each game ran, one record per session, kept on this PC only =-
class Games:
    def __init__(self, path=None):
        self.path = path or DATA_DIR / "games.json"
        self.lock = threading.Lock()
        self.sessions, self.open, self.last, self.saved, self.loaded = [], {}, None, 0, False

    def load(self):
        self.loaded = True
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.sessions = [s for s in data if isinstance(s, dict) and s.get("name") and s.get("secs")]
        except (OSError, ValueError, TypeError):
            self.sessions = []

    def save(self, now):
        self.saved = now
        try:
            self.path.write_text(json.dumps(self.sessions + [self.record(o) for o in self.open.values() if o["secs"] >= SHORT]), encoding="utf-8")
        except OSError as err:
            log(f"GAME HISTORY SAVE FAILED: {err}")

    # -= One finished or running session as it is stored =-
    def record(self, o):
        seen = sum(o["hist"].values())
        low, run = None, 0
        for fps in sorted(o["hist"]):
            run += o["hist"][fps]
            if run >= max(1, seen * 0.01):
                low = fps
                break
        return {"name": o["name"], "title": o.get("title"), "start": round(o["start"]), "end": round(o["seen"]), "secs": round(o["secs"]),
                "fps_secs": round(o["fps_secs"]), "avg": round(o["fps_sum"] / o["fps_secs"], 1) if o["fps_secs"] else None,
                "low1": low, "throttleSecs": round(o.get("throttleSecs", 0)), "under30": round(o["under30"]), "gpu": o["gpu"]}

    # -= Feed one snapshot: every running game gains the time since the last one =-
    def tick(self, snap, now=None):
        now = now or time.time()
        with self.lock:
            if not self.loaded:
                self.load()
            dt = min(5.0, now - self.last) if self.last else 0.0
            self.last = now
            running = {n for n, k in (snap.get("kinds") or {}).items() if k == "game"}
            fps = {a["name"]: a.get("fps") or 0 for a in (snap.get("fps") or {}).get("apps") or []}
            gpu = (snap.get("gpu") or {}).get("temp")
            titles = snap.get("titles") or {}
            for name in running:
                o = self.open.get(name)
                if o is None:
                    o = self.open[name] = {"name": name, "start": now, "seen": now, "secs": 0.0, "fps_secs": 0.0, "fps_sum": 0.0, "under30": 0.0, "hist": {}, "gpu": None}
                o["secs"] += dt
                o["seen"] = now
                o["title"] = str(titles.get(name) or o.get("title") or "")[:60] or None
                f = fps.get(name) or 0
                if f >= 1 and dt:
                    if any((snap.get(k) or {}).get("throttle") for k in ("cpu", "gpu")):
                        o["throttleSecs"] = o.get("throttleSecs", 0) + dt
                    o["fps_secs"] += dt
                    o["fps_sum"] += f * dt
                    o["under30"] += dt if f < 30 else 0
                    key = min(999, int(f))
                    o["hist"][key] = o["hist"].get(key, 0) + dt
                if isinstance(gpu, (int, float)) and f >= 1:
                    o["gpu"] = round(max(o["gpu"] or 0, gpu))
            closed = False
            for name in [n for n, o in self.open.items() if n not in running and now - o["seen"] > GAP]:
                o = self.open.pop(name)
                if o["secs"] >= SHORT:
                    self.sessions.append(self.record(o))
                    closed = True
            if closed:
                floor = now - KEEP_DAYS * 86400
                self.sessions = [s for s in self.sessions if s["end"] >= floor][-MAX_SESSIONS:]
            if closed or (self.open and now - self.saved > 300):
                self.save(now)

    # -= Totals per game over the last N days, most played first, plus one game's sessions =-
    def view(self, days=30, name=None, now=None):
        now = now or time.time()
        with self.lock:
            if not self.loaded:
                self.load()
            rows = [s for s in self.sessions if s["end"] >= now - days * 86400] + [self.record(o) for o in self.open.values() if o["secs"] >= 1]
            live = set(self.open)
        games = {}
        for s in rows:
            g = games.setdefault(s["name"], {"name": s["name"], "secs": 0, "sessions": 0, "fps_secs": 0, "fps_sum": 0.0, "low_sum": 0.0, "under30": 0, "gpu": None, "last": 0, "title": None})
            g["title"] = s.get("title") or g["title"]
            g["secs"] += s["secs"]
            g["sessions"] += 1
            g["last"] = max(g["last"], s["end"])
            if s.get("avg") and s.get("fps_secs"):
                g["fps_secs"] += s["fps_secs"]
                g["fps_sum"] += s["avg"] * s["fps_secs"]
                g["low_sum"] += (s.get("low1") or s["avg"]) * s["fps_secs"]
                g["under30"] += s.get("under30") or 0
            if s.get("gpu") is not None:
                g["gpu"] = max(g["gpu"] or 0, s["gpu"])
        out = []
        for g in sorted(games.values(), key=lambda g: -g["secs"]):
            t = g["fps_secs"]
            out.append({"name": g["name"], "title": g["title"], "secs": g["secs"], "sessions": g["sessions"], "avg": round(g["fps_sum"] / t) if t else None, "low1": round(g["low_sum"] / t) if t else None,
                        "under30": round(g["under30"] * 100 / t, 1) if t else None, "gpu": g["gpu"], "last": g["last"], "live": g["name"] in live})
        mine = sorted((s for s in rows if s["name"] == name), key=lambda s: -s["start"])[:60] if name else []
        return {"days": days, "games": out, "sessions": mine, "name": name, "secs": sum(g["secs"] for g in out), "count": sum(g["sessions"] for g in out)}

    # -= Made-up month for --demo =-
    def fake(self, now=None):
        now = now or time.time()
        self.loaded, self.sessions = True, []
        for i, (name, shown, n, hours, avg, low, under, gpu) in enumerate((("RobloxPlayerBeta.exe", "Roblox", 38, 1.1, 142, 88, 0, 71), ("javaw.exe", "Minecraft", 14, 1.6, 96, 41, 2, 78), ("Cyberpunk2077.exe", "Cyberpunk 2077", 6, 1.8, 52, 24, 11, 84), ("RocketLeague.exe", "Rocket League", 5, 0.7, 165, 121, 0, 69), ("game.exe", "Game", 7, 1.3, 114, 86, 0, 76))):
            for k in range(n):
                secs = round(hours * 3600 * (0.6 + 0.8 * abs(math.sin(k * 1.7 + i))))
                start = now - (k * 28 / n + i * 0.4 + 0.2) * 86400
                self.sessions.append({"name": name, "title": shown, "start": round(start), "end": round(start + secs), "secs": secs, "fps_secs": secs, "avg": avg + round(6 * math.sin(k)), "low1": low + round(5 * math.cos(k * 1.3)), "under30": round(secs * under / 100), "gpu": gpu})
