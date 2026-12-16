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
PLACEHOLDERS = ("unknown", "undefined", "none", "to be filled by o.e.m.", "default string", "0000", "system manufacturer", "system product name", "system version", "rev x.0x", "x.x")
ARCH = {0: "X86", 5: "ARM", 9: "X64", 12: "ARM64"}
HEALTH = {0: "HEALTHY", 1: "WARNING", 2: "UNHEALTHY"}
STYLE = {1: "MBR", 2: "GPT"}
MEDIUM = {9: "WI-FI", 10: "BLUETOOTH", 14: "ETHERNET", 18: "BLUETOOTH", 19: "WI-FI"}
PART_MAKERS = (("CM", "CORSAIR"), ("F4-", "G.SKILL"), ("F5-", "G.SKILL"), ("KF", "KINGSTON"), ("KHX", "KINGSTON"), ("HX", "KINGSTON"), ("BL", "CRUCIAL"), ("CT", "CRUCIAL"), ("TF", "TEAMGROUP"), ("TLZ", "TEAMGROUP"), ("PV", "PATRIOT"), ("AX4U", "ADATA"), ("AX5U", "ADATA"))
PNP_MAKERS = {"AUS": "ASUS", "DEL": "DELL", "SAM": "SAMSUNG", "GSM": "LG", "AOC": "AOC", "BNQ": "BENQ", "ACR": "ACER", "MSI": "MSI", "HPN": "HP", "LEN": "LENOVO", "GBT": "GIGABYTE", "VSC": "VIEWSONIC", "AUO": "AU OPTRONICS", "BOE": "BOE", "SHP": "SHARP", "LGD": "LG DISPLAY"}
SKIP_GPU = re.compile(r"virtual|basic|parsec|remote|mirror|meta|dummy", re.I)
SCRIPT = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$st='root\Microsoft\Windows\Storage'
$txt={param($a) (($a | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }) -join '')}
$o=[ordered]@{}
$o.cpu=@(Get-CimInstance Win32_Processor | Select-Object Name,Manufacturer,NumberOfCores,NumberOfEnabledCore,NumberOfLogicalProcessors,MaxClockSpeed,L2CacheSize,L3CacheSize,SocketDesignation,Caption,Architecture,VirtualizationFirmwareEnabled)
$o.l1=@(Get-CimInstance Win32_CacheMemory | Where-Object { $_.Level -eq 3 } | Select-Object InstalledSize)
$o.gpu=@(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterCompatibility,VideoProcessor,DriverVersion,@{n='DriverDate';e={if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')}}},CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate,MaxRefreshRate,CurrentBitsPerPixel,PNPDeviceID)
$o.mon=@(Get-CimInstance -Namespace root\wmi WmiMonitorID | ForEach-Object { [pscustomobject]@{Key=$_.InstanceName;Name=(& $txt $_.UserFriendlyName);Maker=(& $txt $_.ManufacturerName);Year=$_.YearOfManufacture} })
$o.monsize=@(Get-CimInstance -Namespace root\wmi WmiMonitorBasicDisplayParams | Select-Object @{n='Key';e={$_.InstanceName}},MaxHorizontalImageSize,MaxVerticalImageSize)
$o.ram=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,ConfiguredClockSpeed,Manufacturer,PartNumber,DeviceLocator,BankLabel,SMBIOSMemoryType,FormFactor,ConfiguredVoltage,DataWidth,TotalWidth,Attributes)
$o.slots=@(Get-CimInstance Win32_PhysicalMemoryArray | Select-Object MemoryDevices,Use,MaxCapacityEx)
$o.disk=@(Get-CimInstance -Namespace $st MSFT_PhysicalDisk | Select-Object DeviceId,FriendlyName,MediaType,BusType,Size,FirmwareVersion,SpindleSpeed,HealthStatus,LogicalSectorSize,PhysicalSectorSize)
$o.dk=@(Get-CimInstance -Namespace $st MSFT_Disk | Select-Object Number,PartitionStyle,IsBoot,IsSystem,NumberOfPartitions)
$o.part=@(Get-CimInstance -Namespace $st MSFT_Partition | Where-Object { $_.DriveLetter -and [int][char]$_.DriveLetter -gt 64 } | Select-Object @{n='Letter';e={[string]$_.DriveLetter}},DiskNumber)
$o.vol=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2 OR DriveType=3' | Select-Object DeviceID,VolumeName,FileSystem,Size,FreeSpace)
$o.nic=@(Get-CimInstance Win32_NetworkAdapter -Filter 'NetConnectionID IS NOT NULL' | Select-Object Index,NetConnectionID,Name,Manufacturer,Speed)
$o.na=@(Get-CimInstance -Namespace root\StandardCimv2 MSFT_NetAdapter | Select-Object Name,DriverVersionString,DriverDate,DriverProvider,NdisPhysicalMedium)
$o.ipcfg=@(Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=TRUE' | Select-Object Index,IPAddress,IPSubnet,DefaultIPGateway,DNSServerSearchOrder,DHCPEnabled,DHCPServer,DNSDomain)
$o.wifi=((netsh wlan show interfaces) -join "`n")
$o.board=@(Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product,Version)
$o.bios=@(Get-CimInstance Win32_BIOS | Select-Object Manufacturer,SMBIOSBIOSVersion,SMBIOSMajorVersion,SMBIOSMinorVersion,@{n='Date';e={if($_.ReleaseDate){$_.ReleaseDate.ToString('yyyy-MM-dd')}}})
$o.cs=@(Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model,HypervisorPresent)
$o.os=@(Get-CimInstance Win32_OperatingSystem | Select-Object Caption,BuildNumber,OSArchitecture,@{n='Installed';e={if($_.InstallDate){$_.InstallDate.ToString('yyyy-MM-dd')}}})
$cv=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
$o.osver=$cv.DisplayVersion
$o.ubr=$cv.UBR
$o.fw=$env:firmware_type
$o.sb=$null
try { $o.sb=Confirm-SecureBootUEFI -ErrorAction Stop } catch { }
$o.tpm=@(Get-CimInstance -Namespace root\cimv2\Security\MicrosoftTpm Win32_Tpm | Select-Object SpecVersion,ManufacturerIdTxt)
$o | ConvertTo-Json -Depth 4 -Compress
"""

DEMO_RAW = {
    "cpu": [{"Name": "AMD Ryzen 9 5900X 12-Core Processor", "Manufacturer": "AuthenticAMD", "NumberOfCores": 12, "NumberOfLogicalProcessors": 24, "MaxClockSpeed": 3701,
             "L2CacheSize": 6144, "L3CacheSize": 65536, "SocketDesignation": "AM4", "Caption": "AMD64 Family 25 Model 33 Stepping 0", "Architecture": 9,
             "VirtualizationFirmwareEnabled": True, "NumberOfEnabledCore": 12}],
    "l1": [{"InstalledSize": 768}],
    "gpu": [{"Name": "Parsec Virtual Display Adapter", "AdapterCompatibility": "Parsec Cloud, Inc.", "DriverVersion": "0.45.0.0"},
            {"Name": "AMD Radeon RX 6900 XT", "AdapterCompatibility": "Advanced Micro Devices, Inc.", "DriverVersion": "32.0.12011.1036", "DriverDate": "2024-09-26",
             "CurrentHorizontalResolution": 2560, "CurrentVerticalResolution": 1440, "CurrentRefreshRate": 240, "MaxRefreshRate": 240, "CurrentBitsPerPixel": 32,
             "VideoProcessor": "AMD Radeon Graphics Processor (0x73BF)", "PNPDeviceID": "PCI\\VEN_1002&DEV_73BF&SUBSYS_23181458&REV_C0\\6&1A2B3C&0&0"}],
    "mon": [{"Key": "DISPLAY\\AUS27AF\\1", "Name": "ROG PG27AQN", "Maker": "AUS", "Year": 2023}, {"Key": "DISPLAY\\DEL41A8\\2", "Name": "DELL S2421HS", "Maker": "DEL", "Year": 2021}],
    "monsize": [{"Key": "DISPLAY\\AUS27AF\\1", "MaxHorizontalImageSize": 60, "MaxVerticalImageSize": 34}, {"Key": "DISPLAY\\DEL41A8\\2", "MaxHorizontalImageSize": 53, "MaxVerticalImageSize": 30}],
    "ram": [{"Capacity": 17179869184, "Speed": 3200, "ConfiguredClockSpeed": 3800, "Manufacturer": "04CD", "PartNumber": "F4-3800C14-16GTZN  ", "DeviceLocator": "DIMM_A2",
             "BankLabel": "BANK 1", "SMBIOSMemoryType": 26, "FormFactor": 8, "ConfiguredVoltage": 1450, "DataWidth": 64, "TotalWidth": 64, "Attributes": 2},
            {"Capacity": 17179869184, "Speed": 3200, "ConfiguredClockSpeed": 3800, "Manufacturer": "04CD", "PartNumber": "F4-3800C14-16GTZN  ", "DeviceLocator": "DIMM_B2",
             "BankLabel": "BANK 3", "SMBIOSMemoryType": 26, "FormFactor": 8, "ConfiguredVoltage": 1450, "DataWidth": 64, "TotalWidth": 64, "Attributes": 2}],
    "slots": [{"MemoryDevices": 4, "Use": 3, "MaxCapacityEx": 134217728}],
    "disk": [{"DeviceId": "0", "FriendlyName": "Samsung SSD 980 PRO 1TB", "MediaType": 4, "BusType": 17, "Size": 1000204886016, "FirmwareVersion": "5B2QGXA7", "HealthStatus": 0, "LogicalSectorSize": 512, "PhysicalSectorSize": 512},
             {"DeviceId": "1", "FriendlyName": "WDC WD20EZBX-00AYRA0", "MediaType": 3, "BusType": 11, "Size": 2000398934016, "FirmwareVersion": "01.01A01", "SpindleSpeed": 7200, "HealthStatus": 1, "LogicalSectorSize": 512, "PhysicalSectorSize": 4096},
             {"DeviceId": "2", "FriendlyName": "CT1000MX500SSD1", "MediaType": 4, "BusType": 11, "Size": 1000204886016, "FirmwareVersion": "M3CR046", "HealthStatus": 0, "LogicalSectorSize": 512, "PhysicalSectorSize": 4096}],
    "dk": [{"Number": 0, "PartitionStyle": 2, "IsBoot": True, "IsSystem": True, "NumberOfPartitions": 4}, {"Number": 1, "PartitionStyle": 2, "NumberOfPartitions": 1},
           {"Number": 2, "PartitionStyle": 1, "NumberOfPartitions": 1}],
    "vol": [{"DeviceID": "C:", "VolumeName": "Windows", "FileSystem": "NTFS", "Size": 999501594624, "FreeSpace": 312345678848},
            {"DeviceID": "D:", "VolumeName": "Games", "FileSystem": "NTFS", "Size": 2000381014016, "FreeSpace": 845123456000},
            {"DeviceID": "E:", "VolumeName": "Clips", "FileSystem": "exFAT", "Size": 1000202240000, "FreeSpace": 123456789000}],
    "part": [{"Letter": "C", "DiskNumber": 0}, {"Letter": "D", "DiskNumber": 1}, {"Letter": "E", "DiskNumber": 2}],
    "nic": [{"Index": 7, "NetConnectionID": "Ethernet", "Name": "Realtek Gaming 2.5GbE Family Controller", "Manufacturer": "Realtek", "Speed": 1000000000},
            {"Index": 12, "NetConnectionID": "Wi-Fi", "Name": "Intel(R) Wi-Fi 6E AX210 160MHz", "Manufacturer": "Intel Corporation", "Speed": 1201000000}],
    "na": [{"Name": "Ethernet", "DriverVersionString": "10.68.815.2023", "DriverDate": "2023-08-15", "DriverProvider": "Realtek", "NdisPhysicalMedium": 14},
           {"Name": "Wi-Fi", "DriverVersionString": "23.60.0.10", "DriverDate": "2024-06-18", "DriverProvider": "Intel", "NdisPhysicalMedium": 9}],
    "wifi": "There is 1 interface on the system:\n\n    Name                   : Wi-Fi\n    State                  : connected\n    SSID                   : HomeNet\n    Radio type             : 802.11ax\n    Band                   : 5 GHz\n    Channel                : 36\n    Receive rate (Mbps)    : 1201\n    Transmit rate (Mbps)   : 1201\n    Signal                 : 92%\n",
    "ipcfg": [{"Index": 7, "IPAddress": ["192.168.178.42", "fe80::1c2d"], "IPSubnet": ["255.255.255.0", "64"], "DefaultIPGateway": ["192.168.178.1", "fe80::1"], "DNSServerSearchOrder": ["192.168.178.1", "1.1.1.1"], "DHCPEnabled": True, "DHCPServer": "192.168.178.1", "DNSDomain": "fritz.box"}],
    "board": [{"Manufacturer": "ASUSTeK COMPUTER INC.", "Product": "ROG STRIX B550-XE GAMING WIFI", "Version": "Rev X.0x"}],
    "cs": [{"Manufacturer": "System manufacturer", "Model": "System Product Name", "HypervisorPresent": False}],
    "bios": [{"Manufacturer": "American Megatrends Inc.", "SMBIOSBIOSVersion": "3405", "SMBIOSMajorVersion": 3, "SMBIOSMinorVersion": 3, "Date": "2024-05-01"}],
    "os": [{"Caption": "Microsoft Windows 11 Pro", "BuildNumber": "22631", "OSArchitecture": "64-bit", "Installed": "2024-01-12"}],
    "osver": "23H2",
    "ubr": 4602,
    "fw": "UEFI",
    "sb": True,
    "tpm": [{"SpecVersion": "2.0, 0, 1.59", "ManufacturerIdTxt": "AMD"}],
}


# --== HELPERS ==--

# -= One CIM answer as a list, whatever PowerShell made of it =-
def as_list(v):
    return [] if v is None else v if isinstance(v, list) else [v]


# -= Trimmed text, or None when empty or a placeholder =-
def clean(v):
    text = " ".join(str(v).split()) if v is not None else ""
    return None if not text or text.lower() in PLACEHOLDERS else text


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


# -= RAM maker: JEDEC codes to names, or the part number's prefix when the board gives no maker =-
def ram_maker(code, part=None):
    text = clean(code)
    key = (text or "").upper().replace(" ", "")
    if re.fullmatch(r"[0-9A-F]{4,16}", key):
        text = JEDEC.get(key[:4]) or JEDEC.get(key[-4:]) or None
    if text:
        return text.upper()
    part = (clean(part) or "").upper()
    return next((name for prefix, name in PART_MAKERS if part.startswith(prefix)), None)


# -= Slot names for the sticks: the board's own, with the bank added when two sticks share one =-
def stick_slots(sticks):
    names = [(clean(x.get("DeviceLocator")) or clean(x.get("BankLabel")) or "SLOT").upper().replace("_", " ") for x in sticks]
    if len(set(names)) == len(names):
        return names
    banks = [re.sub(r"^P\d+\s+", "", (clean(x.get("BankLabel")) or "").upper().replace("_", " ")) for x in sticks]
    both = [f"{b} // {n}" if b and b != n else n for b, n in zip(banks, names)]
    return both if len(set(both)) == len(both) else [f"{n} #{i + 1}" for i, n in enumerate(names)]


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


# -= Yes or no for a CIM flag, None when unknown =-
def flag(v, yes="ON", no="OFF"):
    return None if v is None or v == "" else yes if v in (True, "True", "true", 1) else no


# -= First item of a CIM answer as a dict =-
def item(raw, key):
    return (as_list(raw.get(key)) or [{}])[0] or {}


# -= Wi-Fi details per interface name from netsh's English answer =-
def wifi_info(text):
    found, cur = {}, None
    for line in (text or "").splitlines():
        key, sep, val = line.partition(" : ")
        key, val = key.strip().lower(), val.strip()
        if not sep:
            continue
        if key == "name":
            cur = found.setdefault(val, {})
        elif cur is not None:
            cur[key] = val
    return found


# -= Screen size in inches from its centimeter width and height =-
def inches(w, h):
    w, h = whole(w), whole(h)
    return f"{(w * w + h * h) ** 0.5 / 2.54:.0f} IN" if w and h else None


# -= PCI vendor and device ids from a PNP id =-
def pci_ids(pnp):
    m = re.search(r"VEN_([0-9A-F]{4})&DEV_([0-9A-F]{4})", str(pnp or ""), re.I)
    return f"VEN {m.group(1).upper()} // DEV {m.group(2).upper()}" if m else None


# -= Used and free from a total and free byte count =-
def usage_rows(total, free):
    total, free = whole(total), whole(free)
    if not total or free is None:
        return []
    used = total - free
    return [["USED", f"{sold(used, binary=True)} // {used / total * 100:.0f}%"], ["FREE", f"{sold(free, binary=True)} // {free / total * 100:.0f}%"]]


# -= A titled block of label/value rows, empty rows dropped =-
def block(title, rows):
    rows = [r for r in rows if r and r[1]]
    return {"title": title, "rows": rows} if rows else None


# -= A titled table, empty when it has no rows =-
def grid(title, head, rows):
    return {"title": title, "head": head, "table": [[c or "-" for c in r] for r in rows]} if rows else None


# --== SHAPE ==--

# -= Turn the raw CIM answers into label/value rows for each pop-out =-
def shape(raw, gpu_name=None, fs=None, nic_stats=None, usage=None):
    fs, nic_stats, usage = fs or {}, nic_stats or {}, usage or {}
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
    for x, slot in zip(sticks, stick_slots(sticks)):
        bits = [sold(whole(x.get("Capacity")), binary=True), ram_maker(x.get("Manufacturer"), x.get("PartNumber")), clean(x.get("PartNumber"))]
        out["sticks"].append([slot, " // ".join(b for b in bits if b)])
        now, rated = whole(x.get("ConfiguredClockSpeed")), whole(x.get("Speed"))
        stick_rows.append([slot, bits[0], bits[1], (bits[2] or "").upper() or None, f"{now or rated} MT/s" if now or rated else None])

    disks = {str(d.get("DeviceId")): d for d in as_list(raw.get("disk"))}
    parts = [(str(p.get("Letter") or "").upper()[:1], str(p.get("DiskNumber"))) for p in as_list(raw.get("part"))]
    drive_rows, disk_more, vol_rows = [], {}, {}
    dks = {str(x.get("Number")): x for x in as_list(raw.get("dk"))}
    vols = {str(x.get("DeviceID") or "")[:1].upper(): x for x in as_list(raw.get("vol"))}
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
        dk = dks.get(num, {})
        health = HEALTH.get(whole(d.get("HealthStatus")))
        role = " + ".join(x for x, on in (("BOOT", dk.get("IsBoot")), ("SYSTEM", dk.get("IsSystem"))) if on is True)
        ls, ps = whole(d.get("LogicalSectorSize")), whole(d.get("PhysicalSectorSize"))
        disk_more[f"{letter}:"] = [["HEALTH", health], ["PARTITION STYLE", STYLE.get(whole(dk.get("PartitionStyle")))],
                                   ["PARTITIONS", str(whole(dk["NumberOfPartitions"])) if whole(dk.get("NumberOfPartitions")) else None],
                                   ["ROLE", role or None], ["SECTORS", f"{ls} B LOGICAL // {ps} B PHYSICAL" if ls and ps else None]]
        vo = vols.get(letter, {})
        total, free = usage.get(letter, (vo.get("Size"), vo.get("FreeSpace")))
        vol_rows[f"{letter}:"] = [["LABEL", clean(vo.get("VolumeName")) and clean(vo["VolumeName"]).upper()],
                                  ["FILE SYSTEM", (fs.get(letter) or clean(vo.get("FileSystem")) or "").upper() or None],
                                  ["SIZE", sold(whole(total), binary=True)], *usage_rows(total, free)]
        drive_rows.append([f"{letter}:", clean(d.get("FriendlyName")) and clean(d["FriendlyName"]).upper(), " ".join(x for x in (bus, media) if x) or None, sold(whole(d.get("Size"))), health])

    cfgs = {whole(c.get("Index")): c for c in as_list(raw.get("ipcfg"))}
    nic_rows, net_more, wifi_more = [], {}, {}
    nas = {clean(x.get("Name")): x for x in as_list(raw.get("na"))}
    radios = wifi_info(raw.get("wifi"))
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
        na = nas.get(conn, {})
        v4 = [(a, m) for a, m in zip(as_list(c.get("IPAddress")), as_list(c.get("IPSubnet")) or [None] * 8) if ":" not in str(a)]
        v6 = [a for a in as_list(c.get("IPAddress")) if ":" in str(a)]
        drv = clean(na.get("DriverVersionString"))
        kind = MEDIUM.get(whole(na.get("NdisPhysicalMedium")))
        net_more[conn] = ([["MAKER", vendor(n.get("Manufacturer")) and vendor(n["Manufacturer"]).upper()], ["TYPE", kind],
                           ["DRIVER", drv and drv + (f" // {str(na['DriverDate'])[:10]}" if clean(na.get("DriverDate")) else "")],
                           ["DRIVER BY", clean(na.get("DriverProvider")) and clean(na["DriverProvider"]).upper()]],
                          [["IPV4", v4 and v4[0][0] + (f" // {v4[0][1]}" if v4[0][1] else "")], ["IPV6", "ON" if v6 else None],
                           ["DHCP SERVER", clean(c.get("DHCPServer")) if c.get("DHCPEnabled") else None],
                           ["DNS DOMAIN", clean(c.get("DNSDomain")) and clean(c["DNSDomain"]).upper()]])
        r = radios.get(conn) or {}
        rx, tx = r.get("receive rate (mbps)"), r.get("transmit rate (mbps)")
        wifi_more[conn] = [["NETWORK", r.get("ssid")], ["SIGNAL", r.get("signal")], ["STANDARD", r.get("radio type") and r["radio type"].upper()],
                           ["BAND", r.get("band")], ["CHANNEL", r.get("channel")],
                           ["RATE", f"{rx} DOWN // {tx} UP Mbps" if rx and tx else None], ["SECURITY", r.get("authentication") and r["authentication"].upper()]]
        nic_rows.append([conn.upper(), clean(n.get("Name")) and clean(n["Name"]).upper(), kind, speed])

    cpu_name = clean(cpu.get("Name"))
    fam = re.search(r"Family (\d+) Model (\d+) Stepping (\d+)", str(cpu.get("Caption") or ""))
    enabled = whole(cpu.get("NumberOfEnabledCore"))
    l1 = sum(whole(x.get("InstalledSize")) or 0 for x in as_list(raw.get("l1")))
    cs = item(raw, "cs")
    virt = "IN USE BY WINDOWS" if cs.get("HypervisorPresent") is True else flag(cpu.get("VirtualizationFirmwareEnabled"))
    cpu_rows = [["NAME", cpu_name and cpu_name.upper()], *[r for r in out["cpu"] if "CACHE" not in r[0]],
                ["ENABLED CORES", str(enabled) if enabled and cores and enabled < cores else None],
                ["ARCHITECTURE", ARCH.get(whole(cpu.get("Architecture")))],
                ["FAMILY", fam and f"{fam.group(1)} // MODEL {fam.group(2)} // STEPPING {fam.group(3)}"],
                ["VIRTUALIZATION", virt]]
    cache_rows = [["L1 CACHE", cache(l1) if l1 else None], *[r for r in out["cpu"] if "CACHE" in r[0]]]
    smb = f"{bios['SMBIOSMajorVersion']}.{bios['SMBIOSMinorVersion']}" if whole(bios.get("SMBIOSMajorVersion")) else None
    tpm = item(raw, "tpm")
    tpm_ver = clean(str(tpm.get("SpecVersion") or "").split(",")[0])
    sb = raw.get("sb")
    sys_name = " ".join(x for x in (clean(cs.get("Manufacturer")), clean(cs.get("Model"))) if x)
    sys_rows = [["SYSTEM", sys_name.upper() or None], *[r for r in out["board"] if r[0] != "WINDOWS"],
                ["BOARD REVISION", clean(board.get("Version")) and clean(board["Version"]).upper()],
                ["BIOS MAKER", clean(bios.get("Manufacturer")) and clean(bios["Manufacturer"]).upper()], ["SMBIOS", smb],
                ["BIOS MODE", clean(raw.get("fw")) and clean(raw["fw"]).upper()],
                ["SECURE BOOT", None if sb is None else "ON" if sb is True else "OFF"],
                ["TPM", tpm_ver and f"{tpm_ver}" + (f" // {clean(tpm.get('ManufacturerIdTxt')).upper()}" if clean(tpm.get("ManufacturerIdTxt")) else "")]]
    build = clean(osys.get("BuildNumber"))
    win_rows = [["EDITION", clean(osys.get("Caption")) and clean(osys["Caption"]).replace("Microsoft ", "").upper()],
                ["VERSION", " // ".join(x for x in (clean(raw.get("osver")), build and "BUILD " + build + (f".{whole(raw['ubr'])}" if whole(raw.get("ubr")) else "")) if x).upper() or None],
                ["ARCHITECTURE", clean(osys.get("OSArchitecture")) and clean(osys["OSArchitecture"]).upper()],
                ["INSTALLED", clean(osys.get("Installed"))]]
    pages["cpu"] = [block("PROCESSOR", cpu_rows), block("CACHE", cache_rows), block("BOARD AND FIRMWARE", sys_rows), block("WINDOWS", win_rows)]
    gpu_name_row = ["NAME", clean(card.get("Name")).upper() if card and clean(card.get("Name")) else None]
    card = card or {}
    bpp, top = whole(card.get("CurrentBitsPerPixel")), whole(card.get("MaxRefreshRate"))
    disp_rows = [*out["display"], ["MAX REFRESH", f"{top} Hz" if top and top > 1 else None], ["COLOR DEPTH", f"{bpp}-BIT" if bpp else None]]
    sizes = {x.get("Key"): x for x in as_list(raw.get("monsize"))}
    screens = [[clean(m.get("Name")) and clean(m["Name"]).upper(), PNP_MAKERS.get(clean(m.get("Maker")) or "", clean(m.get("Maker"))),
                inches(sizes.get(m.get("Key"), {}).get("MaxHorizontalImageSize"), sizes.get(m.get("Key"), {}).get("MaxVerticalImageSize")),
                str(whole(m["Year"])) if whole(m.get("Year")) else None] for m in as_list(raw.get("mon"))]
    pages["gpu"] = [block("CARD", [gpu_name_row, *[r for r in out["gpu"] if r[0] != "ALSO FOUND"],
                                   ["CHIP", clean(card.get("VideoProcessor")) and clean(card["VideoProcessor"]).upper()], ["PCI ID", pci_ids(card.get("PNPDeviceID"))]]),
                    block("DISPLAY", disp_rows),
                    grid("SCREENS", ["NAME", "MAKER", "SIZE", "MADE"], screens),
                    grid("ALL GRAPHICS ADAPTERS", ["NAME", "DRIVER", "DATE"],
                         [[clean(g.get("Name")) and clean(g["Name"]).upper(), clean(g.get("DriverVersion")), clean(g.get("DriverDate"))] for g in as_list(raw.get("gpu")) if clean(g.get("Name"))])]
    cap = sum(whole(a.get("MaxCapacityEx")) or 0 for a in as_list(raw.get("slots")))
    ecc = [whole(x.get("TotalWidth")) > whole(x.get("DataWidth")) for x in sticks if whole(x.get("TotalWidth")) and whole(x.get("DataWidth"))]
    ranks = {1: "SINGLE", 2: "DUAL", 4: "QUAD"}
    mvs = [whole(x.get("ConfiguredVoltage")) for x in sticks if whole(x.get("ConfiguredVoltage"))]
    ram_rows = [*[r for r in out["ram"] if r[0] != "VOLTAGE"], ["VOLTAGE", f"{max(mvs) / 1000:.2f} V" if mvs else None],
                ["MAX SUPPORTED", sold(cap * 1024, binary=True) if cap else None], ["ECC", ("YES" if any(ecc) else "NO") if ecc else None]]
    for row, x in zip(stick_rows, sticks):
        row.append(ranks.get(whole(x.get("Attributes"))))
    pages["ram"] = [block("SUMMARY", ram_rows), grid("STICKS", ["SLOT", "SIZE", "MAKER", "PART", "SPEED", "RANK"], stick_rows)]
    pages["fps"] = [block("DISPLAY", [["GRAPHICS", gpu_name_row[1]], *disp_rows]), grid("SCREENS", ["NAME", "MAKER", "SIZE", "MADE"], screens)]
    every_drive = grid("ALL DRIVES", ["LETTER", "MODEL", "TYPE", "SIZE", "HEALTH"], drive_rows)
    for letter, rows in out["disk"].items():
        pages["disk"][letter] = [block("DRIVE", [r for r in rows if r[0] != "FILE SYSTEM"] + disk_more.get(letter, [])),
                                 block("VOLUME", vol_rows.get(letter, [])), every_drive]
    every_nic = grid("ALL ADAPTERS", ["CONNECTION", "ADAPTER", "TYPE", "LINK"], nic_rows)
    for conn, rows in out["net"].items():
        link_rows = [r for r in rows if r[0] in ("ADAPTER", "LINK SPEED", "DUPLEX", "MTU")]
        more = net_more.get(conn, ([], []))
        pages["net"][conn] = [block("ADAPTER", link_rows + more[0]), block("ADDRESSING", [r for r in rows if r not in link_rows] + more[1]),
                              block("WI-FI", wifi_more.get(conn, [])), every_nic]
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
        fs, stats, use = {}, {}, {}
        try:
            for p in psutil.disk_partitions(all=False):
                if p.mountpoint[:1].isalpha() and p.fstype:
                    fs[p.mountpoint[:1].upper()] = p.fstype
                    try:
                        u = psutil.disk_usage(p.mountpoint)
                        use[p.mountpoint[:1].upper()] = (u.total, u.free)
                    except Exception:
                        pass
            for name, st in psutil.net_if_stats().items():
                stats[name] = {"speed": st.speed or None, "mtu": st.mtu or None,
                               "duplex": {psutil.NIC_DUPLEX_FULL: "FULL", psutil.NIC_DUPLEX_HALF: "HALF"}.get(st.duplex)}
        except Exception:
            pass
        if self.demo:
            fs = {"C": "NTFS", "D": "NTFS", "E": "exFAT"}
            stats = {"Ethernet": {"speed": 2500, "mtu": 1500, "duplex": "FULL"}}
            use = {}
        return {**shape(self.raw, gpu_name, fs, stats, use), "error": self.error}
