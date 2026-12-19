import json
import os
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
tmp = tempfile.TemporaryDirectory()
os.environ["SYSMON_DATA"] = tmp.name
import monitor
from parts.recorder import Recorder

h = monitor.History()
h.tiers["7d"].update(cur=1, acc={"cpu.load": [2400, 240]})
h.alerts = [{"start": 1, "seen": 20, "end": None}]
h.save()
restored = monitor.History()
assert restored.alerts[0]["end"] == 20 and restored.alerts[0]["interrupted"]
for instance in (h, restored):
    tier = instance.tiers["7d"]
    acc = tier["acc"]["cpu.load"]
    acc[0] += 90 * 60
    acc[1] += 60
    instance.roll(tier, 2, 2016)
    assert tier["series"]["cpu.load"][-1] == 26

rec = Recorder()
snap = {"fps": {"app": "game", "fps": 120}}
for t in range(60):
    rec.tick(snap, {"total": t}, 80 if t in (20, 23) else 8, t)
data = rec.view(1)
assert len(data["clips"]) == 1 and len(data["rows"]) == 31
assert data["rows"][0]["time"] == 5 and data["rows"][-1]["time"] == 35
assert data["costs"]["total"] == [29.5, 56, 59]
rec.tick({"fps": {"app": "game", "fps": 45}}, {}, now=60)
assert rec.view()["clips"][0]["reason"] == "FPS DROP"
for i in range(25):
    rec.tick(snap, {}, 90, 100+i*20)
assert len(rec.view()["clips"]) == 20 and not rec.view(1)["rows"]
trace = monitor.FrameTrace()
trace.take("game", [(1,10),(2,80)])
assert trace.peakFor("game") == 80 and trace.peakFor("game") is None
assert trace.view()["percentiles"][-1] == 80
monitor.RECORDER = rec
monitor.downloads_dir = lambda: Path(tmp.name)
monitor.publish(snap)
assert monitor.live_body(snap) is monitor.live_body(snap)
with monitor.ThreadingHTTPServer(("127.0.0.1",0), monitor.Handler) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url = "http://127.0.0.1:%s/api/" % server.server_port
    def request(path, data=None):
        body = json.dumps(data).encode() if data else None
        with urllib.request.urlopen(urllib.request.Request(url + path, body, {"X-Sysmon-Token":monitor.TOKEN}), timeout=5) as response:
            return json.load(response)
    key = request("recorder")["clips"][0]["id"]
    event = request("recorder?id=%s" % key)
    export = request("export-incident", {"id":key})
    assert json.loads(Path(export["path"]).read_text())["rows"] == event["rows"]
    layout = {"3":{"cpu":[1,8]}}
    assert request("settings", {"panel_layouts":layout})["ok"]
    assert request("config")["panel_layouts"] == layout
    server.shutdown()
print("RECORDER OK")
