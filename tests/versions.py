import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

# --== HELPERS ==--

ZIP = "https://github.com/MerrickBro/Sysmon/releases/download/{}/Sysmon-windows.zip"


def rel(tag, body="", zip_=True, **extra):
    assets = [{"name": "Sysmon-windows.zip", "browser_download_url": ZIP.format(tag), "digest": "sha256:" + "a" * 64}] if zip_ else []
    return {"tag_name": tag, "published_at": "2026-12-13T10:00:00Z", "body": body, "assets": assets, **extra}


BODY = """## What's Changed
* Steadier FPS: time frames by when they were presented by @MerrickBro in https://github.com/MerrickBro/Sysmon/pull/116
* Split monitor.py (#117) by @MerrickBro in https://github.com/MerrickBro/Sysmon/pull/117

**Full Changelog**: https://github.com/MerrickBro/Sysmon/compare/v2.10.2...v2.10.3"""

LIST = [rel("v2.12.0"), rel("v2.11.1", zip_=False), rel("v2.11.0", BODY), rel("v2.10.4"), rel("v2.13.0", draft=True), rel("nightly")]

# --== NOTES ==--

assert monitor.Versions.notes(BODY) == ["Steadier FPS: time frames by when they were presented", "Split monitor.py"], monitor.Versions.notes(BODY)
assert monitor.Versions.notes("") == []

# --== ROWS ==--

v = monitor.Versions(version="v2.12.0 (abc1234)", exe=True)
rows = {r["tag"]: r for r in v.rows(LIST)}
assert list(rows) == ["v2.12.0", "v2.11.1", "v2.11.0", "v2.10.4"], list(rows)
assert rows["v2.12.0"]["running"] and not rows["v2.12.0"]["switch"]
assert rows["v2.11.0"]["switch"], "older build that knows how to switch back"
assert not rows["v2.11.1"]["switch"], "no zip to install"
assert not rows["v2.10.4"]["switch"], "too old to switch back"
assert rows["v2.11.0"]["notes"][0].startswith("Steadier FPS")
assert not any(r["switch"] for r in monitor.Versions(version="v2.12.0", exe=False).rows(LIST)), "source runs can't switch"

# --== SWITCH ==--

saved = {}
monitor.save_key = lambda k, val: (saved.__setitem__(k, val), monitor.CFG.__setitem__(k, val))
went = []
v.go = lambda found, before="": went.append(found["tag"])
v.view(fetch=lambda: LIST)
assert v.switch("v2.10.4")["ok"] is False and not went
r = v.switch("v2.11.0")
monitor.time.sleep(0.2)
assert r["ok"] and went == ["v2.11.0"] and saved["hold_version"] == "v2.11.0", (r, went, saved)
assert v.view(fetch=lambda: LIST)["hold"] == "v2.11.0"

back = monitor.Versions(version="v2.11.0", exe=True)
back.go = lambda found, before="": went.append(found["tag"])
back.view(fetch=lambda: LIST)
assert back.switch("v2.12.0")["ok"] and saved["hold_version"] == "", "newest clears the hold"

failed = monitor.Versions(version="v2.12.0", exe=True)
failed.view(fetch=lambda: (_ for _ in ()).throw(OSError("offline")))
assert failed.view(fetch=lambda: 1 / 0)["ok"] is False

print("VERSIONS OK")
