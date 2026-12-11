import argparse
import csv
import ctypes
import json
import os
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

# --== VARIABLES ==--

APP_DIR = Path(__file__).resolve().parent
UI_DIR = APP_DIR / "ui"
CONFIG_PATH = APP_DIR / "config.json"
IS_WIN = sys.platform == "win32"

DEFAULT_CONFIG = {
    "port": 8790,
    "refresh_ms": 1000,
    "lhm_url": "http://localhost:8085/data.json",
    "monitor": 2,
    "fullscreen": True,
    "on_top": False,
    "width": 1920,
    "height": 1080,
    "ram_label": "",
    "board_label": "",
    "cpu_fan": "",
    "nic": "",
    "drives": [],
    "presentmon": "PresentMon.exe",
    "temp_warn": {"cpu": 70, "gpu": 75},
    "temp_hot": {"cpu": 85, "gpu": 85},
}

STATE = {"stats": {}, "lock": threading.Lock()}
NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


# --== HELPERS ==--

# -= Load config =-
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError) as err:
            print(f"> CONFIG ERROR: {err}, using defaults")
    return cfg


# -= Parse number from LHM value =-
def num(text):
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = NUM_RE.search(str(text).replace("\u00a0", ""))
    return float(m.group().replace(",", ".")) if m else None


# -= Round or None =-
def rnd(value, digits=0):
    if value is None:
        return None
    return round(value, digits) if digits else int(round(value))


# --== LIBREHARDWAREMONITOR ==--

# -= Fetch LHM tree =-
def fetch_lhm(url):
    try:
        with urllib.request.urlopen(url, timeout=0.8) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None


# -= Flatten LHM tree into hardware list =-
def lhm_hardware(tree):
    found = []

    def kind_of(node):
        img = (node.get("ImageURL") or "").lower()
        for key, kind in (("cpu", "cpu"), ("nvidia", "gpu"), ("ati", "gpu"), ("amd", "gpu"),
                          ("intel", "gpu"), ("mainboard", "board"), ("chip", "chip"),
                          ("ram", "ram"), ("hdd", "disk"), ("nic", "nic")):
            if key in img.rsplit("/", 1)[-1]:
                return kind
        return None

    def sensors_of(node, group=None, out=None):
        out = [] if out is None else out
        for child in node.get("Children") or []:
            kids = child.get("Children") or []
            if kids:
                if kind_of(child) in ("chip",):
                    sensors_of(child, None, out)
                elif kind_of(child) is None:
                    sensors_of(child, child.get("Text"), out)
            elif group:
                out.append({
                    "group": group,
                    "name": child.get("Text", ""),
                    "type": child.get("Type") or group,
                    "value": num(child.get("Value")),
                    "raw": child.get("Value"),
                })
        return out

    def walk(node):
        kind = kind_of(node)
        if kind and kind != "chip":
            found.append({"kind": kind, "name": node.get("Text", ""),
                          "img": node.get("ImageURL", ""), "sensors": sensors_of(node),
                          "node": node})
        for child in node.get("Children") or []:
            walk(child)

    walk(tree)
    for hw in found:
        del hw["node"]
    return found


# -= Find a sensor by group and name patterns =-
def pick(sensors, group, *names, agg=None):
    pool = [s for s in sensors if s["group"].lower().startswith(group.lower()) and s["value"] is not None]
    if agg:
        hits = [s["value"] for s in pool if re.search(agg, s["name"], re.I)]
        if hits:
            return max(hits)
        return None
    for pattern in names:
        for s in pool:
            if re.search(pattern, s["name"], re.I):
                return s["value"]
    return None


# -= Find a data sensor in MB =-
def pick_mb(sensors, *names):
    for pattern in names:
        for s in sensors:
            if s["group"].lower().startswith("data") and s["value"] is not None and re.search(pattern, s["name"], re.I):
                unit = str(s["raw"]).upper()
                return s["value"] * (1024 if "GB" in unit else 1 / 1024 if "KB" in unit else 1)
    return None


# --== WINDOWS INFO ==--

class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", ctypes.c_ushort),
        ("dmDriverVersion", ctypes.c_ushort), ("dmSize", ctypes.c_ushort),
        ("dmDriverExtra", ctypes.c_ushort), ("dmFields", ctypes.c_ulong),
        ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long),
        ("dmDisplayOrientation", ctypes.c_ulong), ("dmDisplayFixedOutput", ctypes.c_ulong),
        ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short), ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", ctypes.c_ushort), ("dmBitsPerPel", ctypes.c_ulong),
        ("dmPelsWidth", ctypes.c_ulong), ("dmPelsHeight", ctypes.c_ulong),
        ("dmDisplayFlags", ctypes.c_ulong), ("dmDisplayFrequency", ctypes.c_ulong),
        ("dmICMMethod", ctypes.c_ulong), ("dmICMIntent", ctypes.c_ulong),
        ("dmMediaType", ctypes.c_ulong), ("dmDitherType", ctypes.c_ulong),
        ("dmReserved1", ctypes.c_ulong), ("dmReserved2", ctypes.c_ulong),
        ("dmPanningWidth", ctypes.c_ulong), ("dmPanningHeight", ctypes.c_ulong),
    ]


# -= Primary display refresh rate =-
def refresh_rate():
    if not IS_WIN:
        return None
    mode = DEVMODEW()
    mode.dmSize = ctypes.sizeof(DEVMODEW)
    if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):
        return int(mode.dmDisplayFrequency)
    return None


# -= Registry string =-
def reg_value(path, name):
    if not IS_WIN:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, name)[0]).strip()
    except OSError:
        return None


# -= Static machine names =-
def machine_names():
    cpu = reg_value(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    maker = reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardManufacturer") or ""
    board = reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardProduct") or ""
    return {
        "cpu": cpu or platform.processor() or "CPU",
        "board": f"{maker} {board}".strip() or socket.gethostname(),
    }


# --== PRETTY NAMES ==--

# -= Shorten CPU name =-
def short_cpu(name):
    name = re.sub(r"\((R|TM)\)|CPU|Processor|\d+-Core|with Radeon.*|@.*", "", name, flags=re.I)
    name = name.replace("AMD ", "").replace("Intel ", "").replace("Core ", "")
    return re.sub(r"\s+", " ", name).strip()


# -= Shorten GPU name =-
def short_gpu(name):
    name = re.sub(r"NVIDIA|GeForce|AMD|Radeon|\(TM\)|Graphics", "", name, flags=re.I)
    return re.sub(r"\s+", " ", name).strip()


# --== FPS (PRESENTMON) ==--

class FpsReader:
    def __init__(self, exe):
        self.exe = exe
        self.frames = {}
        self.lock = threading.Lock()
        self.status = "off"

    # -= Locate PresentMon =-
    def find(self):
        for cand in (APP_DIR / self.exe, APP_DIR / "tools" / self.exe):
            if cand.exists():
                return str(cand)
        return shutil.which(self.exe)

    # -= Start reader thread =-
    def start(self):
        exe = self.find() if IS_WIN else None
        if not exe:
            self.status = "missing"
            return
        threading.Thread(target=self.run, args=(exe,), daemon=True).start()

    # -= Read PresentMon CSV from stdout =-
    def run(self, exe):
        args = [exe, "--output_stdout", "--stop_existing_session",
                "--session_name", "MBMonitor", "--no_console_stats", "--v1_metrics",
                "--no_track_gpu", "--no_track_input"]
        try:
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, creationflags=0x08000000)
        except OSError:
            self.status = "error"
            return
        self.status = "on"
        reader = csv.reader(proc.stdout)
        header = None
        for row in reader:
            if not row:
                continue
            if header is None or row[0].lower() == "application":
                header = [h.strip().lower() for h in row]
                continue
            rec = dict(zip(header, row))
            ms = num(rec.get("msbetweenpresents"))
            app = rec.get("application", "?")
            if not ms or ms <= 0 or app.lower() in ("dwm.exe", "explorer.exe"):
                continue
            now = time.time()
            with self.lock:
                q = self.frames.setdefault(app, deque())
                q.append(now)
                while q and now - q[0] > 1.0:
                    q.popleft()
        self.status = "exited"

    # -= Current FPS of busiest app =-
    def read(self):
        now = time.time()
        best_app, best = None, 0
        with self.lock:
            for app, q in list(self.frames.items()):
                while q and now - q[0] > 1.0:
                    q.popleft()
                if not q:
                    del self.frames[app]
                elif len(q) > best:
                    best_app, best = app, len(q)
        return best if best_app else None, best_app


# --== COLLECTOR ==--

class Collector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.names = machine_names()
        self.net_prev = None
        self.fps = FpsReader(cfg["presentmon"])
        psutil.cpu_percent(None)

    # -= Choose network adapter =-
    def pick_nic(self, counters):
        if self.cfg["nic"] and self.cfg["nic"] in counters:
            return self.cfg["nic"]
        stats = psutil.net_if_stats()
        live = {n: c for n, c in counters.items()
                if stats.get(n) and stats[n].isup and not re.search(r"loopback|^lo$|vethernet|virtual|vmware|bluetooth", n, re.I)}
        pool = live or counters
        return max(pool, key=lambda n: pool[n].bytes_recv + pool[n].bytes_sent) if pool else None

    # -= Network block =-
    def network(self):
        counters = psutil.net_io_counters(pernic=True)
        nic = self.pick_nic(counters)
        if not nic:
            return {}
        c = counters[nic]
        now = time.time()
        down = up = 0.0
        if self.net_prev and self.net_prev[0] == nic:
            dt = max(now - self.net_prev[1], 0.001)
            down = max(c.bytes_recv - self.net_prev[2], 0) / dt
            up = max(c.bytes_sent - self.net_prev[3], 0) / dt
        self.net_prev = (nic, now, c.bytes_recv, c.bytes_sent)
        ip = next((a.address for a in psutil.net_if_addrs().get(nic, []) if a.family == socket.AF_INET), "-")
        return {"name": nic, "ip": ip, "down": down, "up": up,
                "down_total": c.bytes_recv, "up_total": c.bytes_sent}

    # -= Storage block =-
    def storage(self):
        out = []
        wanted = [d.upper().rstrip("\\") for d in self.cfg["drives"]]
        for part in psutil.disk_partitions(all=False):
            if IS_WIN and ("cdrom" in part.opts or not part.fstype):
                continue
            if part.fstype in ("squashfs", "overlay", "tmpfs"):
                continue
            mount = part.mountpoint
            if wanted and mount.upper().rstrip("\\") not in wanted:
                continue
            try:
                use = psutil.disk_usage(mount)
            except OSError:
                continue
            out.append({"mount": mount, "pct": use.percent, "used": use.used, "total": use.total})
        return out[:4]

    # -= Build one snapshot =-
    def collect(self):
        cfg = self.cfg
        lhm = fetch_lhm(cfg["lhm_url"])
        hw = lhm_hardware(lhm) if lhm else []
        cpu_hw = next((h for h in hw if h["kind"] == "cpu"), None)
        gpus = [h for h in hw if h["kind"] == "gpu"]
        gpus.sort(key=lambda h: (pick_mb(h["sensors"], r"memory total") or 0, "intel" not in h["img"]), reverse=True)
        gpu_hw = gpus[0] if gpus else None
        board_hw = next((h for h in hw if h["kind"] == "board"), None)

        mem = psutil.virtual_memory()
        cpu_load = psutil.cpu_percent(None)
        freq = psutil.cpu_freq()

        cpu = {"name": short_cpu(cpu_hw["name"] if cpu_hw else self.names["cpu"]),
               "load": cpu_load, "clock": freq.current if freq else None,
               "temp": None, "power": None, "fan": None, "cores": psutil.cpu_count()}
        if cpu_hw:
            s = cpu_hw["sensors"]
            cpu["load"] = pick(s, "load", r"cpu total") or cpu_load
            cpu["temp"] = pick(s, "temp", r"tctl|tdie", r"package", r"core \(", r"core max", r"core average", r".")
            cpu["clock"] = pick(s, "clock", agg=r"^core #\d+$") or pick(s, "clock", r"core") or cpu["clock"]
            cpu["power"] = pick(s, "power", r"package", r"cpu cores", r".")

        board_temp = None
        if board_hw:
            s = board_hw["sensors"]
            board_temp = pick(s, "temp", r"system|motherboard|mainboard", r".")
            fan_pat = re.escape(cfg["cpu_fan"]) if cfg["cpu_fan"] else None
            cpu["fan"] = (pick(s, "fan", fan_pat) if fan_pat else None) or pick(s, "fan", r"cpu", r"#1|fan 1", r"pump") or None
            if not cpu["fan"]:
                cpu["fan"] = next((x["value"] for x in s if x["group"].lower().startswith("fan") and x["value"]), None)

        gpu = None
        if gpu_hw:
            s = gpu_hw["sensors"]
            used = pick_mb(s, r"^gpu memory used", r"dedicated memory used", r"memory used")
            total = pick_mb(s, r"^gpu memory total", r"memory total")
            gpu = {"name": short_gpu(gpu_hw["name"]),
                   "load": pick(s, "load", r"gpu core", r"d3d 3d", r"."),
                   "temp": pick(s, "temp", r"gpu core", r"^gpu$", r"."),
                   "hotspot": pick(s, "temp", r"hot ?spot"),
                   "clock": pick(s, "clock", r"gpu core", r"core", r"."),
                   "power": pick(s, "power", r"gpu package", r"gpu power", r"board", r"gpu core", r"."),
                   "fan": pick(s, "fan", r"."),
                   "vram_used": used, "vram_total": total}

        fps, fps_app = self.fps.read()
        uptime = time.time() - psutil.boot_time()

        return {
            "ok": True,
            "lhm": bool(lhm),
            "host": {"board": cfg["board_label"] or (board_hw["name"] if board_hw else self.names["board"]),
                     "board_temp": board_temp, "hostname": socket.gethostname(), "uptime": uptime},
            "fps": {"fps": fps, "app": fps_app, "hz": refresh_rate(), "status": self.fps.status},
            "cpu": cpu,
            "gpu": gpu,
            "ram": {"load": mem.percent, "used": mem.used, "free": mem.available,
                    "total": mem.total, "label": cfg["ram_label"]},
            "net": self.network(),
            "disks": self.storage(),
        }

    # -= Loop forever =-
    def loop(self):
        self.fps.start()
        delay = max(self.cfg["refresh_ms"], 250) / 1000
        while True:
            try:
                snap = self.collect()
            except Exception as err:
                snap = {"ok": False, "error": str(err)}
            with STATE["lock"]:
                STATE["stats"] = snap
            time.sleep(delay)


# --== DEMO DATA ==--

class DemoCollector(Collector):
    def __init__(self, cfg):
        self.cfg = cfg
        self.t = 0
        self.tot = [59.5e9, 25.9e9]

    # -= Fake snapshot =-
    def collect(self):
        self.t += 1
        w = lambda base, amp: base + amp * (random.random() - 0.5)
        down, up = w(1.6e6, 8e5), w(3e5, 2e5)
        self.tot[0] += down
        self.tot[1] += up
        return {
            "ok": True, "lhm": True,
            "host": {"board": "ASUS ROG STRIX B550-XE", "board_temp": 42, "hostname": "MERRICK-PC", "uptime": 3600 * 5 + self.t},
            "fps": {"fps": int(w(119, 14)), "app": "game.exe", "hz": 240, "status": "on"},
            "cpu": {"name": "Ryzen 9 5900X", "load": w(27, 10), "temp": w(61, 3), "clock": w(4675, 60), "power": w(92.9, 6), "fan": 1000, "cores": 24},
            "gpu": {"name": "RX 6900 XT", "load": w(96, 4), "temp": w(79, 2), "hotspot": 92, "clock": w(2255, 30), "power": w(254, 8), "fan": 1074, "vram_used": 5943, "vram_total": 16368},
            "ram": {"load": 39, "used": 12707 * 2**20, "free": 19972 * 2**20, "total": 32679 * 2**20, "label": "DDR4-3800"},
            "net": {"name": "Ethernet", "ip": "192.168.178.179", "down": down, "up": up, "down_total": self.tot[0], "up_total": self.tot[1]},
            "disks": [{"mount": "C:\\", "pct": 65, "used": 650e9, "total": 1e12},
                      {"mount": "D:\\", "pct": 88, "used": 1.76e12, "total": 2e12},
                      {"mount": "E:\\", "pct": 41, "used": 410e9, "total": 1e12}],
        }

    # -= Loop forever =-
    def loop(self):
        while True:
            with STATE["lock"]:
                STATE["stats"] = self.collect()
            time.sleep(1)


# --== HTTP SERVER ==--

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    # -= Serve stats or files =-
    def do_GET(self):
        if self.path.startswith("/api/stats"):
            with STATE["lock"]:
                body = json.dumps(STATE["stats"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/config"):
            body = json.dumps({k: CFG[k] for k in ("refresh_ms", "temp_warn", "temp_hot")}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


# --== WINDOW ==--

class Api:
    # -= Close the window from Esc =-
    def close(self):
        import webview
        for win in list(webview.windows):
            win.destroy()


# -= Open borderless window on chosen monitor =-
def open_window(cfg, url):
    try:
        import webview
    except ImportError:
        print("> pywebview not installed, opening browser instead")
        import webbrowser
        webbrowser.open(url)
        return False
    screens = webview.screens
    index = min(max(cfg["monitor"] - 1, 0), len(screens) - 1) if screens else 0
    screen = screens[index] if screens else None
    print(f"> SCREENS: {len(screens)}, USING #{index + 1}" + (f" ({screen.width}x{screen.height} at {screen.x},{screen.y})" if screen else ""))
    kwargs = dict(title="MerrickBro Monitor", url=url, frameless=True, easy_drag=False, js_api=Api(),
                  on_top=cfg["on_top"], background_color="#000000",
                  width=cfg["width"], height=cfg["height"], fullscreen=cfg["fullscreen"])
    if screen:
        kwargs["screen"] = screen
    webview.create_window(**kwargs)
    webview.start()
    return True


# --== MAIN ==--

CFG = load_config()


def main():
    parser = argparse.ArgumentParser(description="MerrickBro Terminal system monitor")
    parser.add_argument("--demo", action="store_true", help="fake data, for testing the look")
    parser.add_argument("--browser", action="store_true", help="open in the browser instead of a window")
    parser.add_argument("--server", action="store_true", help="only run the server")
    parser.add_argument("--monitor", type=int, help="monitor number, 1 = primary")
    parser.add_argument("--list-sensors", action="store_true", help="print LHM sensors and exit")
    args = parser.parse_args()
    if args.monitor:
        CFG["monitor"] = args.monitor

    if args.list_sensors:
        tree = fetch_lhm(CFG["lhm_url"])
        if not tree:
            print(f"> NO RESPONSE FROM {CFG['lhm_url']}")
            return
        for hw in lhm_hardware(tree):
            print(f"\n> [{hw['kind'].upper()}] {hw['name']}")
            for s in hw["sensors"]:
                print(f"    {s['group']:<14} {s['name']:<32} {s['raw']}")
        return

    collector = DemoCollector(CFG) if args.demo else Collector(CFG)
    threading.Thread(target=collector.loop, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", CFG["port"]), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{CFG['port']}/"
    print(f"> MERRICKBRO MONITOR ONLINE AT {url}")

    if args.server:
        threading.Event().wait()
    elif args.browser:
        import webbrowser
        webbrowser.open(url)
        threading.Event().wait()
    elif not open_window(CFG, url):
        threading.Event().wait()


if __name__ == "__main__":
    main()
