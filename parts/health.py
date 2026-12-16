import base64
import json
import math
import os
import subprocess
import threading
import time

from parts.core import DATA_DIR, log

# --== HEALTH TRENDS ==--
# One record a day: temperatures and memory while the PC is idle, drive wear, and how long Windows took to start

FILE = "health.json"
KEEP_DAYS = 400
WEEKS = 12
IDLE_LOAD = 15
IDLE_AFTER_S = 60
SAVE_EVERY_S = 600
MIN_SAMPLES = 30
DRIFT = {"temp": 3.0, "boot": 5.0, "ram": 1.0}
BOOT_SCRIPT = ("Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Diagnostics-Performance/Operational'; Id=100} -MaxEvents 60 -ErrorAction SilentlyContinue | "
               "ForEach-Object { $x = [xml]$_.ToXml(); $ms = ($x.Event.EventData.Data | Where-Object Name -eq 'MainPathBootTime').'#text'; "
               "'{0} {1}' -f ([DateTimeOffset]$_.TimeCreated).ToUnixTimeSeconds(), $ms }")


# -= Local date of a moment =-
def day_of(now):
    return time.strftime("%Y-%m-%d", time.localtime(now))


class Health:
    def __init__(self, path=None):
        self.path = path or DATA_DIR / FILE
        self.lock = threading.Lock()
        self.days, self.saved, self.idle_from, self.told = {}, time.time(), None, {}
        self.load()

    # -= Read the saved days =-
    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            days = data.get("days")
            self.days = {d: v for d, v in days.items() if isinstance(v, dict)} if isinstance(days, dict) else {}
            self.told = data.get("told") if isinstance(data.get("told"), dict) else {}
        except (OSError, ValueError, AttributeError):
            self.days = {}

    # -= Write the days, oldest dropped past the limit =-
    def save(self):
        with self.lock:
            for d in sorted(self.days)[:-KEEP_DAYS]:
                del self.days[d]
            body = json.dumps({"days": self.days, "told": self.told}, separators=(",", ":"))
        try:
            self.path.write_text(body, encoding="utf-8")
        except OSError as err:
            log(f"HEALTH SAVE FAILED: {err!r}")
        self.saved = time.time()

    # -= Add to a running average kept as [sum, count] =-
    @staticmethod
    def add(day, key, value):
        if value is not None:
            acc = day.setdefault(key, [0.0, 0])
            acc[0] = round(acc[0] + value, 2)
            acc[1] += 1

    # -= One reading: drive figures always, temperatures and memory once the PC has sat idle for a minute =-
    def tick(self, snap, cfg, now=None):
        if not cfg.get("health_log", True):
            return
        now = now or time.time()
        cpu, gpu, ram = snap.get("cpu") or {}, snap.get("gpu") or {}, snap.get("ram") or {}
        idle = (cpu.get("load") or 0) < IDLE_LOAD and (gpu.get("load") or 0) < IDLE_LOAD and not (snap.get("fps") or {}).get("fps")
        self.idle_from = (self.idle_from or now) if idle else None
        with self.lock:
            day = self.days.setdefault(day_of(now), {})
            for d in snap.get("disks") or []:
                h = d.get("health") or {}
                if h.get("model"):
                    day.setdefault("drives", {})[str(d.get("mount", ""))[:2]] = {k: h.get(k) for k in ("model", "life", "hours", "written")}
            if idle and now - self.idle_from >= IDLE_AFTER_S:
                self.add(day, "cpu", cpu.get("temp"))
                self.add(day, "gpu", gpu.get("temp"))
                self.add(day, "ram", ram.get("used") / 2**30 if ram.get("used") else None)
                self.add(day, "procs", ram.get("procs"))
                if ram.get("total"):
                    day["ram_total"] = round(ram["total"] / 2**30)
        if now - self.saved > SAVE_EVERY_S:
            threading.Thread(target=self.save, daemon=True).start()

    # -= Note how long Windows took to start on the days it started, and how many programs start with it =-
    def boots(self, rows, startups=None, now=None):
        with self.lock:
            for at, seconds in rows:
                if 1 <= seconds <= 1800:
                    self.days.setdefault(day_of(at), {})["boot"] = round(seconds, 1)
            if startups is not None:
                self.days.setdefault(day_of(now or time.time()), {})["startups"] = startups

    # -= Daily value of one figure: the average for [sum, count] pairs with enough samples, or the plain number =-
    @staticmethod
    def value(day, key):
        v = day.get(key)
        if isinstance(v, list):
            return v[0] / v[1] if len(v) == 2 and v[1] >= MIN_SAMPLES else None
        return v if isinstance(v, (int, float)) else None

    # -= Twelve weekly averages ending today, None where a week has no record =-
    def weekly(self, pick, now):
        out = []
        for w in range(WEEKS - 1, -1, -1):
            got = [v for v in (pick(self.days.get(day_of(now - (w * 7 + d) * 86400)) or {}) for d in range(7)) if v is not None]
            out.append(round(sum(got) / len(got), 2) if got else None)
        return out

    # -= A series with its newest and oldest weeks, the change between them and whether that is past the limit =-
    def trend(self, key, limit, now, digits=1):
        series = self.weekly(lambda day: self.value(day, key), now)
        have = [v for v in series if v is not None]
        if not have:
            return {"series": series, "now": None}
        change = round(have[-1] - have[0], digits)
        return {"series": series, "now": round(have[-1], digits), "was": round(have[0], digits), "change": change, "weeks": len(have), "up": len(have) >= 3 and change >= limit}

    # -= Each drive's newest figures, its life over the weeks and how fast it wears =-
    def drives(self, now):
        seen = {}
        for d in sorted(self.days):
            for letter, rec in (self.days[d].get("drives") or {}).items():
                seen.setdefault(letter, []).append((d, rec))
        out = []
        for letter in sorted(seen):
            rows = seen[letter]
            first = next(((d, r) for d, r in rows if r.get("life") is not None and r.get("model") == rows[-1][1].get("model")), None)
            last, wear, left = rows[-1][1], None, None
            if first and last.get("life") is not None:
                months = (time.mktime(time.strptime(rows[-1][0], "%Y-%m-%d")) - time.mktime(time.strptime(first[0], "%Y-%m-%d"))) / 86400 / 30.4
                if months >= 0.5:
                    wear = round(max(0.0, first[1]["life"] - last["life"]) / months, 2)
                    left = round(last["life"] / wear / 12) if wear else None
            series = self.weekly(lambda day, k=letter: ((day.get("drives") or {}).get(k) or {}).get("life"), now)
            out.append({"letter": letter, "model": last.get("model"), "life": last.get("life"), "hours": last.get("hours"), "written": last.get("written"), "wear": wear, "years": left, "series": series})
        return out

    # -= Everything the HEALTH screen shows =-
    def view(self, now=None):
        now = now or time.time()
        with self.lock:
            days = sorted(d for d, v in self.days.items() if v)
            cpu, gpu = self.trend("cpu", DRIFT["temp"], now), self.trend("gpu", DRIFT["temp"], now)
            hot = max(((self.value(self.days[d], "cpu"), d) for d in days if self.value(self.days[d], "cpu") is not None), default=None)
            boot, ram = self.trend("boot", DRIFT["boot"], now), self.trend("ram", DRIFT["ram"], now)
            last_boot = next(((self.days[d]["boot"], d) for d in reversed(days) if "boot" in self.days[d]), None)
            starts = [self.days[d]["startups"] for d in days if "startups" in self.days[d]]
            procs = self.trend("procs", math.inf, now, 0)
            total = next((self.days[d]["ram_total"] for d in reversed(days) if "ram_total" in self.days[d]), None)
            return {"since": days[0] if days else None, "days": len(days), "cpu": cpu, "gpu": gpu, "hot": hot and [round(hot[0], 1), hot[1]],
                    "boot": boot, "last_boot": last_boot and list(last_boot), "startups": starts and [starts[-1], starts[0]],
                    "ram": ram, "ram_total": total, "procs": procs, "drives": self.drives(now)}

    # -= What has drifted past its limit and was not told about this week =-
    def drifted(self, now=None):
        now = now or time.time()
        v, week, out = self.view(now), time.strftime("%G-%V", time.localtime(now)), []
        for key, text in (("cpu", "CPU IDLE TEMPERATURE +{change}°C IN {weeks} WEEKS"), ("gpu", "GPU IDLE TEMPERATURE +{change}°C IN {weeks} WEEKS"),
                          ("boot", "BOOT TIME +{change} S IN {weeks} WEEKS"), ("ram", "MEMORY AT REST +{change} GB IN {weeks} WEEKS")):
            if v[key].get("up") and self.told.get(key) != week:
                self.told[key] = week
                out.append(text.format(**v[key]))
        return out

    # -= Twelve weeks of made-up days for demo mode =-
    def fake(self, now=None):
        now = now or time.time()
        for back in range(WEEKS * 7 - 1, -1, -1):
            t = 1 - back / (WEEKS * 7)
            wob = math.sin(back * 1.7)
            self.days[day_of(now - back * 86400)] = {
                "cpu": [round((37 + 4 * t + wob * 0.6) * 200, 1), 200], "gpu": [round((38 + wob * 0.4) * 200, 1), 200], "ram": [round((5.9 + 0.2 * t + wob * 0.08) * 200, 2), 200],
                "procs": [round(205 + 7 * t) * 200, 200], "ram_total": 32, "boot": round(22 + 9 * t * t + wob, 1), "startups": 11 + round(3 * t),
                "drives": {"C:": {"model": "Samsung SSD 980 PRO 1TB", "life": round(97 - t, 1), "hours": 6120 - back * 9, "written": 38.2e12},
                           "D:": {"model": "WDC WD20EZRZ-00Z5HB0", "life": None, "hours": 21844 - back * 24, "written": None}}}


# -= (moment, seconds) of recent Windows starts from the Diagnostics-Performance log; empty off Windows or without rights =-
def read_boots(run=None):
    if os.name != "nt" and not run:
        return []
    try:
        if run:
            text = run()
        else:
            code = base64.b64encode(BOOT_SCRIPT.encode("utf-16-le")).decode()
            done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", code], capture_output=True, timeout=40, creationflags=0x08000000)
            text = done.stdout.decode("utf-8", "replace")
    except Exception as err:
        log(f"BOOT TIMES NOT READ: {err!r}")
        return []
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]) / 1000))
    return rows
