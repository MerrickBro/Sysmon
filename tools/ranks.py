import io
import json
import statistics
import sys
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

# --== BUILD THE RANKINGS LIST ==--
# Reads the Blender Open Data snapshot (CC0) and writes ui/ranks.json: per device the median score and run count

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from parts.ranks import short  # noqa: E402

SNAPSHOT = "https://opendata.blender.org/snapshots/opendata-latest.zip"
SCENES = {"monster", "junkshop", "classroom"}
MIN_RUNS = 3
SKIP = ("eng sample", "zluda", "virtual", "qemu")


# -= The snapshot zip, from a file path or the web =-
def snapshot(src):
    if src and Path(src).exists():
        return zipfile.ZipFile(src)
    req = urllib.request.Request(src or SNAPSHOT, headers={"User-Agent": "Sysmon-ranks"})
    with urllib.request.urlopen(req, timeout=300) as res:
        return zipfile.ZipFile(io.BytesIO(res.read()))


# -= (cpu or gpu, device name, render backend, total score) of one submitted run, or None =-
def run_of(record):
    rows = record.get("data")
    if not isinstance(rows, list) or not rows:
        return None
    scores, kind, name = {}, None, None
    for r in rows:
        scene, info = (r.get("scene") or {}).get("label"), r.get("device_info") or {}
        devices, spm = info.get("compute_devices") or [], (r.get("stats") or {}).get("samples_per_minute")
        if scene not in SCENES or not spm or len({d.get("name") for d in devices}) != 1:
            return None
        scores[scene], kind, name = spm, str(info.get("device_type")), devices[0].get("name")
    if set(scores) != SCENES or not name or any(w in str(name).lower() for w in SKIP):
        return None
    return "cpu" if kind == "CPU" else "gpu", str(name).strip(), kind, sum(scores.values())


# -= Per device the median score on its fastest backend and its run count, fastest first =-
def build(zf):
    found = {"cpu": {}, "gpu": {}}
    for item in zf.namelist():
        if not item.endswith(".jsonl"):
            continue
        with zf.open(item) as f:
            for line in f:
                try:
                    run = run_of(json.loads(line))
                except (ValueError, AttributeError, TypeError):
                    continue
                if run and short(run[1]):
                    spot = found[run[0]].setdefault(short(run[1]).lower(), {"names": {}, "runs": {}})
                    spot["names"][run[1]] = spot["names"].get(run[1], 0) + 1
                    spot["runs"].setdefault(run[2], []).append(run[3])
    out = {"source": "Blender Open Data", "license": "CC0", "date": date.today().isoformat()}
    for kind, devices in found.items():
        rows = []
        for d in devices.values():
            sets = [s for s in d["runs"].values() if len(s) >= MIN_RUNS]
            if sets:
                rows.append([max(d["names"], key=d["names"].get), round(max(statistics.median(s) for s in sets), 1), sum(len(s) for s in d["runs"].values())])
        out[kind] = sorted(rows, key=lambda r: -r[1])
    return out


if __name__ == "__main__":
    data = build(snapshot(sys.argv[1] if len(sys.argv) > 1 else None))
    (ROOT / "ui" / "ranks.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"> {len(data['cpu'])} CPUS, {len(data['gpu'])} GPUS // TOP CPU {data['cpu'][:1]} // TOP GPU {data['gpu'][:1]}")
