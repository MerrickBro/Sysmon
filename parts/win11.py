# --== WINDOWS 11 SWITCHES AND APPS ==--
import json
import subprocess
import threading

from parts import bloat
from parts.core import APP_DIR, CFG, IS_WIN, log

if IS_WIN:
    import winreg

# --== LISTS ==--
# Switch: key, group, label, what, regs (path, name, value; a path starting HKLM\ is machine wide). App: key, label, package names, warning.

ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
AI = r"Software\Policies\Microsoft\Windows\WindowsAI"
SWITCHES = [
    {"key": "copilot", "group": "AI", "label": "COPILOT", "what": "TASKBAR BUTTON AND WIN + C",
     "regs": [(r"Software\Policies\Microsoft\Windows\WindowsCopilot", "TurnOffWindowsCopilot", 1), (ADV, "ShowCopilotButton", 0)]},
    {"key": "recall", "group": "AI", "label": "RECALL", "what": "SCREEN SNAPSHOTS ON COPILOT+ PCS",
     "regs": [(AI, "DisableAIDataAnalysis", 1), ("HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsAI", "AllowRecallEnablement", 0)]},
    {"key": "clicktodo", "group": "AI", "label": "CLICK TO DO", "what": "AI ACTIONS ON WHAT IS ON SCREEN", "regs": [(AI, "DisableClickToDo", 1)]},
    {"key": "appai", "group": "AI", "label": "AI IN PAINT AND NOTEPAD", "what": "IMAGE CREATOR, REWRITE",
     "regs": [(r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint", "DisableCocreator", 1),
              (r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint", "DisableGenerativeFill", 1),
              (r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint", "DisableImageCreator", 1),
              (r"HKLM\SOFTWARE\Policies\WindowsNotepad", "DisableAIFeatures", 1)]},
    {"key": "startrecs", "group": "ADS AND TIPS", "label": "START MENU RECOMMENDATIONS", "what": "SUGGESTED APPS AND SITES", "regs": [(ADV, "Start_IrisRecommendations", 0)]},
    {"key": "locktips", "group": "ADS AND TIPS", "label": "LOCK SCREEN TIPS", "what": "FUN FACTS AND OFFERS",
     "regs": [(CDM, "RotatingLockScreenOverlayEnabled", 0), (CDM, "SubscribedContent-338387Enabled", 0)]},
    {"key": "offers", "group": "ADS AND TIPS", "label": "SETTINGS AND TIP OFFERS", "what": "SUGGESTIONS IN SETTINGS AND NOTIFICATIONS",
     "regs": [(CDM, "SubscribedContent-338393Enabled", 0), (CDM, "SubscribedContent-353694Enabled", 0), (CDM, "SubscribedContent-353696Enabled", 0),
              (CDM, "SubscribedContent-338389Enabled", 0), (CDM, "SilentInstalledAppsEnabled", 0)]},
    {"key": "bing", "group": "SEARCH", "label": "BING IN START SEARCH", "what": "WEB RESULTS WHEN YOU SEARCH THE PC",
     "regs": [(r"Software\Policies\Microsoft\Windows\Explorer", "DisableSearchBoxSuggestions", 1)]},
    {"key": "highlights", "group": "SEARCH", "label": "SEARCH HIGHLIGHTS", "what": "PICTURE OF THE DAY IN THE SEARCH BOX",
     "regs": [(r"Software\Microsoft\Windows\CurrentVersion\SearchSettings", "IsDynamicSearchBoxEnabled", 0)]},
    {"key": "usage", "group": "PRIVACY", "label": "USAGE DATA", "what": "OPTIONAL DIAGNOSTIC DATA TO MICROSOFT",
     "regs": [(r"HKLM\SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 1),
              (r"Software\Microsoft\Windows\CurrentVersion\Privacy", "TailoredExperiencesWithDiagnosticDataEnabled", 0)]},
    {"key": "adid", "group": "PRIVACY", "label": "AD ID", "what": "LETS APPS TAILOR ADS", "regs": [(r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", 0)]},
    {"key": "activity", "group": "PRIVACY", "label": "ACTIVITY HISTORY", "what": "WHAT YOU OPENED, SENT TO MICROSOFT",
     "regs": [(r"HKLM\SOFTWARE\Policies\Microsoft\Windows\System", "PublishUserActivities", 0), (r"HKLM\SOFTWARE\Policies\Microsoft\Windows\System", "UploadUserActivities", 0)]},
]
APPS = [
    {"key": "clipchamp", "label": "CLIPCHAMP", "pkgs": ["Clipchamp.Clipchamp"]},
    {"key": "news", "label": "NEWS", "pkgs": ["Microsoft.BingNews"]},
    {"key": "weather", "label": "WEATHER", "pkgs": ["Microsoft.BingWeather"]},
    {"key": "solitaire", "label": "SOLITAIRE", "pkgs": ["Microsoft.MicrosoftSolitaireCollection"]},
    {"key": "feedback", "label": "FEEDBACK HUB", "pkgs": ["Microsoft.WindowsFeedbackHub"]},
    {"key": "devhome", "label": "DEV HOME", "pkgs": ["Microsoft.Windows.DevHome"]},
    {"key": "todo", "label": "TO DO", "pkgs": ["Microsoft.Todos"]},
    {"key": "m365", "label": "MICROSOFT 365 COPILOT", "pkgs": ["Microsoft.MicrosoftOfficeHub"]},
    {"key": "outlook", "label": "OUTLOOK (NEW)", "pkgs": ["Microsoft.OutlookForWindows"]},
    {"key": "copilot", "label": "COPILOT", "pkgs": ["Microsoft.Copilot"]},
    {"key": "teams", "label": "TEAMS", "pkgs": ["MSTeams", "MicrosoftTeams"]},
    {"key": "phone", "label": "PHONE LINK", "pkgs": ["Microsoft.YourPhone"]},
    {"key": "xbox", "label": "XBOX APP", "pkgs": ["Microsoft.GamingApp"], "warn": "SOME GAMES NEED IT"},
    {"key": "gamebar", "label": "GAME BAR", "pkgs": ["Microsoft.XboxGamingOverlay"], "warn": "SOME GAMES NEED IT"},
]
SWITCH_BY, APP_BY = {s["key"]: s for s in SWITCHES}, {a["key"]: a for a in APPS}
DEMO = {"off": {"copilot", "startrecs"}, "apps": {"clipchamp", "news", "weather", "solitaire", "feedback", "devhome", "outlook", "copilot", "teams", "phone", "xbox", "gamebar"}}
SCRIPT = APP_DIR / "tools" / "Win11Debloat" / "Win11Debloat.ps1"
SAVE = [lambda key, value: None]
RUN = [None]
BUSY = {"on": False, "last": ""}
LOCK = threading.Lock()


# --== READING ==--

# -= Run one PowerShell line and give back (ok, text) =-
def shell(line, wait=120):
    if RUN[0]:
        return RUN[0](line)
    if not IS_WIN:
        return False, ""
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", line], capture_output=True, text=True, timeout=wait, creationflags=0x08000000)
        return done.returncode == 0, (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.SubprocessError) as err:
        return False, str(err)


# -= True when every value of a switch already reads as switched off =-
def is_off(s, read=None):
    read = read or bloat.read
    return all((read(path, name) or (None, None))[1] == value for path, name, value in s["regs"])


# -= Package names installed for this user =-
def installed():
    ok, text = shell("Get-AppxPackage | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress", 40)
    try:
        names = json.loads(text) if ok and text.strip() else []
    except ValueError:
        names = []
    return {str(n).lower() for n in (names if isinstance(names, list) else [names])}


# -= What the screen needs: each switch with its state, the listed apps that are installed, and what Sysmon switched =-
def view(demo=False):
    mine = CFG.get("win11_kept") or {}
    if demo:
        switches = [{**row(s), "off": s["key"] in DEMO["off"], "mine": s["key"] in DEMO["off"]} for s in SWITCHES]
        apps = [app_row(a) for a in APPS if a["key"] in DEMO["apps"]]
    else:
        have = installed() if IS_WIN else set()
        switches = [{**row(s), "off": IS_WIN and is_off(s), "mine": s["key"] in mine} for s in SWITCHES]
        apps = [app_row(a) for a in APPS if any(p.lower() in have for p in a["pkgs"])]
    return {"ok": True, "switches": switches, "apps": apps, "busy": BUSY["on"], "last": BUSY["last"], "script": demo or SCRIPT.exists()}


# -= One switch row for the page =-
def row(s):
    return {"key": s["key"], "group": s["group"], "label": s["label"], "what": s["what"]}


# -= One app row for the page =-
def app_row(a):
    return {"key": a["key"], "label": a["label"], "warn": a.get("warn", "")}


# --== CHANGING ==--

# -= Ask Windows for a restore point; Windows refuses when protection is off or one was made in the last day =-
def restore_point():
    ok, text = shell("Checkpoint-Computer -Description 'Sysmon Windows 11 changes' -RestorePointType MODIFY_SETTINGS -ErrorAction Stop", 180)
    if not ok:
        log(f"RESTORE POINT NOT MADE: {text.strip()[:200]}")
    return ok


# -= Switch the picked switches off and uninstall the picked apps, in the background =-
def start(switches, apps, demo=False):
    switches, apps = [k for k in dict.fromkeys(switches) if k in SWITCH_BY], [k for k in dict.fromkeys(apps) if k in APP_BY]
    if not switches and not apps:
        return {"ok": False, "error": "NOTHING PICKED"}
    with LOCK:
        if BUSY["on"]:
            return {"ok": False, "error": "ALREADY RUNNING"}
        BUSY["on"] = True
    threading.Thread(target=apply, args=(switches, apps, demo), daemon=True).start()
    return {"ok": True}


# -= The work behind start: restore point, registry values with undo records, then the uninstalls =-
def apply(switches, apps, demo=False):
    try:
        if demo:
            DEMO["off"].update(switches)
            DEMO["apps"].difference_update(apps)
            BUSY["last"] = done_line(len(switches), len(apps), [], True)
            return BUSY["last"]
        saved = restore_point()
        kept = dict(CFG.get("win11_kept") or {})
        for k in switches:
            done = []
            for path, name, value in SWITCH_BY[k]["regs"]:
                done += bloat.put(path, name, winreg.REG_DWORD if IS_WIN else 4, value)
            if done:
                kept[k] = kept.get(k, []) + done
        if switches:
            SAVE[0]("win11_kept", kept)
        failed = []
        for k in apps:
            for pkg in APP_BY[k]["pkgs"]:
                ok, text = shell(f"Get-AppxPackage -Name '{pkg}' | Remove-AppxPackage -ErrorAction Stop", 180)
                if not ok:
                    failed.append(APP_BY[k]["label"])
                    log(f"UNINSTALL {pkg}: {text.strip()[:200]}")
        BUSY["last"] = done_line(len(switches), len(apps) - len(set(failed)), sorted(set(failed)), saved)
        log(f"WINDOWS 11: {BUSY['last']}")
        return BUSY["last"]
    finally:
        BUSY["on"] = False


# -= The line the screen shows when the work is over =-
def done_line(switches, apps, failed, saved):
    return f"{switches} SWITCHED OFF // {apps} UNINSTALLED" + (f" // COULD NOT REMOVE {', '.join(failed)}" if failed else "") + ("" if saved else " // NO RESTORE POINT")


# -= Open the bundled Win11Debloat script in its own window; Sysmon runs as admin, so the script does too =-
def open_script(demo=False, launch=None):
    if demo:
        return {"ok": True, "demo": True}
    if not SCRIPT.exists():
        return {"ok": False, "error": "WIN11DEBLOAT IS NOT IN THIS COPY"}
    try:
        (launch or subprocess.Popen)(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)], cwd=str(SCRIPT.parent), creationflags=0x00000010)
    except OSError as err:
        log(f"WIN11DEBLOAT DID NOT START: {err}")
        return {"ok": False, "error": "COULD NOT START IT"}
    log("WIN11DEBLOAT OPENED")
    return {"ok": True}


# -= Put back every value Sysmon changed for the switches =-
def undo(demo=False):
    if demo:
        DEMO["off"].clear()
        BUSY["last"] = "SWITCHES UNDONE"
        return {"ok": True, "back": 0}
    kept, back, left = dict(CFG.get("win11_kept") or {}), 0, {}
    for k, rows in kept.items():
        bad = [r for r in reversed(rows) if not put_back(*r)]
        back += len(rows) - len(bad)
        if bad:
            left[k] = bad
    SAVE[0]("win11_kept", left)
    log(f"WINDOWS 11 SWITCHES UNDONE: {back} VALUES")
    BUSY["last"] = "SWITCHES UNDONE" if not left else "SOME SWITCHES COULD NOT BE UNDONE"
    return {"ok": not left, "back": back, "error": "" if not left else "SOME VALUES NEED ADMIN"}


# -= Write one old value back, or delete the value when there was none =-
def put_back(path, name, kind, old):
    try:
        hive, sub = bloat.hive_of(path)
        with winreg.CreateKeyEx(hive, sub, 0, winreg.KEY_SET_VALUE) as h:
            if old is None:
                try:
                    winreg.DeleteValue(h, name)
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(h, name, 0, kind, bytes.fromhex(old) if kind == winreg.REG_BINARY else old)
        return True
    except OSError as err:
        log(f"WINDOWS 11 UNDO {path}\\{name}: {err}")
        return False
