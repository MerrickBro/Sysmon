import copy
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parts.core import IS_WIN
from parts.specs import DEMO_RAW, Specs, as_list, cache, link, nvidia_driver, pick_gpu, ram_maker, shape, sold, stick_slots

# --== HELPERS ==--

assert sold(1000204886016) == "1 TB", sold(1000204886016)
assert sold(500107862016) == "500 GB", sold(500107862016)
assert sold(17179869184, binary=True) == "16 GB"
assert sold(1.5 * 1024 ** 4, binary=True) == "1.5 TB"
assert cache(65536) == "64 MB" and cache(512) == "512 KB" and cache(1536) == "1.5 MB" and cache(None) is None
assert link(2500000000) == "2.5 Gbps" and link(100000000) == "100 Mbps" and link(9223372036854775807) is None and link(0) is None
assert nvidia_driver("32.0.15.6094") == "560.94"
assert ram_maker("04CD") == "G.SKILL" and ram_maker("Kingston") == "KINGSTON" and ram_maker("ABCD") is None and ram_maker("Unknown") is None
assert ram_maker("Unknown", "CMK32GX4M2B3200C18") == "CORSAIR" and ram_maker(None, "F4-3600C16-16GVKC") == "G.SKILL" and ram_maker("029E", "X") == ram_maker("029E") and ram_maker("", "M378A2K43CB1") is None
msi = [{"DeviceLocator": "DIMM 1", "BankLabel": "P0 CHANNEL A"}, {"DeviceLocator": "DIMM 1", "BankLabel": "P0 CHANNEL B"}]
assert stick_slots(msi) == ["CHANNEL A // DIMM 1", "CHANNEL B // DIMM 1"], stick_slots(msi)
assert stick_slots([{"DeviceLocator": "DIMM_A2", "BankLabel": "BANK 1"}, {"DeviceLocator": "DIMM_B2", "BankLabel": "BANK 3"}]) == ["DIMM A2", "DIMM B2"]
assert stick_slots([{"DeviceLocator": "DIMM 1"}, {"DeviceLocator": "DIMM 1"}]) == ["DIMM 1 #1", "DIMM 1 #2"] and stick_slots([{}]) == ["SLOT"]
assert as_list(None) == [] and as_list({"a": 1}) == [{"a": 1}]
assert pick_gpu(DEMO_RAW["gpu"], "RX 6900 XT")["Name"] == "AMD Radeon RX 6900 XT"
assert pick_gpu(DEMO_RAW["gpu"], None)["Name"] == "AMD Radeon RX 6900 XT", "virtual adapters are skipped"

# --== SHAPE ==--

rows = lambda list_: dict(list_)
v = shape(DEMO_RAW, "RX 6900 XT", {"C": "NTFS"}, {"Ethernet": {"speed": 2500, "mtu": 1500}})
assert rows(v["cpu"])["CORES"] == "12 CORES // 24 THREADS", v["cpu"]
assert rows(v["cpu"])["MAKER"] == "AMD"
assert rows(v["board"])["BOARD"].startswith("ASUS ROG STRIX"), v["board"]
assert rows(v["ram"])["SLOTS"] == "2 OF 4 USED" and rows(v["ram"])["TYPE"] == "DDR4 DIMM", v["ram"]
assert rows(v["ram"])["SPEED"] == "3800 MT/s // RATED 3200"
assert v["sticks"][0] == ["DIMM A2", "16 GB // G.SKILL // F4-3800C14-16GTZN"], v["sticks"]
assert rows(v["disk"]["C:"])["TYPE"] == "NVME SSD" and rows(v["disk"]["C:"])["FILE SYSTEM"] == "NTFS", v["disk"]
assert rows(v["disk"]["D:"])["SPINDLE"] == "7200 RPM"
assert rows(v["net"]["Ethernet"])["LINK SPEED"] == "2.5 Gbps", v["net"]
assert rows(v["display"])["MAIN DISPLAY"] == "2560 x 1440 @ 240 Hz"
assert "PARSEC" not in str(v["gpu"]), "virtual adapters stay out of the list"
pg = v["pages"]
titles = lambda secs: [x["title"] for x in secs]
assert titles(pg["cpu"]) == ["PROCESSOR", "CACHE", "BOARD AND FIRMWARE", "WINDOWS"] and pg["cpu"][0]["rows"][0][0] == "NAME", pg["cpu"]
sec = lambda secs, t: dict(next(x for x in secs if x["title"] == t)["rows"])
assert sec(pg["cpu"], "CACHE")["L1 CACHE"] == "768 KB" and sec(pg["cpu"], "PROCESSOR")["FAMILY"] == "25 // MODEL 33 // STEPPING 0"
assert sec(pg["cpu"], "BOARD AND FIRMWARE")["SECURE BOOT"] == "ON" and sec(pg["cpu"], "BOARD AND FIRMWARE")["TPM"] == "2.0 // AMD"
assert "SYSTEM" not in sec(pg["cpu"], "BOARD AND FIRMWARE"), "placeholder system names stay out"
assert sec(pg["cpu"], "WINDOWS")["VERSION"] == "23H2 // BUILD 22631.4602", pg["cpu"][3]
assert titles(pg["ram"]) == ["SUMMARY", "STICKS"] and pg["ram"][1]["head"] == ["SLOT", "SIZE", "MAKER", "PART", "SPEED", "RANK"], pg["ram"]
assert pg["ram"][1]["table"][0] == ["DIMM A2", "16 GB", "G.SKILL", "F4-3800C14-16GTZN", "3800 MT/s", "DUAL"], pg["ram"][1]
assert sec(pg["ram"], "SUMMARY")["MAX SUPPORTED"] == "128 GB" and sec(pg["ram"], "SUMMARY")["ECC"] == "NO"
assert titles(pg["gpu"]) == ["CARD", "DISPLAY", "SCREENS", "ALL GRAPHICS ADAPTERS"] and len(pg["gpu"][3]["table"]) == 2, pg["gpu"]
assert pg["gpu"][3]["table"][0][2] == "-", "missing cells show a dash"
assert pg["gpu"][2]["table"][0] == ["ROG PG27AQN", "ASUS", "27 IN", "2023"], pg["gpu"][2]
assert sec(pg["gpu"], "CARD")["PCI ID"] == "VEN 1002 // DEV 73BF"
assert titles(pg["disk"]["C:"]) == ["DRIVE", "VOLUME", "ALL DRIVES"] and [r[0] for r in pg["disk"]["C:"][2]["table"]] == ["C:", "D:", "E:"]
assert sec(pg["disk"]["C:"], "DRIVE")["ROLE"] == "BOOT + SYSTEM" and sec(pg["disk"]["C:"], "VOLUME")["LABEL"] == "WINDOWS"
assert sec(pg["disk"]["D:"], "DRIVE")["HEALTH"] == "WARNING" and sec(pg["disk"]["E:"], "VOLUME")["FILE SYSTEM"] == "EXFAT"
assert titles(pg["net"]["Ethernet"]) == ["ADAPTER", "ADDRESSING", "ALL ADAPTERS"], pg["net"]
assert sec(pg["net"]["Ethernet"], "ADDRESSING")["IPV4"] == "192.168.178.42 // 255.255.255.0"
assert titles(pg["net"]["Wi-Fi"]) == ["ADAPTER", "WI-FI", "ALL ADAPTERS"] and sec(pg["net"]["Wi-Fi"], "WI-FI")["NETWORK"] == "HomeNet", pg["net"]["Wi-Fi"]
assert shape(DEMO_RAW, None, {}, {}, {"C": (1000, 250)})["pages"]["disk"]["C:"][1]["rows"][-1] == ["FREE", "250 B // 25%"], "live free space wins"
assert dict(pg["fps"][0]["rows"])["GRAPHICS"] == "AMD RADEON RX 6900 XT", pg["fps"]
assert shape({})["pages"]["cpu"] == [] and shape({})["pages"]["disk"] == {}, "empty answers make no sections"

# --== ODD ANSWERS ==--

one = copy.deepcopy(DEMO_RAW)
one["ram"] = one["ram"][0]
one["cpu"] = one["cpu"][0]
one["part"] = [{"Letter": "C", "DiskNumber": 0}, {"Letter": "F", "DiskNumber": 0}, {"Letter": "\u0000", "DiskNumber": 1}]
one["gpu"] = {"Name": "NVIDIA GeForce RTX 4070", "AdapterCompatibility": "NVIDIA", "DriverVersion": "32.0.15.6094"}
w = shape(one, "RTX 4070")
assert rows(w["ram"])["SLOTS"] == "1 OF 4 USED", w["ram"]
assert rows(w["gpu"])["DRIVER"] == "560.94 (32.0.15.6094)", w["gpu"]
assert rows(w["disk"]["C:"])["SAME DRIVE"] == "F:" and "\u0000:" not in w["disk"], w["disk"]
assert shape({})["ready"] is True and shape({})["cpu"] == []

demo = Specs(demo=True).view("RX 6900 XT")
assert demo["ready"] and demo["disk"]["E:"] and demo["error"] is None

# --== REAL WINDOWS ==--

if IS_WIN:
    real = Specs()
    real.start()
    end = time.time() + 60
    while real.raw is None and time.time() < end:
        time.sleep(0.25)
    view = real.view()
    print("REAL SPECS", {k: view[k] for k in ("cpu", "board", "ram", "disk")})
    assert view["ready"] and not view["error"], view
    assert view["cpu"] and any(k == "CORES" for k, _ in view["cpu"]), view["cpu"]
    assert "C:" in view["disk"] and view["disk"]["C:"], view["disk"]
    for k, p in view["pages"].items():
        for n, secs in (p.items() if isinstance(p, dict) else [("", p)]):
            print("REAL PAGE", k, n, [(x["title"], len(x.get("rows") or x.get("table") or [])) for x in secs])
    assert [x["title"] for x in view["pages"]["cpu"]][:2] == ["PROCESSOR", "CACHE"] and "WINDOWS" in [x["title"] for x in view["pages"]["cpu"]], view["pages"]["cpu"]

print("SPECS OK")
