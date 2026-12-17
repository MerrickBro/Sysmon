# --== WINDOWS 11 SWITCHES AND APPS ==--
import os
import sys
import tempfile

os.environ.setdefault("SYSMON_DATA", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import monitor
from parts import bloat, win11

assert monitor.DEFAULT_CONFIG["win11_kept"] == {} and "win11_kept" not in monitor.EDITABLE, "undo records are never a setting"
assert len(win11.SWITCH_BY) == len(win11.SWITCHES) and len(win11.APP_BY) == len(win11.APPS)
assert all(s["label"] == s["label"].upper() and s["what"] == s["what"].upper() and s["regs"] for s in win11.SWITCHES)
assert all(a["pkgs"] and not any(c in p for p in a["pkgs"] for c in "'\"; |*") for a in win11.APPS), "package names go into a command line as they are"
keep = ("edge", "webview", "store", "vclibs", "framework", "shell", "security", "defender", "photos", "terminal", "notepad", "calculator")
assert not any(k in p.lower() for a in win11.APPS for p in a["pkgs"] for k in keep), "nothing Windows or Sysmon needs is on the uninstall list"

# -= Demo: switches and apps change in memory only =-
seen = win11.view(demo=True)
assert [s["key"] for s in seen["switches"] if s["off"]] == ["copilot", "startrecs"] and len(seen["apps"]) == 12
assert not win11.start([], [], demo=True)["ok"] and not win11.start(["nope"], ["nope"], demo=True)["ok"]
assert "2 SWITCHED OFF // 1 UNINSTALLED" in win11.apply(["recall", "bing"], ["news"], demo=True)
after = win11.view(demo=True)
assert {s["key"] for s in after["switches"] if s["off"]} == {"copilot", "startrecs", "recall", "bing"} and "news" not in [a["key"] for a in after["apps"]]
assert win11.undo(demo=True)["ok"] and not [s for s in win11.view(demo=True)["switches"] if s["off"]]

# -= Real path with a fake registry and a fake shell: values are written with undo records, apps are removed by name =-
store, lines, saved = {}, [], {}


def fake_put(path, name, kind, value):
    old = store.get((path, name))
    if old == value:
        return []
    store[(path, name)] = value
    return [[path, name, kind, old]]


bloat.put, bloat.read = fake_put, lambda path, name: (4, store[(path, name)]) if (path, name) in store else None
win11.RUN[0] = lambda line: (lines.append(line) or ("BingNews" not in line), "nope")
win11.SAVE[0] = lambda key, value: (saved.__setitem__(key, value), win11.CFG.__setitem__(key, value))
win11.CFG["win11_kept"] = {}
assert not win11.is_off(win11.SWITCH_BY["recall"])
line = win11.apply(["recall", "adid"], ["clipchamp", "news"])
assert line == "2 SWITCHED OFF // 1 UNINSTALLED // COULD NOT REMOVE NEWS", line
assert lines[0].startswith("Checkpoint-Computer") and "Get-AppxPackage -Name 'Clipchamp.Clipchamp' | Remove-AppxPackage" in lines[1]
assert win11.is_off(win11.SWITCH_BY["recall"]) and win11.is_off(win11.SWITCH_BY["adid"]) and not win11.is_off(win11.SWITCH_BY["bing"])
assert set(saved["win11_kept"]) == {"recall", "adid"} and len(saved["win11_kept"]["recall"]) == 2 and saved["win11_kept"]["recall"][0][3] is None
win11.apply(["recall"], [])
assert len(saved["win11_kept"]["recall"]) == 2, "switching off twice keeps the first old values"
assert not win11.BUSY["on"]
win11.RUN[0] = lambda line: (False, "off")
assert "NO RESTORE POINT" in win11.apply(["bing"], [])

# -= The server refuses an empty order and one without the token header is never reached in demo =-
monitor.STATE["demo"] = True
assert monitor.win11_post({"act": "apply", "switches": [], "apps": []})["ok"] is False and monitor.win11_post({"act": "x"})["ok"] is False

# -= The bundled script: missing in a source copy, started in its own window when present =-
started = []
assert win11.open_script(demo=True)["ok"] and win11.view(demo=True)["script"]
win11.SCRIPT = monitor.Path(os.environ["SYSMON_DATA"]) / "Win11Debloat.ps1"
assert not win11.open_script()["ok"]
win11.SCRIPT.write_text("exit", encoding="utf-8")
assert win11.open_script(launch=lambda cmd, **kw: started.append((cmd, kw)))["ok"] and started[0][0][-2:] == ["-File", str(win11.SCRIPT)] and started[0][1]["creationflags"] == 0x10
print("WINDOWS 11 OK")
