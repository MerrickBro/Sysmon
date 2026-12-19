import math
import threading
import time
from collections import deque


# --== INCIDENT RECORDER ==--

class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.recent = deque(maxlen=144)
        self.clips = deque(maxlen=20)
        self.costs = {}
        self.sequence = 0
        self.throttle = ""
        self.last = None

    def tick(self, snap, laps, frame=None, now=None):
        now = time.time() if now is None else now
        cpu, gpu, mem, fps = (snap.get(k) or {} for k in ("cpu", "gpu", "ram", "fps"))
        procs = snap.get("procs") or {}
        thermal = " + ".join(k for k, v in (("CPU", cpu), ("GPU", gpu)) if v.get("throttle"))
        row = dict(time=round(now, 3), app=fps.get("app"), fps=fps.get("fps"), frame=frame,
                   cpu=cpu.get("load"), gpu=gpu.get("load"), ram=mem.get("load"),
                   cpuTemp=cpu.get("temp"), gpuTemp=gpu.get("temp"), throttle=thermal,
                   topCpu=(cpu.get("users") or [{}])[0].get("name"), rising=procs.get("rise"),
                   threads=cpu.get("threads") or [])
        with self.lock:
            for key, value in laps.items():
                self.costs.setdefault(key, deque(maxlen=120)).append(value)
            while self.recent and now - self.recent[0]["time"] > 15.001:
                self.recent.popleft()
            previous = self.recent[-1] if self.recent else None
            self.recent.append(row)
            self.last = row
            reason = None
            if thermal and thermal != self.throttle:
                reason = thermal + " THROTTLE"
            elif frame and frame >= 70:
                reason = "FRAME SPIKE"
            elif previous and now - previous["time"] <= 6 and row["app"] and previous["app"] == row["app"] and (previous["fps"] or 0) >= 45 and 0 < (row["fps"] or 0) <= previous["fps"] * .5:
                reason = "FPS DROP"
            self.throttle = thermal
            if self.clips and now <= self.clips[-1]["time"] + 15:
                self.clips[-1]["rows"].append(row)
            elif reason:
                self.sequence += 1
                self.clips.append(dict(id=self.sequence, time=now, reason=reason, rows=list(self.recent)))

    def view(self, selected=0):
        with self.lock:
            costs = {k: [round(sum(v) / len(v), 2), round(sorted(v)[math.ceil(len(v)*.95)-1], 2), round(max(v), 2)]
                     for k, v in self.costs.items()}
            clips = [{k: c[k] for k in ("id", "time", "reason")} for c in reversed(self.clips)]
            clip = next((c for c in self.clips if c["id"] == selected), None)
            return dict(costs=costs, clips=clips, rows=list(clip["rows"]) if clip else [], latest=self.last)
