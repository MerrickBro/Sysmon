import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor
from parts.fans import FanControl

# --== VARIABLES ==--

FanControl.FILE = Path(tempfile.mkdtemp()) / "fans_set.json"
A, B = "/a/control/0", "/a/control/1"
LINE = {"src": "cpu", "points": [[30, 30], [50, 40], [70, 60], [90, 100]]}


# -= A controller with a fake LHM that records every order =-
def make(answer=True):
    fc, sent = FanControl(), []
    fc.checked = True
    fc.send = lambda url, sid, value: (sent.append((sid, value)), answer)[1]
    return fc, sent


# -= One reading =-
def snap(cpu, gpu=40, fans=(A, B)):
    return {"lhm": True, "cpu": {"temp": cpu}, "gpu": {"temp": gpu}, "fans": [{"ctl": f} for f in fans]}


# -= Settings with a curve on fan A =-
def cfg(curve=LINE, open_=True):
    return {"fan_control": open_, "lhm_url": "http://127.0.0.1:1/data.json", "fan_curves": {A: curve}}


# --== WHAT COUNTS AS A CURVE ==--

clean = FanControl.clean_curve
assert clean(LINE) == LINE
assert clean({"src": "cpu", "points": [[30, 0], [60, 80], [80, 50]]})["points"] == [[30, 30], [60, 80], [80, 80]], "floor, and hotter is never slower"
for bad in (None, {}, {"src": "ram", "points": LINE["points"]}, {"src": "cpu", "points": [[30, 40]]}, {"src": "cpu", "points": [[50, 40], [40, 60]]},
            {"src": "cpu", "points": "abc"}, {"src": "cpu", "points": [[30, float("nan")], [50, 60]]}, {"src": "cpu", "points": [[i * 5 + 20, 40] for i in range(9)]}):
    assert clean(bad) is None, bad
assert [FanControl.curve_at(LINE["points"], t) for t in (10, 30, 40, 60, 80, 99)] == [30, 30, 35, 50, 80, 100]
assert FanControl.curves({"fan_curves": "x"}) == {} and FanControl.curves({"fan_curves": {A: {"src": "cpu"}}}) == {}

# --== FOLLOWING THE TEMPERATURE ==--

fc, sent = make()
fc.tick(snap(60), cfg(), now=0)
assert sent == [(A, 50)] and fc.set == {A: 50} and json.loads(FanControl.FILE.read_text()) == [A], "only the fan with a curve moves, and a crash can undo it"
fc.tick(snap(60.5), cfg(), now=10)
fc.tick(snap(59), cfg(), now=20)
assert len(sent) == 1, "small changes send nothing"
fc.tick(snap(70), cfg(), now=30)
assert sent[-1] == (A, 60), "up at once"
fc.tick(snap(60), cfg(), now=34.5)
assert sent[-1] == (A, 60), "down waits"
fc.tick(snap(60), cfg(), now=40)
assert sent[-1] == (A, 50), "down after it cooled"
fc.tick(snap(80), cfg(), now=41)
assert sent[-1] == (A, 60), "one spike counts as an average"
both, orders = make()
both.tick(snap(40, 70), cfg({**LINE, "src": "max"}), now=0)
assert orders == [(A, 60)], "the hotter of the two"
gone, orders = make()
gone.tick(snap(60, fans=(B,)), cfg(), now=0)
assert orders == [], "a fan the last reading did not list is left alone"

# --== SAFETY ==--

lock, orders = make()
lock.tick(snap(60), cfg(open_=False), now=0)
assert orders == [], "locked means nothing is sent"
lock.tick(snap(60), cfg(), now=1)
assert lock.tick(snap(60), cfg(open_=False), now=2) == "locked" and orders[-1] == (A, None) and not lock.set
hot, orders = make()
hot.tick(snap(70), cfg(), now=0)
assert hot.tick(snap(86), cfg(), now=1) == "hot" and orders[-1] == (A, None) and not hot.set
n = len(orders)
for t, c in ((2, 84), (3, 90), (4, 80), (5, 71)):
    hot.tick(snap(c), cfg(), now=t)
assert len(orders) == n, "the board keeps the fans until the PC has cooled"
hot.tick(snap(69), cfg(), now=20)
assert orders[-1][0] == A and orders[-1][1] >= 30, "then the curve takes over again"
cold, orders = make()
cold.tick(snap(88), cfg(), now=0)
assert orders == [], "a curve does not start on a hot PC"
blind, orders = make()
blind.tick(snap(60), cfg(), now=0)
blind.tick(snap(None), cfg(), now=1)
assert orders[-1] == (A, None) and not blind.set, "no temperature means the board takes over"
dead, orders = make(False)
for t in range(0, 40, 2):
    dead.tick(snap(60), cfg(), now=t)
assert len(orders) == 2, "a refused order is tried again only after 30 s"
back, orders = make()
back.tick(snap(60), cfg(), now=0)
back.tick({"lhm": False}, cfg(), now=1)
back.tick(snap(60), cfg(), now=10)
assert orders == [(A, 50), (A, 50)], "LHM came back, so the fan is set afresh"
shut, orders = make()
shut.closed = True
shut.tick(snap(60), cfg(), now=0)
assert orders == [], "a closing Sysmon starts nothing"
demo, orders = make()
demo.tick(snap(60), cfg(), now=0, demo=True)
assert orders == [] and demo.set == {A: 50}, "demo mode sends nothing"

# --== ORDERS FROM THE PAGE ==--

saved = {}
monitor.save_key = lambda k, v: (saved.__setitem__(k, v), monitor.CFG.__setitem__(k, v))
monitor.FANS.send = lambda url, sid, value: True
monitor.STATE["demo"], monitor.STATE["stats"] = False, snap(60)
order = {"act": "curve", "ids": [A, B], **LINE}
monitor.CFG["fan_control"] = False
assert monitor.fans_post(order)["ok"] is False and not saved, "locked"
monitor.CFG["fan_control"] = True
assert monitor.fans_post({**order, "ids": ["/nope"]})["ok"] is False and monitor.fans_post({**order, "ids": []})["ok"] is False and monitor.fans_post({**order, "points": [[1, 2]]})["ok"] is False and not saved
assert monitor.fans_post(order)["ok"] and saved["fan_curves"] == {A: LINE, B: LINE}
assert monitor.fans_post({"act": "set", "id": A, "pct": None})["ok"] and saved["fan_curves"] == {B: LINE}, "back to the board drops the curve"
assert monitor.fans_post({"act": "set", "id": B, "pct": 50})["ok"] and saved["fan_curves"] == {}, "a fixed speed drops it too"
assert "fan_curves" not in monitor.EDITABLE and monitor.DEFAULT_CONFIG["fan_curves"] == {}
print("FAN CURVE OK")
