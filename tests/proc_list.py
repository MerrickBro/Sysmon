import sys
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parts import programs

# --== EVERY PROGRAM REACHES THE PAGE ==--

rows = {pid: (f"app{pid}.exe", (300 - pid) * 1_000_000, 0.0, False, 0, 0) for pid in range(1, 201)}
rows[500] = ("ChatGPT.exe", 2_000_000 // 4, 0.0, True, 0, 0)
rows.update({1000 + i: (f"svc:s{i}", 1_000_000, 0.0, False, 0, 0) for i in range(70)})
table = SimpleNamespace(rows=rows, mode="nt", time=1.0)
out = programs.ProcWatch().read(table)
names = [x["name"] for x in out["all"]]
assert "ChatGPT.exe" in names, "small program cut from the list"
assert len([n for n in names if not n.startswith("svc:")]) == 201, len(names)
assert len([n for n in names if n.startswith("svc:")]) == 60
assert len(out["list"]) == 6
assert programs.top_rows([("a", 2), ("b", 1)], 1) == [("a", 2)]
print("PASS every program listed", len(names))
