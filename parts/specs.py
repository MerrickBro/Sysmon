import base64
import json
import os
import re
import subprocess
import threading
import time

import psutil

from parts.core import IS_WIN, log

# --== VARIABLES ==--

SPEC_TTL = 600
SPEC_TIMEOUT = 40
MEM_TYPES = {18: "DDR", 19: "DDR2", 24: "DDR3", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3", 30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}
MEM_FORMS = {8: "DIMM", 12: "SODIMM"}
MEDIA = {3: "HDD", 4: "SSD", 5: "SCM"}
BUSES = {1: "SCSI", 3: "ATA", 6: "FIBRE", 7: "USB", 8: "RAID", 9: "ISCSI", 10: "SAS", 11: "SATA", 12: "SD", 13: "MMC", 17: "NVME"}
JEDEC = {"04CD": "G.SKILL", "029E": "CORSAIR", "859B": "CRUCIAL", "80CE": "SAMSUNG", "CE00": "SAMSUNG", "80AD": "SK HYNIX", "AD00": "SK HYNIX",
         "802C": "MICRON", "2C00": "MICRON", "0198": "KINGSTON", "9801": "KINGSTON", "04F1": "TEAMGROUP", "0B03": "PATRIOT", "051A": "ADATA"}
VENDORS = (("nvidia", "NVIDIA"), ("advanced micro", "AMD"), ("amd", "AMD"), ("intel", "INTEL"), ("qualcomm", "QUALCOMM"))
SKIP_GPU = re.compile(r"virtual|basic|parsec|remote|mirror|meta|dummy", re.I)
SCRIPT = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$st='root\Microsoft\Windows\Storage'
$o=[ordered]@{}
$o.cpu=@(Get-CimInstance Win32_Processor | Select-Object Name,Manufacturer,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,L2CacheSize,L3CacheSize,SocketDesignation)
$o.gpu=@(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterCompatibility,DriverVersion,@{n='DriverDate';e={if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')}}},CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate)
$o.ram=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,ConfiguredClockSpeed,Manufacturer,PartNumber,DeviceLocator,BankLabel,SMBIOSMemoryType,FormFactor,ConfiguredVoltage)
$o.slots=@(Get-CimInstance Win32_PhysicalMemoryArray | Select-Object MemoryDevices,Use)
$o.disk=@(Get-CimInstance -Namespace $st MSFT_PhysicalDisk | Select-Object DeviceId,FriendlyName,MediaType,BusType,Size,FirmwareVersion,SpindleSpeed)
$o.part=@(Get-CimInstance -Namespace $st MSFT_Partition | Where-Object { $_.DriveLetter -and [int][char]$_.DriveLetter -gt 64 } | Select-Object @{n='Letter';e={[string]$_.DriveLetter}},DiskNumber)
$o.nic=@(Get-CimInstance Win32_NetworkAdapter -Filter 'NetConnectionID IS NOT NULL' | Select-Object Index,NetConnectionID,Name,Speed)
$o.ipcfg=@(Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=TRUE' | Select-Object Index,DefaultIPGateway,DNSServerSearchOrder,DHCPEnabled)
$o.board=@(Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product)
$o.bios=@(Get-CimInstance Win32_BIOS | Select-Object SMBIOSBIOSVersion,@{n='Date';e={if($_.ReleaseDate){$_.ReleaseDate.ToString('yyyy-MM-dd')}}})
$o.os=@(Get-CimInstance Win32_OperatingSystem | Select-Object Caption,BuildNumber)
$o.osver=(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').DisplayVersion
$o | ConvertTo-Json -Depth 4 -Compress
"""

DEMO_RAW = {
    "cpu": [{"Name": "AMD Ryzen 9 5900X 12-Core Processor", "Manufacturer": "AuthenticAMD", "NumberOfCores": 12, "NumberOfLogicalProcessors": 24, "MaxClockSpeed": 3701,
             "L2CacheSize": 6144, "L3CacheSize": 65536, "SocketDesignation": "AM4"}],
    "gpu": [{"Name": "Parsec Virtual Display Adapter", "AdapterCompatibility": "Parsec Cloud, Inc.", "DriverVersion": "0.45.0.0"},
            {"Name": "AMD Radeon RX 6900 XT", "AdapterCompatibility": "Advanced Micro Devices, Inc.", "DriverVersion": "32.0.12011.1036", "DriverDate": "2024-09-26",
             "CurrentHorizontalResolution": 2560, "CurrentVerticalResolution": 1440, "CurrentRefreshRate": 240}],
    "ram": [{"Capacity": 17179869184, "Speed": 3200, "ConfiguredClockSpeed": 3800, "Manufacturer": "04CD", "PartNumber": "F4-3800C14-16GTZN  ", "DeviceLocator": "DIMM_A2",
             "BankLabel": "BANK 1", "SMBIOSMemoryType": 26, "FormFactor": 8, "ConfiguredVoltage": 1450},
            {"Capacity": 17179869184, "Speed": 3200, "ConfiguredClockSpeed": 3800, "Manufacturer": "04CD", "PartNumber": "F4-3800C14-16GTZN  ", "DeviceLocator": "DIMM_B2",
             "BankLabel": "BANK 3", "SMBIOSMemoryType": 26, "FormFactor": 8, "ConfiguredVoltage": 1450}],
    "slots": [{"MemoryDevices": 4, "Use": 3}],
    "disk": [{"DeviceId": "0", "FriendlyName": "Samsung SSD 980 PRO 1TB", "MediaType": 4, "BusType": 17, "Size": 1000204886016, "FirmwareVersion": "5B2QGXA7"},
             {"DeviceId": "1", "FriendlyName": "WDC WD20EZBX-00AYRA0", "MediaType": 3, "BusType": 11, "Size": 2000398934016, "FirmwareVersion": "01.01A01", "SpindleSpeed": 7200},
             {"DeviceId": "2", "FriendlyName": "CT1000MX500SSD1", "MediaType": 4, "BusType": 11, "Size": 1000204886016, "FirmwareVersion": "M3CR046"}],
    "part": [{"Letter": "C", "DiskNumber": 0}, {"Letter": "D", "DiskNumber": 1}, {"Letter": "E", "DiskNumber": 2}],
    "nic": [{"Index": 7, "NetConnectionID": "Ethernet", "Name": "Realtek Gaming 2.5GbE Family Controller", "Speed": 1000000000}],
    "ipcfg": [{"Index": 7, "DefaultIPGateway": ["192.168.178.1", "fe80::1"], "DNSServerSearchOrder": ["192.168.178.1", "1.1.1.1"], "DHCPEnabled": True}],
    "board": [{"Manufacturer": "ASUSTeK COMPUTER INC.", "Product": "ROG STRIX B550-XE GAMING WIFI"}],
    "bios": [{"SMBIOSBIOSVersion": "3405", "Date": "2024-05-01"}],
    "os": [{"Caption": "Microsoft Windows 11 Pro", "BuildNumber": "22631"}],
    "osver": "23H2",
}


# --== HELPERS ==--

# -= One CIM answer as a list, whatever PowerShell made of it =-
def as_list(v):
    return [] if v is None else v if isinstance(v, list) else [v]


# -= Trimmed text, or None when empty or a placeholder =-
def clean(v):
    text = " ".join(str(v).split()) if v is not None else ""
    return None if not text or text.lower() in ("unknown", "undefined", "none", "to be filled by o.e.m.", "default string", "0000") else text


# -= Whole number or None =-
def whole(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# -= Bytes as a sold size: 1 TB, 512 GB, 16 GB =-
def sold(b, binary=False):
    if not b:
        return None
    k = 1024 if binary else 1000
    for unit, step in (("TB", k ** 4), ("GB", k ** 3), ("MB", k ** 2)):
        if b >= step * 0.95:
            v = b / step
            return f"{v:.0f} {unit}" if abs(v - round(v)) < 0.05 or v >= 100 else f"{v:.1f} {unit}"
    return f"{b} B"


# -= Kilobytes of cache as MB or KB =-
def cache(kb):
    kb = whole(kb)
    if not kb:
        return None
    return f"{kb // 1024} MB" if kb >= 1024 and kb % 1024 == 0 else f"{kb / 1024:.1f} MB" if kb >= 1024 else f"{kb} KB"


# -= Bits per second as a link speed =-
def link(bps):
    bps = whole(bps)
    if not bps or bps <= 0 or bps >= 2 ** 63 - 1:
        return None
    g = bps / 1e9
    return f"{g:g} Gbps" if g >= 1 else f"{bps / 1e6:g} Mbps"


# -= Maker name from a vendor string =-
def vendor(text):
    low = (text or "").lower()
    return next((short for key, short in VENDORS if key in low), clean(text))


# -= RAM maker: JEDEC codes to names =-
def ram_maker(code):
    text = clean(code)
    if not text:
        return None
    key = text.upper().replace(" ", "")
    if re.fullmatch(r"[0-9A-F]{4,16}", key):
        return JEDEC.get(key[:4]) or JEDEC.get(key[-4:]) or None
    return text.upper()


# -= NVIDIA's own driver number from the Windows one: 32.0.15.6094 -> 560.94 =-
def nvidia_driver(win):
    digits = re.sub(r"\D", "", win or "")
    return f"{digits[-5:-2]}.{digits[-2:]}" if len(digits) >= 5 else None


# -= The video card that matches the live GPU name, else the first real one =-
def pick_gpu(cards, live):
    real = [g for g in cards if not SKIP_GPU.search(g.get("Name") or "")] or cards
    words = [w for w in re.split(r"\W+", (live or "").lower()) if w]
    match = [g for g in real if words and all(w in (g.get("Name") or "").lower() for w in words)]
    return (match or real or [None])[0]


# -= A titled block of label/value rows, empty rows dropped =-
def block(title, rows):
    rows = [r for r in rows if r and r[1]]
    return {"title": title, "rows": rows} if rows else None


# -= A titled table, empty when it has no rows =-
def grid(title, head, rows):
    return {"title": title, "head": head, "table": [[c or "-" for c in r] for r in rows]} if rows else None


# --== SHAPE ==--

# -= Turn the raw CIM answers into label/value rows for each pop-out =-
def shape(raw, gpu_name=None, fs=None, nic_stats=None):
    fs, nic_stats = fs or {}, nic_stats or {}
    out = {"ready": True, "cpu": [], "board": [], "gpu": [], "display": [], "ram": [], "sticks": [], "disk": {}, "net": {}}
    pages = {"cpu": [], "gpu": [], "ram": [], "fps": [], "disk": {}, "net": {}}

    cpu = (as_list(raw.get("cpu")) or [{}])[0]
    cores, threads = whole(cpu.get("NumberOfCores")), whole(cpu.get("NumberOfLogicalProcessors"))
    count = len(as_list(raw.get("cpu")))
    if cores:
        out["cpu"].append(["CORES", f"{cores * count} CORES // {(threads or cores) * count} THREADS" + (f" // {count} CPUS" if count > 1 else "")])
    if whole(cpu.get("MaxClockSpeed")):
        out["cpu"].append(["BASE CLOCK", f"{whole(cpu['MaxClockSpeed']) / 1000:.2f} GHz"])
    for key, label in (("L2CacheSize", "L2 CACHE"), ("L3CacheSize", "L3 CACHE")):
        if cache(cpu.get(key)):
            out["cpu"].append([label, cache(cpu.get(key))])
    if clean(cpu.get("SocketDesignation")):
        out["cpu"].append(["SOCKET", clean(cpu["SocketDesignation"]).upper()])
    if vendor(cpu.get("Manufacturer")):
        out["cpu"].append(["MAKER", {"AUTHENTICAMD": "AMD", "GENUINEINTEL": "INTEL"}.get(clean(cpu["Manufacturer"]).upper(), vendor(cpu["Manufacturer"]).upper())])

    board = (as_list(raw.get("board")) or [{}])[0]
    bios = (as_list(raw.get("bios")) or [{}])[0]
    osys = (as_list(raw.get("os")) or [{}])[0]
    maker = clean(board.get("Manufacturer"))
    name = " ".join(x for x in (maker and maker.replace("ASUSTeK COMPUTER INC.", "ASUS").replace("Micro-Star International Co., Ltd.", "MSI"), clean(board.get("Product"))) if x)
    if name:
        out["board"].append(["BOARD", name.upper()])
    if clean(bios.get("SMBIOSBIOSVersion")):
        out["board"].append(["BIOS", clean(bios["SMBIOSBIOSVersion"]).upper() + (f" // {bios['Date']}" if clean(bios.get("Date")) else "")])
    if clean(osys.get("Caption")):
        ver = " ".join(x for x in (clean(raw.get("osver")), f"BUILD {osys['BuildNumber']}" if clean(osys.get("BuildNumber")) else None) if x)
        out["board"].append(["WINDOWS", clean(osys["Caption"]).replace("Microsoft ", "").upper() + (f" // {ver.upper()}" if ver else "")])

    card = pick_gpu(as_list(raw.get("gpu")), gpu_name)
    if card:
        brand = vendor(card.get("AdapterCompatibility") or card.get("Name"))
        if brand:
            out["gpu"].append(["MAKER", brand.upper()])
        drv = clean(card.get("DriverVersion"))
        if drv:
            own = nvidia_driver(drv) if brand == "NVIDIA" else None
            out["gpu"].append(["DRIVER", (f"{own} ({drv})" if own else drv) + (f" // {card['DriverDate']}" if clean(card.get("DriverDate")) else "")])
        wide, tall, hz = whole(card.get("CurrentHorizontalResolution")), whole(card.get("CurrentVerticalResolution")), whole(card.get("CurrentRefreshRate"))
        if wide and tall:
            out["display"].append(["MAIN DISPLAY", f"{wide} x {tall}" + (f" @ {hz} Hz" if hz and hz > 1 else "")])
    others = [clean(g.get("Name")) for g in as_list(raw.get("gpu")) if g is not card and clean(g.get("Name")) and not SKIP_GPU.search(g.get("Name"))]
    if others:
        out["gpu"].append(["ALSO FOUND", " // ".join(o.upper() for o in others)])

    sticks = as_list(raw.get("ram"))
    total = sum(whole(x.get("Capacity")) or 0 for x in sticks)
    slots = sum(whole(a.get("MemoryDevices")) or 0 for a in as_list(raw.get("slots")) if whole(a.get("Use")) in (3, None))
    if total:
        out["ram"].append(["INSTALLED", sold(total, binary=True)])
    if sticks:
        first = sticks[0]
        kind = MEM_TYPES.get(whole(first.get("SMBIOSMemoryType")))
        if kind:
            out["ram"].append(["TYPE", kind + (f" {MEM_FORMS[whole(first.get('FormFactor'))]}" if whole(first.get("FormFactor")) in MEM_FORMS else "")])
        now, rated = whole(first.get("ConfiguredClockSpeed")), whole(first.get("Speed"))
        if now or rated:
            out["ram"].append(["SPEED", f"{now or rated} MT/s" + (f" // RATED {rated}" if now and rated and rated != now else "")])
        out["ram"].append(["SLOTS", f"{len(sticks)} OF {max(slots, len(sticks))} USED" if slots else f"{len(sticks)} USED"])
        mv = whole(first.get("ConfiguredVoltage"))
        if mv:
            out["ram"].append(["VOLTAGE", f"{mv / 1000:.2f} V"])
    stick_rows = []
    for x in sticks:
        slot = clean(x.get("DeviceLocator")) or clean(x.get("BankLabel")) or "SLOT"
        bits = [sold(whole(x.get("Capacity")), binary=True), ram_maker(x.get("Manufacturer")), clean(x.get("PartNumber"))]
        out["sticks"].append([slot.upper().replace("_", " "), " // ".join(b for b in bits if b)])
        now, rated = whole(x.get("ConfiguredClockSpeed")), whole(x.get("Speed"))
        stick_rows.append([slot.upper().replace("_", " "), bits[0], bits[1], (bits[2] or "").upper() or None, f"{now or rated} MT/s" if now or rated else None])

    disks = {str(d.get("DeviceId")): d for d in as_list(raw.get("disk"))}
    parts = [(str(p.get("Letter") or "").upper()[:1], str(p.get("DiskNumber"))) for p in as_list(raw.get("part"))]
    drive_rows = []
    for letter, num in parts:
        d = disks.get(num)
        if not re.fullmatch(r"[A-Z]", letter) or not d:
            continue
        rows = []
        if clean(d.get("FriendlyName")):
            rows.append(["MODEL", clean(d["FriendlyName"]).upper()])
        media, bus = MEDIA.get(whole(d.get("MediaType"))), BUSES.get(whole(d.get("BusType")))
        if bus == "NVME" and not media:
            media = "SSD"
        if media or bus:
            rows.append(["TYPE", " ".join(x for x in (bus, media) if x)])
        if sold(whole(d.get("Size"))):
            rows.append(["CAPACITY", sold(whole(d["Size"]))])
        if whole(d.get("SpindleSpeed")) and whole(d["SpindleSpeed"]) < 100000:
            rows.append(["SPINDLE", f"{whole(d['SpindleSpeed'])} RPM"])
        if clean(d.get("FirmwareVersion")):
            rows.append(["FIRMWARE", clean(d["FirmwareVersion"]).upper()])
        if fs.get(letter):
            rows.append(["FILE SYSTEM", fs[letter].upper()])
        mates = [f"{l}:" for l, n in parts if n == num and l != letter and re.fullmatch(r"[A-Z]", l)]
        if mates:
            rows.append(["SAME DRIVE", " ".join(mates)])
        out["disk"][f"{letter}:"] = rows
        drive_rows.append([f"{letter}:", clean(d.get("FriendlyName")) and clean(d["FriendlyName"]).upper(), " ".join(x for x in (bus, media) if x) or None, sold(whole(d.get("Size")))])

    cfgs = {whole(c.get("Index")): c for c in as_list(raw.get("ipcfg"))}
    nic_rows = []
    for n in as_list(raw.get("nic")):
        conn = clean(n.get("NetConnectionID"))
        if not conn:
            continue
        c, st = cfgs.get(whole(n.get("Index")), {}), nic_stats.get(conn) or {}
        rows = []
        if clean(n.get("Name")):
            rows.append(["ADAPTER", clean(n["Name"]).upper()])
        speed = link(st["speed"] * 1e6) if st.get("speed") else link(n.get("Speed"))
        if speed:
            rows.append(["LINK SPEED", speed])
        if st.get("duplex"):
            rows.append(["DUPLEX", st["duplex"]])
        if st.get("mtu"):
            rows.append(["MTU", str(st["mtu"])])
        gw = [g for g in as_list(c.get("DefaultIPGateway")) if ":" not in str(g)]
        if gw:
            rows.append(["GATEWAY", gw[0]])
        dns = [d for d in as_list(c.get("DNSServerSearchOrder")) if ":" not in str(d)]
        if dns:
            rows.append(["DNS", " // ".join(dns[:2])])
        if c.get("DHCPEnabled") is not None:
            rows.append(["ADDRESS", "AUTOMATIC (DHCP)" if c["DHCPEnabled"] else "FIXED"])
        out["net"][conn] = rows
        nic_rows.append([conn.upper(), clean(n.get("Name")) and clean(n["Name"]).upper(), speed])

    cpu_name = clean(cpu.get("Name"))
    pages["cpu"] = [block("PROCESSOR", [["NAME", cpu_name and cpu_name.upper()], *out["cpu"]]),
                    block("BOARD AND SYSTEM", out["board"])]
    gpu_name_row = ["NAME", clean(card.get("Name")).upper() if card and clean(card.get("Name")) else None]
    pages["gpu"] = [block("CARD", [gpu_name_row, *[r for r in out["gpu"] if r[0] != "ALSO FOUND"]]),
                    block("DISPLAY", out["display"]),
                    grid("ALL GRAPHICS ADAPTERS", ["NAME", "DRIVER", "DATE"],
                         [[clean(g.get("Name")) and clean(g["Name"]).upper(), clean(g.get("DriverVersion")), clean(g.get("DriverDate"))] for g in as_list(raw.get("gpu")) if clean(g.get("Name"))])]
    pages["ram"] = [block("SUMMARY", out["ram"]), grid("STICKS", ["SLOT", "SIZE", "MAKER", "PART", "SPEED"], stick_rows)]
    pages["fps"] = [block("DISPLAY", [["GRAPHICS", gpu_name_row[1]], *out["display"]])]
    every_drive = grid("ALL DRIVES", ["LETTER", "MODEL", "TYPE", "SIZE"], drive_rows)
    for letter, rows in out["disk"].items():
        pages["disk"][letter] = [block("DRIVE", rows), every_drive]
    every_nic = grid("ALL ADAPTERS", ["CONNECTION", "ADAPTER", "LINK"], nic_rows)
    for conn, rows in out["net"].items():
        link_rows = [r for r in rows if r[0] in ("ADAPTER", "LINK SPEED", "DUPLEX", "MTU")]
        pages["net"][conn] = [block("ADAPTER", link_rows), block("ADDRESSING", [r for r in rows if r not in link_rows]), every_nic]
    drop = lambda secs: [x for x in secs if x]
    out["pages"] = {k: ({n: drop(v) for n, v in p.items()} if isinstance(p, dict) else drop(p)) for k, p in pages.items()}
    return out


# --== COLLECT ==--

class Specs:
    def __init__(self, demo=False):
        self.demo = demo
        self.raw = DEMO_RAW if demo else None
        self.error = None
        self.at = time.time() if demo else 0
        self.busy = False
        self.lock = threading.Lock()

    # -= Ask Windows once, in the background =-
    def start(self):
        if self.demo or not IS_WIN:
            return
        with self.lock:
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self.read, daemon=True).start()

    # -= Run the hidden PowerShell read =-
    def read(self):
        started = time.time()
        try:
            shell = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
            code = base64.b64encode(SCRIPT.encode("utf-16-le")).decode()
            done = subprocess.run([shell if os.path.exists(shell) else "powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
                                  capture_output=True, timeout=SPEC_TIMEOUT, creationflags=0x08000000)
            text = done.stdout.decode("utf-8", "replace").strip().lstrip("\ufeff")
            self.raw = json.loads(text[text.find("{"):]) if "{" in text else {}
            self.error = None if self.raw else "NO ANSWER FROM WINDOWS"
            log(f"SPECS READ IN {time.time() - started:.1f}s")
        except Exception as err:
            self.error = "COULD NOT READ SPECS"
            log(f"SPECS FAILED: {err!r}")
        finally:
            self.at = time.time()
            self.busy = False

    # -= Rows for the UI, with live link speed and file systems =-
    def view(self, gpu_name=None):
        if not self.demo and IS_WIN and (not self.at or time.time() - self.at > SPEC_TTL):
            self.start()
        if self.raw is None:
            return {"ready": False, "error": None if IS_WIN or self.demo else "SPECS NEED WINDOWS"}
        fs, stats = {}, {}
        try:
            fs = {p.mountpoint[:1].upper(): p.fstype for p in psutil.disk_partitions(all=False) if p.mountpoint[:1].isalpha() and p.fstype}
            for name, st in psutil.net_if_stats().items():
                stats[name] = {"speed": st.speed or None, "mtu": st.mtu or None,
                               "duplex": {psutil.NIC_DUPLEX_FULL: "FULL", psutil.NIC_DUPLEX_HALF: "HALF"}.get(st.duplex)}
        except Exception:
            pass
        if self.demo:
            fs = {"C": "NTFS", "D": "NTFS", "E": "exFAT"}
            stats = {"Ethernet": {"speed": 2500, "mtu": 1500, "duplex": "FULL"}}
        return {**shape(self.raw, gpu_name, fs, stats), "error": self.error}
