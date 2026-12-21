import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path


# --== VARIABLES ==--

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
UI_DIR = RES_DIR / "ui"


# -= Build stamp from CI, else the git commit =-
SHIPPED = ("monitor.py", "parts", "ui", "assets", "requirements.txt", "*.bat", "config.example.json", ".github/workflows/build.yml")


# -= One git answer from the app folder =-
def git_out(*args):
    out = subprocess.run(["git", *args], cwd=APP_DIR, capture_output=True, text=True, timeout=3,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    if out.returncode or not out.stdout.strip():
        raise ValueError(out.stderr.strip())
    return out.stdout.strip()


# -= "v2.1.3 (abc1234)" from the build stamp, or worked out from git the same way the build does =-
def app_version():
    try:
        return (UI_DIR / "version.txt").read_text().strip()
    except OSError:
        pass
    try:
        head = git_out("rev-parse", "--short", "HEAD")
    except (OSError, subprocess.SubprocessError, ValueError):
        return "dev"
    try:
        base = (APP_DIR / "VERSION").read_text().strip()
        bump = git_out("log", "-1", "--format=%H", "--", "VERSION")
        fixes = git_out("rev-list", "--count", f"{bump}..HEAD", "--", *SHIPPED)
        return f"v{base}.{int(fixes)} (git {head})"
    except (OSError, subprocess.SubprocessError, ValueError):
        return f"git {head}"


APP_VERSION = app_version()
IS_WIN = sys.platform == "win32"
DATA_FILES = ("config.json", "history.json", "parsec_session.json")


# -= One folder for settings and history, shared by Sysmon.exe and the source copy =-
def data_dir(app_dir=APP_DIR, env=os.environ, win=IS_WIN):
    if env.get("SYSMON_DATA"):
        return Path(env["SYSMON_DATA"])
    return Path(env["LOCALAPPDATA"]) / "MerrickBro" / "Sysmon" if win and env.get("LOCALAPPDATA") else Path(app_dir)


# -= First run with the shared folder: bring over the files that sat next to the app =-
def adopt_data(src, dst):
    moved = []
    try:
        Path(dst).mkdir(parents=True, exist_ok=True)
        for name in DATA_FILES:
            if (Path(src) / name).exists() and not (Path(dst) / name).exists():
                shutil.copy2(Path(src) / name, Path(dst) / name)
                moved.append(name)
    except OSError:
        return None
    return moved


# -= The log sits next to the app, or with the settings when that folder cannot be written =-
def log_dir(app_dir=APP_DIR, data=None):
    try:
        probe = Path(app_dir) / ".sysmon-write-test"
        probe.write_text("")
        probe.unlink()
        return Path(app_dir)
    except OSError:
        return Path(DATA_DIR if data is None else data)


DATA_DIR = data_dir()
LOG_DIR = log_dir()
ADOPTED = adopt_data(APP_DIR, DATA_DIR) if DATA_DIR != APP_DIR else []
if ADOPTED is None:
    DATA_DIR, ADOPTED = APP_DIR, []
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULT_CONFIG = {
    "port": 8790,
    "net_every": 1,
    "storage_every": 1,
    "gpu_every": 1,
    "panel_layouts": {},
    "refresh_ms": 500,
    "theme": "blue",
    "theme_main": "#b0e0ff",
    "theme_accent": "#b0ffe0",
    "fill_window": True,
    "anim_fps": 25,
    "fps_ms": 125,
    "smoke": True,
    "sparks": True,
    "roll_numbers": False,
    "breathe": True,
    "spring_gauges": True,
    "peak_ticks": True,
    "dial_sweep": True,
    "power_on": True,
    "pop_open": True,
    "draw_in": True,
    "key_flash": True,
    "theme_fade": True,
    "typewriter": True,
    "haze": False,
    "packet_flow": True,
    "drive_leds": True,
    "fan_spin": True,
    "grid_drift": False,
    "icons": True,
    "kind_symbols": True,
    "group_helpers": True,
    "split_services": True,
    "service_min_mb": 8,
    "hover_card": True,
    "about_web": True,
    "hover_ms": 250,
    "detail_range": "1m",
    "graph_scale": "full",
    "graph_style": "line",
    "parsec_s": 30,
    "fps_source": "games",
    "frame_time": True,
    "cores_card": True,
    "panels": ["clock", "fps", "procs", "cpu", "gpu", "ram", "net", "storage"],
    "game_history": True,
    "rankings": False,
    "health_log": True,
    "alert_health": False,
    "rest_unwatched": True,
    "rest_hidden": True,
    "batteries": True,
    "fps_switch_s": 2,
    "show_throttle": True,
    "show_specs": True,
    "hologram": True,
    "holo_heat": True,
    "neon_bloom": True,
    "liquid_ram": True,
    "warp_stars": False,
    "warp_style": "dust",
    "snow": True,
    "snow_when": "december",
    "tilt": False,
    "crt_tube": False,
    "crt_strength": 60,
    "away_mode": True,
    "away_min": 10,
    "show_frozen": True,
    "alert_toasts": False,
    "alert_offline": True,
    "alert_fan": False,
    "alert_ip": False,
    "alert_new_net": False,
    "alert_run": "",
    "alert_discord": "",
    "debug_log": False,
    "memory_trace": False,
    "auto_update": False,
    "update_check": True,
    "cpu_limit": 0,
    "lhm_url": "http://localhost:8085/data.json",
    "lhm_auto": True,
    "pawnio_skip": False,
    "fan_control": False,
    "fan_curves": {},
    "monitor": 2,
    "fullscreen": True,
    "on_top": False,
    "tray": True,
    "tray_temps": False,
    "sleep_hidden": False,
    "sleep_after_s": 30,
    "small_screen": "scroll",
    "phone_view": False,
    "phone_port": 8791,
    "overlay": False,
    "overlay_show": "game",
    "overlay_hotkey": "ctrl+alt+o",
    "overlay_corner": "tl",
    "overlay_size": 100,
    "overlay_items": ["fps", "cpu", "gpu", "ram"],
    "width": 1920,
    "height": 1080,
    "ram_label": "",
    "board_label": "",
    "cpu_fan": "",
    "nic": "",
    "drives": [],
    "presentmon": "PresentMon.exe",
    "obs_url": "ws://127.0.0.1:4455",
    "obs_password": "",
    "parsec_watch": [],
    "hotkey": "ctrl+alt+m",
    "profile_hotkey": "ctrl+alt+p",
    "profile_custom": [],
    "bloat_kept": {},
    "svc_kept": {},
    "win11_kept": {},
    "auto_profile": False,
    "auto_profile_to": "low",
    "auto_profile_on": "both",
    "ping_hosts": ["gateway", "1.1.1.1"],
    "alerts": {"cpu_temp": 90, "gpu_temp": 85, "ram": 90, "commit": 90, "disk_full": 97, "ping_loss": 25, "battery_low": 15},
    "temp_warn": {"cpu": 70, "gpu": 75},
    "temp_hot": {"cpu": 85, "gpu": 85},
}

STATE = {"stats": {}, "lock": threading.Lock(), "procs": None}
TOKEN = os.urandom(16).hex()
WINDOW_API = {}
NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


# --== HELPERS ==--

# -= Print and append to sysmon.log =-
def log(text):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} > {text}"
    print(line)
    path = LOG_DIR / "sysmon.log"
    try:
        if path.exists() and path.stat().st_size > 2_000_000:
            path.replace(LOG_DIR / "sysmon.old.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


# -= Load config =-
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            for key, val in json.loads(CONFIG_PATH.read_text(encoding="utf-8")).items():
                if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(val)
                else:
                    cfg[key] = val
        except (OSError, ValueError) as err:
            print(f"> CONFIG ERROR: {err}, using defaults")
    return cfg


# -= Committed bytes and the commit limit (RAM + page files) =-
def commit_charge():
    if not IS_WIN:
        return 0, 0
    class MemStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("phys", "phys_free", "limit", "free", "virt", "virt_free", "ext")]
    st = MemStatus(length=ctypes.sizeof(MemStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return 0, 0
    return st.limit - st.free, st.limit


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


CFG = load_config()
