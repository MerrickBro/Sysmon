import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parts import hardware

# --== HELPERS ==--

class Proc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def host(status="started", proc=None, since=1000.0, seen=0.0):
    h = hardware.LhmHost("http://localhost:8085/data.json")
    h.status, h.proc, h.since = status, proc, since
    hardware.LHM_SEEN[0] = seen
    return h

# --== CHECKS ==--

h = host(proc=Proc(), seen=1100)
assert h.check(1110) is None, "answering"

h = host(proc=Proc(3), seen=1100)
assert h.check(1101) == "exited with code 3", "crash restarts at once"

h = host(proc=Proc(), seen=1000)
assert h.check(1040) is None, "inside the start grace"
assert h.check(1061).startswith("no answer"), "hung after grace"

h = host(status="not needed", seen=1000)
assert h.check(1070).startswith("no answer"), "someone else's LHM went away"

h = host(proc=Proc(1))
assert [bool(h.check(t)) for t in (1001, 1002, 1003, 1004)] == [True, True, True, False]
assert h.status == "gave up"
hardware.LHM_SEEN[0] = 1500
assert h.check(1501) is None and h.status == "not needed" and h.tries == [], "back on its own"

h = host(proc=Proc(1))
h.tries = [100, 200, 300]
assert h.check(1001) and len(h.tries) == 1, "old restarts age out"

for status in ("missing", "admin", "pawnio", "server off", "error"):
    assert host(status=status, proc=Proc(1)).check(5000) is None, status

h = host(proc=Proc(1))
h.busy = True
assert h.check(1001) is None, "not during the PawnIO install"

print("LHM WATCH OK")
