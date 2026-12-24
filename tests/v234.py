import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SYSMON_DATA"] = tempfile.mkdtemp()

import monitor
from parts import about, bloat, services

# --== EXTRA SERVICES ==--

APPS = {}


class FakeScm:
    def __init__(self):
        self.starts = {"sysmain": (2, True), "diagtrack": (2, False), "dmwappushservice": (3, False), "spooler": (2, False)}
        self.stopped, self.refuse = [], set()

    def start(self, name):
        return self.starts.get(name.lower(), "NOT INSTALLED")

    def config(self, name):
        self.asked = getattr(self, "asked", []) + [name]
        return {"path": APPS[name], "display": name} if name in APPS else "NOT INSTALLED"

    def set_start(self, name, kind, late=False):
        if name.lower() in self.refuse:
            return "ACCESS DENIED"
        if name.lower() not in self.starts:
            return "NOT INSTALLED"
        self.starts[name.lower()] = (kind, late)
        return ""

    def stop(self, name):
        if name.lower() in self.refuse:
            return "ACCESS DENIED"
        self.stopped.append(name)
        return ""


class FakeMap:
    by_pid = {10: [("SysMain", "SysMain", "SysMain")], 11: [("DiagTrack", "Telemetry", "DiagTrack"), ("Themes", "Themes", "Themes")], 12: [("Spooler", "Print Spooler", "Spooler")]}

    def note(self, name):
        return "Maintains and improves system performance over time."


saved = {}
services.SAVE[0] = lambda k, v: (saved.__setitem__(k, v), services.CFG.__setitem__(k, v))
services.MAP[0], services.SCM[0] = FakeMap(), FakeScm()
rows = {10: ("svc:sysmain", 96 * 2**20), 11: ("svc:other", 40 * 2**20), 12: ("svc:spooler", 12 * 2**20)}
services.CFG["svc_kept"] = {}
assert monitor.DEFAULT_CONFIG["svc_kept"] == {} and "svc_kept" not in monitor.EDITABLE, "undo records are never a setting"
assert not {n.lower() for e in services.EXTRA for n in e["names"]} & monitor.ServiceMap.CRITICAL, "nothing Windows needs is on the list"
assert services.BY_KEY["delltech"]["names"] == ["DellTechHub"] and not services.BY_KEY["delltech"]["on"] and not services.BY_KEY["dellsupport"]["on"], "maker services are listed and unticked"
assert all(e["what"] == e["what"].upper() and e["names"] for e in services.EXTRA) and len(services.BY_KEY) == len(services.EXTRA)
view = services.view(rows)
got = {r["key"]: r for r in view["running"]}
assert set(got) == {"sysmain", "diagtrack", "spooler"} and got["sysmain"]["bytes"] == 96 * 2**20, view
assert got["diagtrack"]["bytes"] == 0, "a host shared with another service is not counted as freed"
assert got["spooler"]["on"] is False and got["sysmain"]["on"] is True

r = services.bye(["sysmain", "nope"], False, rows)
assert r["ok"] and r["ended"] == ["sysmain"] and r["kept"] == [] and r["freed"] == 96 * 2**20 and services.SCM[0].stopped == ["SysMain"], r
assert services.SCM[0].starts["sysmain"] == (2, True) and "svc_kept" not in saved, "stop alone changes no start type"
r = services.bye(["sysmain", "diagtrack"], True, rows)
assert r["ok"] and r["kept"] == ["sysmain", "diagtrack"], r
assert saved["svc_kept"] == {"sysmain": [["SysMain", 2, True]], "diagtrack": [["DiagTrack", 2, False], ["dmwappushservice", 3, False]]}, saved
assert services.SCM[0].starts["sysmain"][0] == 4 and services.SCM[0].starts["dmwappushservice"][0] == 4
assert [k["key"] for k in services.view(rows)["kept"]] == ["sysmain", "diagtrack"]
services.bye(["sysmain"], True, rows)
assert saved["svc_kept"]["sysmain"] == [["SysMain", 2, True]], "keeping away twice keeps the first start type"
assert services.let_back("sysmain")["ok"] and services.SCM[0].starts["sysmain"] == (2, True) and "sysmain" not in saved["svc_kept"]
services.SCM[0].refuse = {"diagtrack"}
r = services.let_back("diagtrack")
assert not r["ok"] and saved["svc_kept"]["diagtrack"] == [["DiagTrack", 2, False]] and services.SCM[0].starts["dmwappushservice"] == (3, False), r
r = services.bye(["diagtrack"], False, rows)
assert not r["ok"] and r["denied"] == ["diagtrack"] and r["error"] == "ACCESS DENIED", r
assert services.let_back("fax")["error"] == "NOT KEPT AWAY" and services.bye([], True)["error"] == "NOTHING PICKED"
services.SCM[0].refuse = set()
assert services.let_back("diagtrack")["ok"] and saved["svc_kept"] == {}

# --== SERVICES FROM INSTALLED PROGRAMS ==--

APPS.update({"Steam Client Service": r'"C:\Program Files (x86)\Common Files\Steam\steamservice.exe" /RunAsService', "Themes": r"C:\Windows\system32\svchost.exe -k netsvcs",
             "SomeAV": r'"C:\Program Files\Malwarebytes\Anti-Malware\MBAMService.exe"', "edgeupdate": r'"C:\Program Files (x86)\Microsoft\EdgeUpdate\MicrosoftEdgeUpdate.exe" /svc',
             "BEService": r'"C:\Program Files (x86)\Common Files\BattlEye\BEService.exe"', "Plain": r"C:\Program Files\Plain App\plain.exe -x", "Early": r"system32\early.exe"})
real = services.MAP[0].by_pid
services.MAP[0].by_pid = {20 + i: [(n, n, n)] for i, n in enumerate(APPS)} | {40: [("PerUser", "PerUser", "PerUser_1a2b3")]}
services.SCM[0].starts.update({"steam client service": (3, False)})
got = {r["key"]: r for r in services.view(rows)["running"]}
assert set(got) == {"app:Steam Client Service", "app:BEService", "app:Plain"}, got
assert not any(r["on"] for r in got.values()) and got["app:Steam Client Service"]["what"] == "PART OF STEAM" and got["app:BEService"]["warn"] and got["app:Plain"]["what"] == "PART OF PLAIN APP"
services.view(rows)
assert services.SCM[0].asked.count("Plain") == 1 and "PerUser" not in services.SCM[0].asked, "each service is looked up once"
assert services.bye(["app:Themes", "app:SomeAV", "app:edgeupdate", "app:Dhcp"], True, rows)["error"] == "NOTHING PICKED", "only what is on the page can be stopped"
r = services.bye(["app:Steam Client Service"], True, rows)
assert r["ok"] and saved["svc_kept"] == {"app:Steam Client Service": [["Steam Client Service", 3, False]]} and services.SCM[0].starts["steam client service"][0] == 4, r
services.MAP[0].by_pid = {}
assert services.view(rows)["kept"] == [{"key": "app:Steam Client Service", "label": "STEAM CLIENT SERVICE", "warn": ""}]
assert services.let_back("app:Steam Client Service")["ok"] and services.SCM[0].starts["steam client service"] == (3, False) and saved["svc_kept"] == {}
services.MAP[0].by_pid = real
APPS.clear()
assert services.BY_KEY["nvapp"]["names"][0] == "NvContainerLocalSystem" and not services.BY_KEY["nvapp"]["on"] and not services.BY_KEY["nvscreen"]["on"]
assert all(not e["on"] for e in services.EXTRA if e.get("warn")), "nothing with a warning starts ticked"
assert len(services.LISTED) == sum(len(e["names"]) for e in services.EXTRA), "no service is listed twice"

demo = services.view(demo=True)
assert len(demo["running"]) == 16 and demo["kept"][0]["key"] == "fax"
r = services.bye(["sysmain"], True, demo=True)
assert r["freed"] == 96 * 2**20 and "sysmain" in services.DEMO["kept"] and services.let_back("sysmain", demo=True)["ok"]
services.DEMO["gone"].clear()
print("EXTRA SERVICES OK")


# --== LIVE LIST ON WINDOWS, READ ONLY ==--

if monitor.IS_WIN:
    man, kept_map, kept_scm = services.Scm(), services.MAP[0], services.SCM[0]
    known = {n: man.config(n) for e in services.EXTRA for n in e["names"]}
    print("LIVE SERVICES KNOWN HERE", sorted(n for n, c in known.items() if isinstance(c, dict)))
    print("LIVE SERVICES NOT HERE", sorted(n for n, c in known.items() if not isinstance(c, dict)))
    live = monitor.ServiceMap()
    live.by_pid = live.scan()
    services.MAP[0], services.SCM[0] = live, man
    services.SEEN.clear()
    print("LIVE EXTRA SERVICES", [(r["key"], r["what"]) for r in services.view({})["running"]])
    services.MAP[0], services.SCM[0] = kept_map, kept_scm


# --== BYE BYE BLOAT AND SERVICES TOGETHER ==--

assert not monitor.STATE.get("procs"), "no collector here, so the handlers run in demo mode"
r = monitor.bloat_post({"act": "bye", "keys": ["widgets"], "svcs": ["maps"], "keep": False})
assert r["ok"] and set(r["ended"]) == {"widgets", "maps"} and r["freed"] == (186 + 6) * 2**20, r
r = monitor.bloat_post({"act": "bye", "keys": [], "svcs": ["geo"], "keep": True})
assert r["kept"] == ["geo"] and monitor.bloat_post({"act": "back", "key": "geo", "svc": True})["ok"]
assert monitor.bloat_post({"act": "bye", "keys": [], "svcs": []})["error"] == "NOTHING PICKED"
bloat.DEMO["gone"].clear(); services.DEMO["gone"].clear()
print("BLOAT AND SERVICES OK")


# --== WHAT IS THIS ==--

assert monitor.DEFAULT_CONFIG["about_web"] is True and "about_web" in monitor.EDITABLE
page = '<html><head><meta name="description" content="Phone Link lets you see texts &amp; calls from your phone on your PC.   It needs Bluetooth."></head></html>'
assert about.page_summary(page) == "Phone Link lets you see texts & calls from your phone on your PC. It needs Bluetooth."
assert about.page_summary('<meta content="A long enough description of the thing in question here." property="og:description">').startswith("A long enough")
assert about.page_summary("<html></html>") == ""
long = "One sentence here. " * 60
assert len(about.tidy(long)) <= 520 and about.tidy(long).endswith(".")
asked = []
def get(url):
    asked.append(url)
    if "duckduckgo" in url:
        return json.dumps({"Heading": "Discord", "AbstractText": "Discord is a chat platform.", "AbstractURL": "https://en.wikipedia.org/wiki/Discord"} if "Discord" in url else {"AbstractText": ""})
    if "wikipedia" in url:
        return json.dumps({"query": {"pages": {"1": {"title": "Steam (service)", "extract": "Steam is a game store and launcher."} if "Steam" in url else {"title": "Realtek", "extract": "A chip maker."}}}})
    return page
about.CACHE.clear()
assert about.web_text("Widgets", "https://support.microsoft.com/a", get) == {"text": about.page_summary(page), "source": "support.microsoft.com"}
assert about.web_text("Widgets", "https://support.microsoft.com/a", get) and len(asked) == 1, "answers are cached"
assert about.web_text("Discord", "", get) == {"text": "Discord is a chat platform.", "source": "en.wikipedia.org"} and asked[-1].endswith("q=Discord")
assert about.web_text("Steam Client Bootstrapper", "", get) == {"text": "", "source": ""}, "a hit that does not name the program is dropped"
assert about.web_text("Steam", "", get) == {"text": "Steam is a game store and launcher.", "source": "en.wikipedia.org"} and "wikipedia" in asked[-1]
assert not about.about_it("SuperFetch", "SuperFetch", "SuperFetch is a show on Animal Planet about training dogs."), "same name, not a program"
assert about.about_it("Discord", "Discord", "Discord is an instant messaging platform.") and about.web_text("", "", get) == {"text": "", "source": ""}
assert about.what("svc", "sysmain", demo=True)["term"] == "", "no search for a name that means something else"
assert about.web_text("Totally Unknown Thing", "", get)["text"] == "" and not about.about_it("Windows Service", "Windows", "a service")
def down(url):
    raise OSError("offline")
assert about.web_text("nothing", "https://example.com/", down) == {"text": "", "source": ""} and ("nothing", "https://example.com/") not in about.CACHE
assert about.link({"url": "", "q": "what is a.exe"}) == "https://duckduckgo.com/?q=what%20is%20a.exe" and about.link({"url": "https://x/", "q": ""}) == "https://x/"
assert about.cost([]) == {"count": 0}
me = about.cost([os.getpid()], wait=0.1)
assert me["count"] == 1 and me["mem"] > 0 and me["cpu"] >= 0 and me["disk"] >= 0, me

f = monitor.what_post({"act": "facts", "kind": "svc", "key": "sysmain"})
assert f["ok"] and f["title"] == "SYSMAIN" and f["running"] and ["STARTS", "WITH WINDOWS"] in f["rows"] and all(v for _, v in f["rows"]), f
m = monitor.what_post({"act": "more", "kind": "svc", "key": "sysmain"})
assert m["cost"]["mem"] == 96 * 2**20 and m["web"] and m["text"] and m["source"], m
monitor.CFG["about_web"] = False
m = monitor.what_post({"act": "more", "kind": "svc", "key": "sysmain"})
assert m["web"] is False and "text" not in m, "the switch keeps the card off the web"
monitor.CFG["about_web"] = True
f = monitor.what_post({"act": "facts", "kind": "startup", "key": "Discord.exe"})
assert f["ok"] and f["title"] == "DISCORD" and "2.4 S CPU" in f["boot"] and "HIGH" in f["boot"], f
assert monitor.what_post({"act": "facts", "kind": "bloat", "key": "widgets"})["title"] == "WIDGETS"
assert monitor.what_post({"act": "open", "kind": "bloat", "key": "widgets"})["url"] == bloat.BY_KEY["widgets"]["url"]
assert monitor.what_post({"act": "open", "kind": "startup", "key": "Steam.exe"})["url"].startswith("https://duckduckgo.com/?q=")
assert not monitor.what_post({"act": "facts", "kind": "svc", "key": "nope"})["ok"] and not monitor.what_post({"act": "facts", "kind": "startup", "key": ""})["ok"]
print("WHAT IS THIS OK")


# --== ON WINDOWS: READ ONLY ==--

if monitor.IS_WIN:
    services.SCM[0] = None
    man = services.scm()
    got = man.config("EventLog")
    assert isinstance(got, dict) and got["start"] == 2 and "svchost" in got["path"].lower() and got["display"], got
    assert man.config("NoSuchServiceSysmon") == "NOT INSTALLED"
    assert about.service_dll("EventLog").lower().endswith("wevtsvc.dll"), about.service_dll("EventLog")
    rows = about.file_rows(os.path.join(os.environ["SystemRoot"], "explorer.exe"))
    assert rows[1][1].startswith("Microsoft") and rows[2][1].lower().endswith("explorer.exe"), rows
    print("SERVICE MANAGER READ OK", got["start"], got["display"])
    about.CACHE.clear()
    for term, url in (("Widgets", bloat.BY_KEY["widgets"]["url"]), ("Onedrive", bloat.BY_KEY["onedrive"]["url"]), ("SuperFetch", ""), ("Epic Games Launcher", ""), ("NVIDIA Broadcast", ""), ("Discord", ""), ("Print Spooler", ""), ("Xbox network", ""),
                      ("Windows telemetry", ""), ("Steam Client Bootstrapper", ""), ("Realtek HD Audio Universal Service", ""), ("Spotify", ""), ("Geolocation", "")):
        print("LIVE WEB TEXT //", term, "//", about.web_text(term, url))
