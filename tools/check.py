import subprocess
import sys
from pathlib import Path

# --== VARIABLES ==--

ROOT = Path(__file__).resolve().parent.parent
TESTS = [["python", "tests/versions.py"], ["python", "tests/drive_fill.py"], ["python", "tests/fps_reader.py"],
         ["python", "tests/lhm_watch.py"], ["python", "tests/themes.py"], ["node", "tests/stage_size.js"], ["node", "tests/peak_tick.js"], ["node", "tests/custom_theme.js"], ["node", "tests/motion.js"], ["python", "tests/specs.py"], ["node", "tests/specs.js"], ["python", "tests/qol.py"], ["node", "tests/fun.js"], ["python", "tests/v225.py"], ["node", "tests/qr.js"], ["node", "tests/only_prog.js"], ["python", "tests/v226.py"], ["python", "tests/v227.py"], ["python", "tests/v228.py"], ["python", "tests/v229.py"], ["python", "tests/v234.py"], ["python", "tests/v235.py"], ["python", "tests/v237.py"], ["python", "tests/v238.py"], ["python", "tests/v243.py"], ["python", "tests/focus.py"], ["python", "tests/drives.py"], ["python", "tests/proc_list.py"], ["node", "tests/panels.js"], ["node", "tests/sessions.js"], ["python", "tests/fan_curve.py"], ["python", "tests/http_guard.py"], ["node", "tests/escape.js"], ["python", "tests/recorder.py"]]
JS = ["ui/app.js", "ui/detail.js", "ui/fx.js", "ui/fun.js", "ui/holo.js", "ui/settings.js", "ui/qr.js", "ui/mini.js", "ui/recorder.js"]


# -= Run one command, report pass or fail =-
def run(cmd):
    exe = [sys.executable, "-I"] if cmd[0] == "python" else [cmd[0]]
    if not (ROOT / cmd[-1]).exists():
        return True
    done = subprocess.run(exe + cmd[1:], cwd=ROOT, capture_output=True, text=True)
    ok = done.returncode == 0
    print(f"{'PASS' if ok else 'FAIL'}  {' '.join(cmd)}")
    if not ok:
        print((done.stdout + done.stderr).strip()[-1500:])
    return ok


# --== RUN ==--

results = [run(["node", "--check", f]) for f in JS] + [run(t) for t in TESTS]
print(f"> {sum(results)} OF {len(results)} PASSED")
sys.exit(0 if all(results) else 1)
