# --== FRESH UNZIP TEST: RUN THE PACKAGED EXE WITH NOTHING ELSE INSTALLED ==--
import json, os, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path

zip_path = Path(sys.argv[1]).resolve()
work = Path(tempfile.mkdtemp(prefix="sysmon-fresh-"))
with zipfile.ZipFile(zip_path) as z:
    z.extractall(work)
app = work / "Sysmon"
names = sorted(str(p.relative_to(app)) for p in app.rglob("*") if p.is_file())
print("FILES", len(names))
for need in ("Sysmon.exe", "tools\\PresentMon.exe", "tools\\LibreHardwareMonitor\\LibreHardwareMonitor.exe", "tools\\THIRD-PARTY.txt", "tools\\Win11Debloat\\Win11Debloat.ps1"):
    assert need in names, f"{need} missing from the zip: {names[:60]}"

env = {**os.environ, "SYSMON_DATA": str(work / "data")}
proc = subprocess.Popen([str(app / "Sysmon.exe"), "--server"], cwd=str(app), env=env)


# -= One reading from the running exe =-
def stats():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8790/api/stats", timeout=3) as res:
            return json.loads(res.read())
    except Exception:
        return {}


snap, end, asked = {}, time.time() + 240, False
while time.time() < end:
    snap = stats()
    if (snap.get("setup") or {}).get("lhm") == "pawnio" and not asked:
        asked = True
        print("SETUP", snap["setup"], "// answering INSTALL as the user would")
        with urllib.request.urlopen("http://127.0.0.1:8790/api/config", timeout=5) as res:
            token = json.loads(res.read())["token"]
        req = urllib.request.Request("http://127.0.0.1:8790/api/pawnio", data=b"{}", method="POST", headers={"Content-Type": "application/json", "X-Sysmon-Token": token})
        with urllib.request.urlopen(req, timeout=240) as res:
            print("PAWNIO ANSWER", res.read().decode())
    if snap.get("ok") and snap.get("lhm") and (snap.get("fps") or {}).get("status") not in (None, "missing", "admin"):
        break
    time.sleep(3)
log = (app / "sysmon.log").read_text(encoding="utf-8", errors="replace") if (app / "sysmon.log").exists() else "NO LOG"
print(log[-6000:])
print("OK", snap.get("ok"), "LHM", snap.get("lhm"), "FPS", (snap.get("fps") or {}).get("status"), "CPU", (snap.get("cpu") or {}).get("name"))
cfg = app / "tools" / "LibreHardwareMonitor" / "LibreHardwareMonitor.config"
print("LHM CONFIG", cfg.read_text(encoding="utf-8", errors="replace")[:1500] if cfg.exists() else "MISSING")

specs, end = {}, time.time() + 90
while snap.get("ok") and time.time() < end and not specs.get("ready"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8790/api/specs", timeout=5) as res:
            specs = json.loads(res.read())
    except Exception:
        pass
    time.sleep(2)
print("SPECS", {k: specs.get(k) for k in ("ready", "error", "cpu", "ram", "disk")})


# -= The page itself, which the exe serves from its unpacked files =-
def page():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8790/", timeout=3) as res:
            return res.status == 200 and b"SYSMON" in res.read()
    except Exception:
        return False


restarted = False
if snap.get("ok"):
    with urllib.request.urlopen("http://127.0.0.1:8790/api/config", timeout=5) as res:
        token = json.loads(res.read())["token"]
    req = urllib.request.Request("http://127.0.0.1:8790/api/restart", data=b"{}", method="POST", headers={"Content-Type": "application/json", "X-Sysmon-Token": token})
    urllib.request.urlopen(req, timeout=10).close()
    try:
        proc.wait(60)
    except subprocess.TimeoutExpired:
        print("RESTART: the first copy never left")
    time.sleep(10)
    end = time.time() + 90
    while time.time() < end and not restarted:
        restarted = bool(stats().get("ok")) and page()
        time.sleep(3)
    log = (app / "sysmon.log").read_text(encoding="utf-8", errors="replace")
    print("RESTARTED", restarted, "// FIRST COPY EXIT", proc.poll())
    print(log[-2500:])
try:
    req = urllib.request.Request("http://127.0.0.1:8790/api/quit", data=b"", method="POST", headers={"X-Sysmon-Quit": "1"})
    urllib.request.urlopen(req, timeout=3).close()
    end = time.time() + 20
    while time.time() < end and stats():
        time.sleep(1)
except Exception as err:
    print("QUIT", err)
if proc.poll() is None:
    proc.kill()
time.sleep(3)
left = subprocess.run(["tasklist"], capture_output=True, text=True).stdout
print("LHM STILL RUNNING", "LibreHardwareMonitor.exe" in left, "// PRESENTMON STILL RUNNING", "PresentMon.exe" in left)
print("VERSION", (snap.get("app") or {}).get("version"), "SETUP", snap.get("setup"))
assert snap.get("ok"), "the exe never produced a reading"
assert str((snap.get("app") or {}).get("version")).startswith("v"), f"the exe does not know its version: {snap.get('app')}"
assert snap.get("lhm"), "the bundled LibreHardwareMonitor never answered"
assert (snap.get("fps") or {}).get("status") not in (None, "missing", "admin"), snap.get("fps")
assert "LibreHardwareMonitor.exe" not in left and "PresentMon.exe" not in left, "helpers outlived Sysmon"
assert restarted, "the exe did not come back after a restart from settings"
assert specs.get("ready") and not specs.get("error") and specs.get("cpu"), f"the exe could not read part specs: {specs}"
assert "Sysmon.exe" not in left, "Sysmon outlived its quit"


# -= True when Windows lists PawnIO as installed =-
def pawnio():
    import winreg
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO", 0, winreg.KEY_READ | view) as key:
                for name in ("UninstallString", "QuietUninstallString"):
                    try:
                        print("PAWNIO", name, winreg.QueryValueEx(key, name)[0])
                    except OSError:
                        pass
            return True
        except OSError:
            pass
    return False


assert "Uninstall.bat" in names, "Uninstall.bat missing from the zip"
had = pawnio()
(app / "my-notes.txt").write_text("not ours")
for name in ("Sysmon", "MerrickBro Monitor"):
    subprocess.run(["schtasks", "/Create", "/TN", name, "/TR", str(app / "start.bat"), "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"], capture_output=True)
try:
    done = subprocess.run([str(app / "Sysmon.exe"), "--uninstall", "--yes", "--purge", "--pawnio"], cwd=str(work), env=env, timeout=200)
except subprocess.TimeoutExpired:
    print((app / "sysmon.log").read_text(encoding="utf-8", errors="replace")[-3000:])
    raise
end = time.time() + 90
while time.time() < end and (app / "Sysmon.exe").exists():
    time.sleep(2)
time.sleep(3)
rest = sorted(str(p.relative_to(app)) for p in app.rglob("*")) if app.exists() else []
task = min(subprocess.run(["schtasks", "/Query", "/TN", name], capture_output=True).returncode for name in ("Sysmon", "MerrickBro Monitor"))
print("UNINSTALL EXIT", done.returncode, "// LEFT IN FOLDER", rest, "// DATA", (work / "data").exists(), "// PAWNIO", had, "->", pawnio(), "// TASK QUERY", task)
assert rest == ["my-notes.txt"], f"the uninstaller left or took the wrong files: {rest}"
assert not (work / "data").exists(), "settings were not deleted"
assert task != 0, "the logon task is still there"
assert not pawnio(), "PawnIO is still installed"
print("FRESH UNZIP OK")
