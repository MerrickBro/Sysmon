import io
import json
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ["SYSMON_DATA"] = tempfile.mkdtemp()

import monitor
from parts import bench, ranks
import ranks as builder

# --== FINDING A PART ==--

GPUS = [["NVIDIA GeForce RTX 4090", 12000, 900], ["AMD Radeon RX 6900 XT", 3500, 200], ["NVIDIA GeForce GTX 1660 Ti", 900, 300], ["NVIDIA GeForce GTX 1660 SUPER", 884, 400],
        ["NVIDIA GeForce GTX 1660", 800, 350], ["Intel UHD Graphics 630", 40, 100]] + [[f"Filler GPU {i}", 30 - i, 5] for i in range(1, 9)]
CPUS = [["AMD Ryzen 9 5900X 12-Core Processor", 298.4, 2210], ["Intel Core i7-9700K CPU @ 3.60GHz", 143, 800], ["AMD Ryzen 7 2700X Eight-Core Processor", 142, 1932],
        ["AMD Ryzen 5 3600 6-Core Processor", 141, 3000]] + [[f"Filler CPU {i}", 100 - i, 10] for i in range(1, 9)]
assert ranks.short("AMD Ryzen 7 2700X Eight-Core Processor") == "Ryzen 7 2700X" and ranks.short("Intel(R) Core(TM) i7-9700K CPU @ 3.60GHz") == "Core i7-9700K"
assert ranks.find(GPUS, "NVIDIA GeForce GTX 1660 SUPER") == 3 and ranks.find(GPUS, "GeForce GTX 1660") == 4 and ranks.find(GPUS, "GTX 1660 Ti") == 2, "SUPER, TI and plain are different cards"
assert ranks.find(GPUS, "RX 6900 XT") == 1 and ranks.find(GPUS, "Radeon RX 6900") is None and ranks.find(GPUS, "") is None and ranks.find(GPUS, "Some Graphics") is None
assert ranks.find(CPUS, "Ryzen 7 2700X") == 2 and ranks.find(CPUS, "AMD Ryzen 7 2700") is None
p = ranks.place(CPUS, "AMD Ryzen 7 2700X Eight-Core Processor")
assert p["found"] and p["rank"] == 3 and p["of"] == 12 and p["score"] == 142 and p["runs"] == 1932, p
assert p["slower"] == round(3080 / (2210 + 800 + 3000 + 80) * 100) and [n["rank"] for n in p["near"]] == [2, 3, 4] and p["near"][1]["me"], p
assert len(p["hist"]) == 60 and max(p["hist"]) == 1 and 0 <= p["at"] < 60 and p["hist"][p["at"]] > 0
assert ranks.place(CPUS, "Filler CPU 8")["slower"] == 0 and ranks.place(CPUS, "Ryzen 9 5900X")["rank"] == 1
assert ranks.place(CPUS, "Pentium 4") == {"name": "Pentium 4", "found": False}
print("FINDING PARTS OK")


# --== RAM ==--

assert ranks.ram_facts([["INSTALLED", "32 GB"], ["TYPE", "DDR4 DIMM"], ["SPEED", "3800 MT/s // RATED 3200"]]) == (32, "DDR4", 3800)
assert ranks.ram_facts(None) == (0, "", 0) and ranks.ram_place(0, "", 0) == {"found": False}
r = ranks.ram_place(32, "DDR4", 3800)
assert r["tier"] == "HIGH" and r["size_at"] == 0.6 and 0.7 < r["speed_at"] < 0.8 and (r["lo"], r["hi"]) == (2133, 4400), r
assert ranks.ram_place(8, "DDR4", 2133)["tier"] == "ENTRY" and ranks.ram_place(128, "DDR5", 8000)["tier"] == "TOP" and ranks.ram_place(16, "DDR5", 6000)["tier"] == "MID"
assert ranks.ram_place(16, "", 0)["speed_at"] is None and ranks.ram_place(512, "DDR5", 9999)["size_at"] == 1
print("RAM SCALES OK")


# --== THE LIST ==--

good = {"source": "Blender Open Data", "date": "2026-12-14", "cpu": CPUS, "gpu": GPUS}
assert ranks.valid(good) and not ranks.valid({**good, "date": "soon"}) and not ranks.valid({**good, "cpu": CPUS[:3]}) and not ranks.valid({**good, "gpu": [["x", -1, 2]] * 12})
assert not ranks.valid({**good, "gpu": [["x", 5, "many"]] * 12}) and not ranks.valid([]) and not ranks.valid({**good, "cpu": [["n" * 200, 5, 5]] * 12})
ranks.CACHE.clear()
shipped = ranks.UI_DIR / ranks.FILE
if shipped.exists():
    have = json.loads(shipped.read_text(encoding="utf-8"))
    assert ranks.valid(have) and len(have["cpu"]) > 100 and len(have["gpu"]) > 100 and have.get("license") == "CC0", "the shipped list is real and complete"
    assert ranks.load()["date"] == have["date"]
ranks.CACHE.clear()
newer = {**good, "date": "2099-01-01"}
assert ranks.update(lambda url: json.dumps(newer)) == {"ok": True, "changed": True, "date": "2099-01-01"} and (ranks.DATA_DIR / ranks.FILE).exists()
assert ranks.load()["date"] == "2099-01-01" and ranks.load()["cpu"][0][0].startswith("AMD Ryzen 9"), "the newer list wins and is sorted fastest first"
assert ranks.update(lambda url: json.dumps(good)) == {"ok": True, "changed": False, "date": "2099-01-01"}, "an older list never replaces a newer one"
assert ranks.update(lambda url: "<html>")["error"] == "COULD NOT REACH THE LIST" and ranks.update(lambda url: json.dumps({"date": "2099-02-02"}))["error"] == "THE LIST LOOKS WRONG"
assert ranks.LIST_URL.startswith("https://raw.githubusercontent.com/MerrickBro/Sysmon/"), "UPDATE LIST only talks to the Sysmon repository"
v = ranks.view("AMD Ryzen 7 2700X Eight-Core Processor", "NVIDIA GeForce GTX 1660 SUPER", [["INSTALLED", "16 GB"], ["TYPE", "DDR4 DIMM"], ["SPEED", "3200 MT/s"]])
assert v["cpu"]["found"] and v["gpu"]["found"] and v["build"] == round((v["cpu"]["slower"] * 35 + v["gpu"]["slower"] * 35 + v["ram"]["score"] * 15) / 85) and [p[0] for p in v["parts"]] == ["CPU", "GPU", "RAM"] and not v["drive"]["found"] and v["ram"]["gb"] == 16 and v["date"] == "2099-01-01", v
assert ranks.view("Pentium 4", "NVIDIA GeForce GTX 1660 SUPER")["build"] is None
assert ranks.link("passmark", "cpu", "AMD Ryzen 7 2700X Eight-Core Processor") == "https://www.cpubenchmark.net/cpu.php?cpu=AMD+Ryzen+7+2700X"
assert ranks.link("passmark", "gpu", "NVIDIA GeForce GTX 1660 SUPER") == "https://www.videocardbenchmark.net/gpu.php?gpu=GeForce+GTX+1660+SUPER"
assert ranks.link("geekbench", "cpu", "Ryzen 9 5900X").endswith("search?q=Ryzen+9+5900X") and ranks.link("nope", "cpu", "x") == "" and ranks.link("3dmark", "gpu", "x").endswith("best-gpus")
nvme, hdd = [["MODEL", "SAMSUNG SSD 980 PRO 1TB"], ["TYPE", "NVME SSD"], ["CAPACITY", "1 TB"]], [["TYPE", "SATA HDD"]]
assert ranks.drive_place(nvme)["tier"] == "TOP" and ranks.drive_place([["TYPE", "SATA SSD"]])["tier"] == "HIGH" and ranks.drive_place(hdd)["tier"] == "ENTRY" and not ranks.drive_place([["TYPE", "USB"]])["found"]
assert ranks.drive_place(hdd, write=120)["score"] > ranks.drive_place(hdd)["score"] and ranks.drive_place(nvme, write=45)["tier"] == "ENTRY", "a measured write speed beats the type"
assert ranks.drive_place([], write=5000)["score"] == 100 and ranks.drive_place(None, write=1)["score"] == 0
w = ranks.view("AMD Ryzen 7 2700X Eight-Core Processor", "NVIDIA GeForce GTX 1660 SUPER", [["INSTALLED", "16 GB"], ["TYPE", "DDR4 DIMM"], ["SPEED", "3200 MT/s"]], nvme)
assert [p[0] for p in w["parts"]] == ["CPU", "GPU", "RAM", "DRIVE"] and sum(p[2] for p in w["parts"]) == 100 and w["weakest"] == min(w["parts"], key=lambda p: p[1])[0], w
same = {"cpu": {"found": True, "slower": 60}, "gpu": {"found": True, "slower": 55}, "ram": {"found": True, "score": 58}, "drive": {"found": False}}
assert ranks.build(same)["weakest"] is None and ranks.build(same)["build"] == round((60 * 35 + 55 * 35 + 58 * 15) / 85)
print("THE LIST OK")


# --== OFF BY DEFAULT ==--

assert monitor.DEFAULT_CONFIG["rankings"] is False and "rankings" in monitor.EDITABLE and "rankings" not in monitor.PROFILE_KEYS
monitor.CFG["rankings"] = False
assert monitor.ranks_view() == {"off": True} and monitor.ranks_post({"act": "update"}) == {"ok": False, "error": "RANKINGS ARE OFF"}, "off means no list and no web"
monitor.CFG["rankings"] = True
monitor.STATE["stats"] = {"cpu": {"name": "Ryzen 9 5900X"}, "gpu": {"name": "RX 6900 XT"}}
got = monitor.ranks_view()
assert got["cpu"]["rank"] == 1 and got["gpu"]["found"] and [s[0] for s in got["sites"]] == ["geekbench", "passmark", "3dmark"], got
assert monitor.ranks_post({"act": "open", "site": "geekbench", "kind": "gpu"})["url"].endswith("q=RX+6900+XT") and not monitor.ranks_post({"act": "open", "site": "x"})["ok"]
assert monitor.ranks_post({"act": "test"}) == {"ok": True} and monitor.ranks_post({"act": "test"}) == {"ok": False, "error": "ALREADY RUNNING"} and monitor.ranks_view()["test"]["running"]
for _ in range(60):
    if not bench.NOW["running"]:
        break
    time.sleep(0.1)
seen = monitor.ranks_view()
assert seen["test"]["last"]["cpu_all"] == bench.DEMO["cpu_all"] and seen["drive"]["write"] == 1840 and not (ranks.DATA_DIR / bench.FILE).exists(), "a demo test stays in memory"
monitor.CFG["rankings"] = False
print("RANKINGS SWITCH OK")


# --== QUICK TEST ==--

got = bench.measure(str(ranks.DATA_DIR), mb=8, seconds=0.2)
assert got["cpu1"] > 0 and got["cpu_all"] > 0 and got["ram"] > 0 and got["threads"] >= 1 and (got["drive"] is None or got["drive"] > 0), got
assert not [f for f in os.listdir(ranks.DATA_DIR) if f.endswith(".tmp")], "the test file is removed"
assert bench.write(str(ranks.DATA_DIR), 2**40) is None, "no write when the drive is short of room"
assert bench.start(folder=ranks.DATA_DIR, mb=4, seconds=0.1)
for _ in range(100):
    if not bench.NOW["running"]:
        break
    time.sleep(0.1)
assert len(bench.history()) == 1 and bench.view()["last"]["at"] > 0 and bench.view()["before"] is None
print("QUICK TEST OK", got)


# --== BUILDING THE LIST ==--

def sample(kind, name, scores, devices=1):
    return {"data": [{"scene": {"label": s}, "device_info": {"device_type": kind, "compute_devices": [{"name": name, "type": kind}] * devices}, "stats": {"samples_per_minute": v}}
                     for s, v in zip(("monster", "junkshop", "classroom"), scores)]}
lines = [sample("CPU", "AMD Ryzen 7 2700X Eight-Core Processor", (60, 40, 30 + i)) for i in range(5)] + [sample("OPTIX", "NVIDIA GeForce GTX 1660 SUPER", (400, 300, 180 + i)) for i in range(3)]
lines += [sample("CPU", "Rare CPU", (1, 1, 1)), sample("CUDA", "Two Cards", (9, 9, 9), devices=1) | {"data": []}, {"data": sample("CPU", "Half Run", (5, 5, 5))["data"][:2]}, {"nope": 1}]
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("opendata-2026-12-14/opendata.jsonl", "\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
    z.writestr("opendata-2026-12-14/LICENSE.txt", "CC0")
made = builder.build(zipfile.ZipFile(io.BytesIO(buf.getvalue())))
assert made["cpu"] == [["AMD Ryzen 7 2700X Eight-Core Processor", 132, 5]] and made["gpu"] == [["NVIDIA GeForce GTX 1660 SUPER", 881, 3]] and made["license"] == "CC0", made
print("LIST BUILDER OK")
