import time
import os
import re

import psutil

from parts.core import CFG, IS_WIN, log

if IS_WIN:
    import winreg

# --== BLOAT LIST ==--
# Programs from the common debloat lists (Win11Debloat, WinUtil) that run in the background.
# key, label, what it is, Microsoft's own page on it, exe names, ticked by default, note, warning, app package families, Run values, extra switches (path, name, value)

BLOAT = [
    {"key": "widgets", "label": "WIDGETS", "exes": ["widgets.exe", "widgetservice.exe"],
     "what": "NEWS, WEATHER AND STOCKS BOARD // WIN + W", "url": "https://support.microsoft.com/en-US/Windows/Experience/Personalization/stay-up-to-date-with-widgets-in-windows", "on": True,
     "pkgs": ["MicrosoftWindows.Client.WebExperience_cw5n1h2txyewy"]},
    {"key": "phone", "label": "PHONE LINK", "exes": ["phoneexperiencehost.exe", "yourphone.exe", "yourphoneserver.exe"],
     "what": "SHOWS YOUR PHONE'S TEXTS AND CALLS ON THE PC", "url": "https://support.microsoft.com/en-us/topic/phone-link-requirements-and-setup-cd2a1ee7-75a7-66a6-9d4e-bf22e735f9e3", "on": True,
     "pkgs": ["Microsoft.YourPhone_8wekyb3d8bbwe"]},
    {"key": "copilot", "label": "COPILOT", "exes": ["copilot.exe", "microsoft.copilot.exe"],
     "what": "MICROSOFT'S AI CHAT APP", "url": "https://support.microsoft.com/en-US/microsoft-copilot/getting-started-with-copilot-on-Windows", "on": True,
     "pkgs": ["Microsoft.Copilot_8wekyb3d8bbwe"]},
    {"key": "cortana", "label": "CORTANA", "exes": ["cortana.exe"],
     "what": "OLD VOICE HELPER // MICROSOFT ENDED IT IN 2023", "url": "https://support.microsoft.com/cortana", "on": True,
     "pkgs": ["Microsoft.549981C3F5F10_8wekyb3d8bbwe"]},
    {"key": "clipchamp", "label": "CLIPCHAMP", "exes": ["clipchamp.exe"],
     "what": "VIDEO EDITOR THAT COMES WITH WINDOWS", "url": "https://support.microsoft.com/en-us/clipchamp/what-is-clipchamp", "on": True,
     "pkgs": ["Clipchamp.Clipchamp_yxz26nhyzhsrt"]},
    {"key": "gamebar", "label": "GAME BAR", "exes": ["gamebar.exe", "gamebarftserver.exe", "gamebarpresencewriter.exe"],
     "what": "WIN + G OVERLAY // CLIPS, SCREENSHOTS, XBOX CHAT", "url": "https://microsoft.com/en-us/windows/tips/game-bar", "on": False,
     "warn": "SOME GAMES NEED IT", "pkgs": ["Microsoft.XboxGamingOverlay_8wekyb3d8bbwe"],
     "regs": [(r"System\GameConfigStore", "GameDVR_Enabled", 0), (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0)]},
    {"key": "xbox", "label": "XBOX APP", "exes": ["xboxpcapp.exe", "xboxpcappft.exe"],
     "what": "STORE AND LAUNCHER FOR PC GAME PASS GAMES", "url": "https://xbox.com/apps/xbox-app-on-pc", "on": False,
     "warn": "SOME GAMES NEED IT", "pkgs": ["Microsoft.GamingApp_8wekyb3d8bbwe"]},
    {"key": "teams", "label": "TEAMS", "exes": ["ms-teams.exe", "msteams.exe"],
     "what": "MICROSOFT'S CHAT AND CALL APP", "url": "https://support.microsoft.com/office/get-started-with-chat-in-windows-11-e6b36559-3ddd-4b10-a36f-b09bc96480a6", "on": False,
     "note": "WORK CHATS TOO", "pkgs": ["MSTeams_8wekyb3d8bbwe", "MicrosoftTeams_8wekyb3d8bbwe"]},
    {"key": "onedrive", "label": "ONEDRIVE", "exes": ["onedrive.exe"],
     "what": "BACKS UP AND SYNCS FILES TO MICROSOFT'S CLOUD", "url": "https://support.microsoft.com/en-US/onedrive/turn-off-disable-or-uninstall-onedrive", "on": False,
     "note": "SYNCS YOUR FILES", "runs": ["OneDrive"]},
]
BY_KEY = {b["key"]: b for b in BLOAT}
BG_PATH = r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications"
TASK_PATH = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\SystemAppData"
RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_PATH = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
DEMO = {"kept": {}, "gone": {}}
SAVE = [lambda key, value: None]
DEMO_RUNNING = [("widgets", 186), ("phone", 142), ("copilot", 96), ("gamebar", 58), ("onedrive", 74)]


# --== READING ==--

# -= Bloat that is running now, with its RAM, from program totals =-
def running(totals):
    low = {}
    for name, used in totals.items():
        low[name.lower()] = low.get(name.lower(), 0) + used
    out = []
    for b in BLOAT:
        used = sum(low.get(e, 0) for e in b["exes"])
        if any(e in low for e in b["exes"]):
            out.append(row(b, used))
    return out


# -= One checklist row for the page =-
def row(b, used):
    return {"key": b["key"], "label": b["label"], "bytes": used, "on": b["on"],
     "what": b["what"], "note": b.get("note", ""), "warn": b.get("warn", "")}


# -= What the page needs: running bloat and what is kept away =-
def view(totals=None, demo=False):
    kept = DEMO["kept"] if demo else (CFG.get("bloat_kept") or {})
    gone = [k for k, t in DEMO["gone"].items() if time.time() - t < 30]
    run = [row(BY_KEY[k], mb * 2**20) for k, mb in DEMO_RUNNING if k not in kept and k not in gone] if demo else running(totals or {})
    return {"running": run, "kept": [{"key": k, "label": BY_KEY[k]["label"], "warn": BY_KEY[k].get("warn", "")} for k in kept if k in BY_KEY]}


# --== ENDING ==--

# -= End the picked bloat; with keep, switch off what starts it again =-
def bye(watch, keys, keep, demo=False):
    keys = [k for k in dict.fromkeys(keys) if k in BY_KEY]
    if not keys:
        return {"ok": False, "error": "NOTHING PICKED"}
    if demo:
        freed = sum(mb for k, mb in DEMO_RUNNING if k in keys) * 2**20
        DEMO["gone"].update({k: time.time() for k in keys})
        if keep:
            DEMO["kept"].update({k: [] for k in keys})
        return {"ok": True, "freed": freed, "ended": keys, "kept": keys if keep else [], "denied": [], "demo": True}
    totals = getattr(watch, "last", {}) or {}
    ended, denied, freed, kept, changes = [], [], 0, [], dict(CFG.get("bloat_kept") or {})
    for k in keys:
        b = BY_KEY[k]
        names = [n for n in list(watch.pids) if n.lower() in b["exes"]]
        fulls = package_names(watch, names, b.get("pkgs", []))
        hit = False
        for n in names:
            r = watch.kill(n)
            if r.get("ok"):
                hit = True
                freed += totals.get(n, 0)
            elif r.get("error") == "ACCESS DENIED":
                denied.append(k)
        if hit:
            ended.append(k)
        if keep and IS_WIN:
            done = keep_away(b, fulls)
            if done:
                changes[k] = changes.get(k, []) + done
                kept.append(k)
    if keep:
        SAVE[0]("bloat_kept", changes)
    log(f"BYE BYE BLOAT: ended {', '.join(ended) or 'none'}, kept away {', '.join(kept) or 'none'}, {freed / 2**20:.0f} MB")
    return {"ok": bool(ended or kept), "freed": freed, "ended": ended, "kept": kept, "denied": sorted(set(denied)),
            "error": "" if ended or kept else ("ACCESS DENIED" if denied else "NOT RUNNING")}


# -= Full app package names, read from where the running exes live =-
def package_names(watch, names, fams):
    out = set()
    for n in names:
        for pid in watch.pids.get(n, []):
            try:
                path = psutil.Process(pid).exe()
            except psutil.Error:
                continue
            m = re.search(r"\\WindowsApps\\([^\\]+)\\", path, re.I)
            if m and any(fam_of(m.group(1)) == f.lower() for f in fams):
                out.add(m.group(1))
    return sorted(out)


# -= Package family from a full package name (name_version_arch_res_publisher) =-
def fam_of(full):
    parts = full.split("_")
    return f"{parts[0]}_{parts[-1]}".lower() if len(parts) >= 2 else full.lower()


# --== KEEP AWAY ==--
# The same per-user switches Windows shows: background app access, startup apps, Run entries. No admin needed.

# -= Switch off what starts this bloat; returns the old values so it can be let back =-
def keep_away(b, fulls):
    done = []
    for fam in b.get("pkgs", []):
        names = set(fulls) | {n for n in subkeys(BG_PATH) if fam_of(n) == fam.lower()}
        for full in names:
            for name in ("Disabled", "DisabledByUser"):
                done += put(rf"{BG_PATH}\{full}", name, winreg.REG_DWORD, 1)
        for task in subkeys(rf"{TASK_PATH}\{fam}"):
            path = rf"{TASK_PATH}\{fam}\{task}"
            if read(path, "State") is not None:
                done += put(path, "State", winreg.REG_DWORD, 1)
    for name in b.get("runs", []):
        if read(RUN_PATH, name) is not None:
            done += put(APPROVED_PATH, name, winreg.REG_BINARY, bytes([3] + [0] * 11))
    for path, name, value in b.get("regs", []):
        done += put(path, name, winreg.REG_DWORD, value)
    return done


# -= Open Microsoft's own page about one item in the default browser =-
def about(key, demo=False):
    b = BY_KEY.get(key)
    if not b:
        return {"ok": False, "error": "NOT ON THE LIST"}
    if not demo:
        import webbrowser
        webbrowser.open(b["url"])
    return {"ok": True, "url": b["url"], "demo": demo}


# -= Undo keep-away for one program =-
def let_back(key, demo=False):
    if demo:
        return {"ok": DEMO["kept"].pop(key, None) is not None}
    kept = dict(CFG.get("bloat_kept") or {})
    if key not in kept:
        return {"ok": False, "error": "NOT KEPT AWAY"}
    failed = 0
    for path, name, kind, old in reversed(kept.pop(key)):
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as h:
                if old is None:
                    try:
                        winreg.DeleteValue(h, name)
                    except FileNotFoundError:
                        pass
                else:
                    winreg.SetValueEx(h, name, 0, kind, bytes.fromhex(old) if kind == winreg.REG_BINARY else old)
        except OSError as err:
            failed += 1
            log(f"BLOAT LET BACK {key}: {path}\\{name}: {err}")
    SAVE[0]("bloat_kept", kept)
    log(f"BLOAT LET BACK: {key}")
    return {"ok": not failed, "error": f"{failed} SWITCHES NOT RESTORED" if failed else ""}


# -= Set one HKCU value; returns the undo record, or nothing if unchanged or refused =-
def put(path, name, kind, value):
    old = read(path, name)
    if old is not None and old[1] == value:
        return []
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as h:
            winreg.SetValueEx(h, name, 0, kind, value)
    except OSError as err:
        log(f"BLOAT KEEP AWAY {path}\\{name}: {err}")
        return []
    was = None if old is None else (old[1].hex() if isinstance(old[1], bytes) else old[1])
    return [[path, name, old[0] if old else kind, was]]


# -= (type, value) of one HKCU value, or None =-
def read(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as h:
            value, kind = winreg.QueryValueEx(h, name)
            return kind, value
    except OSError:
        return None


# -= Names of the subkeys under one HKCU key =-
def subkeys(path):
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as h:
            i = 0
            while True:
                try:
                    out.append(winreg.EnumKey(h, i))
                except OSError:
                    break
                i += 1
    except OSError:
        pass
    return out
