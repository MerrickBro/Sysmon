import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SYSMON_DATA", tempfile.mkdtemp())

from parts import drives

# --== HEALTH ==--

text = '\ufeff[{"n":"0","h":"Healthy","m":"ADATA SU650","w":8,"re":0,"we":0},{"n":"1","h":"1","w":null,"re":3,"we":null},{"n":"","h":"Healthy"}]'
got = drives.parse_health(text)
assert set(got) == {"0", "1"} and got["0"]["h"] == "HEALTHY" and got["1"]["h"] == "WARNING" and got["1"]["re"] == 3, got
assert drives.parse_health('{"n":"2","h":"2"}')["2"]["h"] == "UNHEALTHY" and drives.parse_health("") == {} and drives.parse_health("oops") == {}
assert drives.verdict(got["0"], None) == ("GOOD", "ok", 92)
assert drives.verdict(got["0"], 97) == ("GOOD", "ok", 97), "LHM life left wins over Windows wear"
assert drives.verdict({"h": "HEALTHY", "re": 0, "we": 2}, 90)[0] == "CAUTION", "uncorrected errors are a caution"
assert drives.verdict({"h": "HEALTHY"}, 5)[0] == "CAUTION" and drives.verdict(got["1"], None)[0] == "CAUTION"
assert drives.verdict({"h": "UNHEALTHY"}, 99)[0] == "BAD" and drives.verdict(None, None)[0] == "UNKNOWN" and drives.verdict(None, 80)[0] == "GOOD"
print("PASS health")

# --== SPEED TEST ==--

folder = Path(tempfile.mkdtemp())
read, write = drives.run_test(folder / "t.tmp", 64)
assert read > 0 and write > 0, (read, write)
test = drives.SpeedTest()
assert not test.start("nope")["ok"] and not test.start("C:", mb=10 ** 9, folder=folder)["ok"], "too little room must refuse"
letter = (str(folder)[:2] if drives.IS_WIN else "C:").upper()
assert test.start(letter, mb=64, folder=folder)["ok"]
assert not test.start(letter, mb=64, folder=folder)["ok"], "second test while one runs"
for _ in range(600):
    if not test.busy:
        break
    time.sleep(0.05)
view = test.view(letter)
assert not view["busy"] and view["last"]["read"] > 0 and view["last"]["mb"] == 64, view
assert not (folder / drives.TEST_FILE).exists(), "test file left behind"
assert drives.RESULTS.exists()
print(f"PASS speed // {letter} read {view['last']['read']} MB/s write {view['last']['write']} MB/s")

# --== FILES ==--

vols = {"\\device\\harddiskvolume3": "C:", "\\device\\harddiskvolume5": "D:"}
assert drives.dos_path("\\Device\\HarddiskVolume3\\Windows\\a.dll", vols) == ("C:", "C:\\Windows\\a.dll")
assert drives.dos_path("\\Device\\HarddiskVolume33\\x", vols)[0] is None, "volume 33 must not match volume 3"
assert drives.dos_path("D:\\x", {}) == ("D:", "D:\\x")
watch = drives.FileWatch()
watch.names = {1: "\\Device\\HarddiskVolume3\\pagefile.sys", 2: "\\Device\\HarddiskVolume5\\big.pak"}
watch.volumes, watch.at = vols, time.time() - 1
watch.acc = {(10, 1, 0): [4 * 1048576, 0], (11, 2, 0): [9, 0], (12, 7, 8): [100, 50]}
rows = watch.read("C:", {10: "MsMpEng.exe"})
assert [r["file"] for r in rows] == ["C:\\pagefile.sys", "?"] and rows[0]["name"] == "MsMpEng.exe" and rows[0]["read"] > 1e6, rows
assert len(drives.demo_files("C:")) == 4
print("PASS files")

if drives.IS_WIN:
    import ctypes
    if ctypes.windll.shell32.IsUserAnAdmin():
        watch = drives.FileWatch()
        watch.want(True)
        for _ in range(50):
            if watch.status in ("on", "error"):
                break
            time.sleep(0.1)
        assert watch.status == "on", f"file trace {watch.status}"
        target = folder / "readme-probe.bin"
        with open(target, "wb") as f:
            f.write(os.urandom(4 * 1048576))
        deadline, rows = time.time() + 6, []
        while time.time() < deadline:
            with open(target, "rb", buffering=0) as f:
                while f.read(1048576):
                    pass
            time.sleep(0.5)
            rows = watch.read(str(target)[:2].upper(), {os.getpid(): "python.exe"})
            if any("READ" in r["file"].upper() or r["file"].lower().endswith("readme-probe.bin") for r in rows):
                break
        watch.stop()
        print("LIVE FILES " + " // ".join(f"{r['name']} {r['file']} {r['read']}" for r in rows[:6]))
        assert any(r["file"].lower().endswith("readme-probe.bin") for r in rows), "the probe file never showed up"
        print("PASS live files")
    health = drives.Health()
    health.read()
    print(f"LIVE HEALTH {health.disks} {health.error}")
print("DRIVES TEST PASSED")
