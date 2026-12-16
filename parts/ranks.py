import json
import math
import re
import urllib.parse
import urllib.request

from parts.core import DATA_DIR, UI_DIR, log

# --== RANKINGS ==--
# The list is a trimmed copy of Blender Open Data (CC0): per device its median benchmark score and how many runs it has, fastest first

FILE = "ranks.json"
LIST_URL = "https://raw.githubusercontent.com/MerrickBro/Sysmon/main/ui/ranks.json"
DROP = re.compile(r"\((r|tm|c)\)|[®™]|@.*$|\b\d+th gen\b|\b\d+-core\b|\b(?:dual|quad|six|eight|twelve|sixteen|\d+)[- ]core\b|\b(amd|intel|nvidia|corporation|cpu|processor|with radeon graphics)\b", re.I)
JUNK = re.compile(r"\((r|tm|c)\)|[®™]|@.*$|\b(?:dual|quad|six|eight|twelve|sixteen|\d+)[- ]core\b|\b(cpu|processor)\b", re.I)
TAGS = {"super", "ti", "xt", "xtx", "max", "pro", "ultra", "laptop", "mobile", "d", "s"}
RAM_SPEEDS = {"DDR3": (1066, 2400), "DDR4": (2133, 4400), "DDR5": (4800, 8000)}
BUILD_WEIGHTS = {"cpu": 35, "gpu": 35, "ram": 15, "drive": 15}
DRIVE_TYPES = (("NVME", 0.85), ("SSD", 0.55), ("HDD", 0.15))
DRIVE_SPEEDS = (40, 5000)
EVEN = 10
RAM_TIERS = ((0.75, "TOP"), (0.5, "HIGH"), (0.25, "MID"), (0, "ENTRY"))
SITES = {
    "geekbench": ("GEEKBENCH", {"cpu": "https://browser.geekbench.com/search?q={q}", "gpu": "https://browser.geekbench.com/search?k=v6_compute&q={q}"}),
    "passmark": ("PASSMARK", {"cpu": "https://www.cpubenchmark.net/cpu.php?cpu={q}", "gpu": "https://www.videocardbenchmark.net/gpu.php?gpu={q}"}),
    "3dmark": ("3DMARK", {"cpu": "https://benchmarks.ul.com/compare/best-cpus", "gpu": "https://benchmarks.ul.com/compare/best-gpus"}),
}
CACHE = {}


# --== THE LIST ==--

# -= True when a list has the shape Sysmon expects =-
def valid(data):
    if not isinstance(data, dict) or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(data.get("date", ""))):
        return False
    for kind in ("cpu", "gpu"):
        rows = data.get(kind)
        if not isinstance(rows, list) or not 10 <= len(rows) <= 20000:
            return False
        if not all(isinstance(r, list) and len(r) == 3 and isinstance(r[0], str) and 0 < len(r[0]) < 120 and isinstance(r[1], (int, float)) and r[1] > 0
                   and isinstance(r[2], int) and r[2] > 0 for r in rows):
            return False
    return True


# -= The newest valid list: the one fetched by UPDATE LIST, or the one shipped with Sysmon =-
def load(fresh=False):
    if "list" in CACHE and not fresh:
        return CACHE["list"]
    best = None
    for path in (DATA_DIR / FILE, UI_DIR / FILE):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if valid(data) and (best is None or data["date"] > best["date"]):
            best = data
    if best:
        for kind in ("cpu", "gpu"):
            best[kind].sort(key=lambda r: -r[1])
    CACHE["list"] = best
    return best


# -= Fetch the current list from the Sysmon repository and keep it if it is newer =-
def update(get=None):
    try:
        raw = get(LIST_URL) if get else fetch(LIST_URL)
        data = json.loads(raw)
    except Exception as err:
        log(f"RANKINGS UPDATE FAILED: {err!r}")
        return {"ok": False, "error": "COULD NOT REACH THE LIST"}
    if not valid(data):
        return {"ok": False, "error": "THE LIST LOOKS WRONG"}
    have = load()
    if have and data["date"] <= have["date"]:
        return {"ok": True, "changed": False, "date": have["date"]}
    try:
        (DATA_DIR / FILE).write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    except OSError as err:
        return {"ok": False, "error": str(err).upper()}
    load(fresh=True)
    log(f"RANKINGS LIST UPDATED TO {data['date']}")
    return {"ok": True, "changed": True, "date": data["date"]}


# -= Body of one web address as text =-
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Sysmon"})
    with urllib.request.urlopen(req, timeout=10) as res:
        return res.read(8 * 2**20).decode("utf-8")


# --== FINDING A PART ==--

# -= A device name without maker, trademark signs, core counts and clock speed =-
def short(name):
    return re.sub(r"\s+", " ", DROP.sub(" ", str(name or ""))).strip()


# -= The words of a name that tell models apart: anything with a digit, and suffixes like SUPER or TI =-
def marks(words):
    return {w for w in words if any(c.isdigit() for c in w) or w in TAGS}


# -= Index of the row that is this part, or None =-
def find(rows, name):
    mine = re.findall(r"[a-z0-9]+", short(name).lower())
    if not mine or not marks(mine):
        return None
    best, score = None, 0
    for i, row in enumerate(rows):
        theirs = re.findall(r"[a-z0-9]+", short(row[0]).lower())
        if marks(theirs) != marks(mine):
            continue
        same = len(set(mine) & set(theirs)) / len(set(mine) | set(theirs))
        if same > score:
            best, score = i, same
    return best if score >= 0.5 else None


# -= Where one part stands: rank, share of benchmarked parts that are slower, neighbours and the spread =-
def place(rows, name, bins=60):
    i = find(rows, name)
    if i is None:
        return {"name": short(name), "found": False}
    runs = sum(r[2] for r in rows)
    others = runs - rows[i][2]
    lo, hi = math.log(rows[-1][1]), math.log(rows[0][1])
    spot = lambda s: min(bins - 1, int((math.log(s) - lo) / ((hi - lo) or 1) * bins))
    hist = [0] * bins
    for _, s, n in rows:
        hist[spot(s)] += n
    top = max(hist) or 1
    near = [{"rank": j + 1, "name": short(rows[j][0]), "score": round(rows[j][1]), "me": j == i} for j in range(max(0, i - 1), min(len(rows), i + 2))]
    return {"name": short(rows[i][0]), "found": True, "rank": i + 1, "of": len(rows), "score": round(rows[i][1]), "runs": rows[i][2],
            "slower": round(sum(r[2] for r in rows[i + 1:]) / others * 100) if others else 0, "near": near, "hist": [round(n / top, 3) for n in hist], "at": spot(rows[i][1])}


# --== RAM ==--

# -= Size and speed of the installed memory, placed on fixed scales =-
def ram_place(gb, kind, speed):
    if not gb:
        return {"found": False}
    size = max(0.0, min(1.0, (math.log2(gb) - 2) / 5))
    lo, hi = RAM_SPEEDS.get(kind, (0, 0))
    fast = max(0.0, min(1.0, (speed - lo) / (hi - lo))) if hi and speed else None
    both = size if fast is None else (size + fast) / 2
    return {"found": True, "gb": gb, "kind": kind or "", "speed": speed or 0, "size_at": round(size, 3), "speed_at": None if fast is None else round(fast, 3),
            "lo": lo, "hi": hi, "score": round(both * 100), "tier": next(t for cut, t in RAM_TIERS if both >= cut)}


# -= Installed GB, DDR generation and MT/s from the specs rows =-
def ram_facts(rows):
    facts = dict((r[0], str(r[1])) for r in rows or [] if len(r) >= 2 and r[1])
    size = re.search(r"([\d.]+)\s*(GB|TB)", facts.get("INSTALLED", ""))
    kind = re.search(r"DDR\d", facts.get("TYPE", ""))
    speed = re.search(r"(\d{3,5})\s*MT", facts.get("SPEED", ""))
    gb = float(size.group(1)) * (1024 if size and size.group(2) == "TB" else 1) if size else 0
    return round(gb), kind.group(0) if kind else "", int(speed.group(1)) if speed else 0


# --== DRIVE ==--

# -= The Windows drive, placed by its type, or by its measured write speed once the quick test has run =-
def drive_place(rows, write=None):
    facts = dict((r[0], str(r[1])) for r in rows or [] if len(r) >= 2 and r[1])
    kind = facts.get("TYPE", "").upper()
    at = next((v for k, v in DRIVE_TYPES if k in kind), None)
    if write:
        lo, hi = DRIVE_SPEEDS
        at = max(0.0, min(1.0, math.log(write / lo) / math.log(hi / lo)))
    if at is None:
        return {"found": False}
    return {"found": True, "name": facts.get("MODEL", ""), "kind": kind, "size": facts.get("CAPACITY", ""), "write": round(write) if write else None, "at": round(at, 3),
            "lo": DRIVE_SPEEDS[0], "hi": DRIVE_SPEEDS[1], "score": round(at * 100), "tier": next(t for cut, t in RAM_TIERS if at >= cut)}


# --== THE SCREEN ==--

# -= Everything the rankings screen shows =-
def view(cpu, gpu, ram_rows=None, drive_rows=None, write=None):
    data = load()
    out = {"ram": ram_place(*ram_facts(ram_rows)), "drive": drive_place(drive_rows, write)}
    if not data:
        return {**out, "missing": True}
    out.update({"date": data["date"], "source": str(data.get("source", "BLENDER OPEN DATA")).upper(), "cpu": place(data["cpu"], cpu), "gpu": place(data["gpu"], gpu),
                "sites": [[k, v[0]] for k, v in SITES.items()]})
    out.update(build(out))
    return out


# -= One rating for the whole PC out of 100, and the part that holds it back =-
def build(out):
    if not (out["cpu"]["found"] and out["gpu"]["found"]):
        return {"build": None, "parts": [], "weakest": None}
    parts = [["CPU", out["cpu"]["slower"], BUILD_WEIGHTS["cpu"]], ["GPU", out["gpu"]["slower"], BUILD_WEIGHTS["gpu"]]]
    parts += [[k.upper(), out[k]["score"], BUILD_WEIGHTS[k]] for k in ("ram", "drive") if out[k]["found"]]
    low = min(parts, key=lambda p: p[1])
    return {"build": round(sum(p[1] * p[2] for p in parts) / sum(p[2] for p in parts)), "parts": parts,
            "weakest": low[0] if max(p[1] for p in parts) - low[1] >= EVEN else None}


# -= Address of one part on another ranking site =-
def link(site, kind, name):
    urls = SITES.get(site, (None, {}))[1]
    words = short(name) if kind == "gpu" else re.sub(r"\s+", " ", JUNK.sub(" ", str(name or ""))).strip()
    return urls[kind].format(q=urllib.parse.quote_plus(words)) if kind in urls else ""
