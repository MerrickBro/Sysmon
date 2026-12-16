import ctypes
import struct
import time

from parts.core import CFG, IS_WIN, log

# --== EXTRA SERVICES ==--
# key, label, what it does, service names, ticked by default, note, warning

EXTRA = [
    {"key": "xbox", "label": "XBOX LIVE SERVICES", "names": ["XblAuthManager", "XblGameSave", "XboxNetApiSvc", "XboxGipSvc"],
     "what": "SIGN-IN AND SAVES FOR XBOX GAMES", "on": False, "term": "Xbox network", "warn": "GAME PASS GAMES NEED THEM"},
    {"key": "diagtrack", "label": "CONNECTED USER EXPERIENCE", "names": ["DiagTrack", "dmwappushservice"],
     "what": "SENDS USAGE DATA TO MICROSOFT", "on": True, "term": ""},
    {"key": "sysmain", "label": "SYSMAIN", "names": ["SysMain"], "what": "PRELOADS APPS YOU OPEN OFTEN", "on": True, "term": ""},
    {"key": "maps", "label": "DOWNLOADED MAPS MANAGER", "names": ["MapsBroker"], "what": "UPDATES OFFLINE MAPS", "on": True},
    {"key": "geo", "label": "GEOLOCATION", "names": ["lfsvc"], "what": "TELLS APPS WHERE THE PC IS", "on": True},
    {"key": "wer", "label": "ERROR REPORTING", "names": ["WerSvc"], "what": "SENDS CRASH REPORTS TO MICROSOFT", "on": True},
    {"key": "fax", "label": "FAX", "names": ["Fax"], "what": "SENDS AND RECEIVES FAXES", "on": True},
    {"key": "retail", "label": "RETAIL DEMO", "names": ["RetailDemo"], "what": "SHOP DISPLAY MODE", "on": True},
    {"key": "remotereg", "label": "REMOTE REGISTRY", "names": ["RemoteRegistry"], "what": "LETS OTHER PCS EDIT THE REGISTRY", "on": True},
    {"key": "wmp", "label": "MEDIA PLAYER SHARING", "names": ["WMPNetworkSvc"], "what": "SHARES MUSIC OVER THE NETWORK", "on": True},
    {"key": "search", "label": "WINDOWS SEARCH", "names": ["WSearch"], "what": "INDEXES FILES", "on": False, "note": "START MENU SEARCH GETS SLOWER"},
    {"key": "delltech", "label": "DELL TECHHUB", "names": ["DellTechHub"], "what": "BACKGROUND HELPER FOR DELL'S APPS", "on": False,
     "term": "Dell Core Services", "note": "DELL UPDATES AND MYDELL USE IT"},
    {"key": "dellsupport", "label": "DELL SUPPORTASSIST", "names": ["SupportAssistAgent", "Dell SupportAssist Remediation", "DellClientManagementService", "DDVDataCollector", "DDVRulesProcessor", "DDVCollectorSvcApi"],
     "what": "DELL'S CHECKUPS AND DATA COLLECTION", "on": False, "term": "Dell SupportAssist", "note": "DELL SUPPORT TOOLS STOP WORKING"},
    {"key": "spooler", "label": "PRINT SPOOLER", "names": ["Spooler"], "what": "QUEUES PRINT JOBS", "on": False, "note": "NEEDED TO PRINT"},
]
BY_KEY = {e["key"]: e for e in EXTRA}
STARTS = {0: "WITH WINDOWS", 1: "WITH WINDOWS", 2: "WITH WINDOWS", 3: "WHEN NEEDED", 4: "NEVER"}
DEMO = {"kept": {"fax": []}, "gone": {}}
DEMO_RUNNING = [("xbox", 38), ("diagtrack", 24), ("sysmain", 96), ("maps", 6), ("geo", 9), ("search", 142), ("spooler", 12)]
SAVE = [lambda key, value: None]
MAP = [None]


# --== SERVICE MANAGER ==--

class Scm:
    ERRORS = {5: "ACCESS DENIED", 1051: "OTHER SERVICES NEED IT", 1060: "NOT INSTALLED", 1072: "BEING REMOVED"}

    def __init__(self):
        self.adv = ctypes.WinDLL("advapi32", use_last_error=True)
        a = self.adv
        a.OpenSCManagerW.restype = a.OpenServiceW.restype = ctypes.c_void_p
        a.OpenSCManagerW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong]
        a.OpenServiceW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_ulong]
        a.CloseServiceHandle.argtypes = [ctypes.c_void_p]
        a.QueryServiceStatus.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        a.ControlService.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        a.QueryServiceConfigW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
        a.QueryServiceConfig2W.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
        a.ChangeServiceConfigW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong] + [ctypes.c_void_p] * 7
        a.ChangeServiceConfig2W.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]

    # -= Run one call on an open service; returns its result or an error text =-
    def use(self, name, access, call):
        scm = self.adv.OpenSCManagerW(None, None, 0x0001)
        if not scm:
            return self.error()
        try:
            svc = self.adv.OpenServiceW(scm, name, access)
            if not svc:
                return self.error()
            try:
                return call(svc)
            finally:
                self.adv.CloseServiceHandle(svc)
        finally:
            self.adv.CloseServiceHandle(scm)

    # -= Text for the last Windows error =-
    def error(self):
        code = ctypes.get_last_error()
        return self.ERRORS.get(code, f"WINDOWS ERROR {code}")

    # -= (start type, delayed start) of one service, or an error text =-
    def start(self, name):
        got = self.config(name)
        return (got["start"], got["late"]) if isinstance(got, dict) else got

    # -= Start type, delayed start, command line and display name of one service, or an error text =-
    def config(self, name):
        class Config(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("start", ctypes.c_ulong), ("error", ctypes.c_ulong), ("path", ctypes.c_wchar_p), ("group", ctypes.c_wchar_p),
                        ("tag", ctypes.c_ulong), ("needs", ctypes.c_void_p), ("user", ctypes.c_wchar_p), ("display", ctypes.c_wchar_p)]

        def read(svc):
            buf, need = ctypes.create_string_buffer(8192), ctypes.c_ulong()
            if not self.adv.QueryServiceConfigW(svc, buf, 8192, ctypes.byref(need)):
                return self.error()
            got = ctypes.cast(buf, ctypes.POINTER(Config))[0]
            late = ctypes.create_string_buffer(8)
            ok = self.adv.QueryServiceConfig2W(svc, 3, late, 8, ctypes.byref(need))
            return {"start": got.start, "late": bool(ok and struct.unpack_from("<I", late)[0]), "path": got.path or "", "display": got.display or name}
        return self.use(name, 0x0001, read)

    # -= Set the start type (2 with Windows, 3 when needed, 4 never); returns an error text or "" =-
    def set_start(self, name, kind, late=False):
        def write(svc):
            if not self.adv.ChangeServiceConfigW(svc, 0xFFFFFFFF, kind, 0xFFFFFFFF, None, None, None, None, None, None, None):
                return self.error()
            if kind == 2:
                self.adv.ChangeServiceConfig2W(svc, 3, ctypes.byref(ctypes.c_ulong(1 if late else 0)))
            return ""
        return self.use(name, 0x0002, write)

    # -= Ask one service to stop and wait up to 4 s; returns an error text or "" =-
    def stop(self, name):
        def halt(svc):
            status = ctypes.create_string_buffer(28)
            if not self.adv.ControlService(svc, 1, status):
                code = ctypes.get_last_error()
                if code != 1062:
                    return self.ERRORS.get(code, f"WINDOWS ERROR {code}")
            end = time.time() + 4
            while time.time() < end:
                if self.adv.QueryServiceStatus(svc, status) and struct.unpack_from("<II", status)[1] == 1:
                    return ""
                time.sleep(0.2)
            return "STILL STOPPING"
        return self.use(name, 0x0024, halt)


SCM = [None]


# -= The service manager, opened on first use =-
def scm():
    if SCM[0] is None and IS_WIN:
        SCM[0] = Scm()
    return SCM[0]


# --== READING ==--

# -= Running services by lower-case name, with the pid that hosts each =-
def running_pids():
    smap, out = MAP[0], {}
    for pid, svcs in (dict(smap.by_pid) if smap else {}).items():
        for name, _, _ in svcs:
            out[name.lower()] = pid
    return out


# -= True when a host process runs only this entry's services =-
def alone(entry, pid):
    smap, mine = MAP[0], {n.lower() for n in entry["names"]}
    return not [s for s in ((smap.by_pid.get(pid) if smap else None) or []) if s[0].lower() not in mine]


# -= Bytes one entry holds: hosts that run nothing else =-
def held(entry, pids, rows):
    total = 0
    for pid in {pids[n.lower()] for n in entry["names"] if n.lower() in pids}:
        if alone(entry, pid) and rows.get(pid):
            total += rows[pid][1]
    return total


# -= One checklist row for the page =-
def row(e, used, count):
    return {"key": e["key"], "label": e["label"] + (f" ({count})" if len(e["names"]) > 1 else ""), "bytes": used, "on": e["on"],
            "what": e["what"], "note": e.get("note", ""), "warn": e.get("warn", "")}


# -= What the page needs: extra services running now and the ones kept away =-
def view(rows=None, demo=False):
    kept = DEMO["kept"] if demo else (CFG.get("svc_kept") or {})
    if demo:
        gone = [k for k, t in DEMO["gone"].items() if time.time() - t < 30]
        run = [row(BY_KEY[k], mb * 2**20, len(BY_KEY[k]["names"])) for k, mb in DEMO_RUNNING if k not in kept and k not in gone]
    else:
        pids, run = running_pids(), []
        for e in EXTRA:
            live = [n for n in e["names"] if n.lower() in pids]
            if live:
                run.append(row(e, held(e, pids, rows or {}), len(live)))
    return {"running": run, "kept": [{"key": k, "label": BY_KEY[k]["label"], "warn": BY_KEY[k].get("warn", "")} for k in kept if k in BY_KEY]}


# --== STOPPING ==--

# -= Stop the picked services; with keep, set them to never start and remember how they started =-
def bye(keys, keep, rows=None, demo=False):
    keys = [k for k in dict.fromkeys(keys) if k in BY_KEY]
    if not keys:
        return {"ok": False, "error": "NOTHING PICKED"}
    if demo:
        freed = sum(mb for k, mb in DEMO_RUNNING if k in keys) * 2**20
        DEMO["gone"].update({k: time.time() for k in keys})
        if keep:
            DEMO["kept"].update({k: [] for k in keys})
        return {"ok": True, "freed": freed, "ended": keys, "kept": keys if keep else [], "denied": [], "demo": True}
    man, pids = scm(), running_pids()
    if not man:
        return {"ok": False, "error": "WINDOWS ONLY"}
    ended, denied, kept, freed, why, changes = [], [], [], 0, "", dict(CFG.get("svc_kept") or {})
    for k in keys:
        e = BY_KEY[k]
        used, hit = held(e, pids, rows or {}), False
        for name in e["names"]:
            if keep:
                old = man.start(name)
                if isinstance(old, tuple) and old[0] != 4:
                    err = man.set_start(name, 4)
                    if err:
                        why = why or err
                    else:
                        changes[k] = [r for r in changes.get(k, []) if r[0] != name] + [[name, old[0], old[1]]]
            if name.lower() in pids:
                err = man.stop(name)
                if err == "ACCESS DENIED":
                    denied.append(k)
                hit = hit or not err
                why = why or err
        if hit:
            ended.append(k)
            freed += used
        if keep and k in changes:
            kept.append(k)
    if keep:
        SAVE[0]("svc_kept", changes)
    log(f"EXTRA SERVICES: stopped {', '.join(ended) or 'none'}, kept away {', '.join(kept) or 'none'}, {freed / 2**20:.0f} MB")
    return {"ok": bool(ended or kept), "freed": freed, "ended": ended, "kept": kept, "denied": sorted(set(denied)),
            "error": "" if ended or kept else (why or "NOT RUNNING")}


# -= Give one kept-away entry its old start types back =-
def let_back(key, demo=False):
    if demo:
        return {"ok": DEMO["kept"].pop(key, None) is not None}
    kept, man = dict(CFG.get("svc_kept") or {}), scm()
    if key not in kept:
        return {"ok": False, "error": "NOT KEPT AWAY"}
    if not man:
        return {"ok": False, "error": "WINDOWS ONLY"}
    left = []
    for name, kind, late in kept[key]:
        err = man.set_start(name, kind, late)
        if err and err != "NOT INSTALLED":
            left.append([name, kind, late])
            log(f"SERVICE LET BACK {name}: {err}")
    if left:
        kept[key] = left
    else:
        kept.pop(key)
    SAVE[0]("svc_kept", kept)
    log(f"SERVICE LET BACK: {key}")
    return {"ok": not left, "error": f"{len(left)} NOT RESTORED" if left else ""}
