# --== INSTALLER TEST: INSTALL, RUN AND UNINSTALL ON A CLEAN MACHINE ==--
import json, os, subprocess, sys, tempfile, time, urllib.request, winreg
from pathlib import Path

setup = Path(sys.argv[1]).resolve()
work = Path(tempfile.mkdtemp(prefix="sysmon-setup-"))
app, data = work / "Sysmon", work / "data"
KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{6B0E4C1F-5A0B-4E57-9D0E-3F6C2B1A7E90}_is1"
menu = Path(os.environ["ProgramData"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Sysmon.lnk"


# -= The Windows Apps entry, or None =-
def entry():
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY, 0, winreg.KEY_READ | view) as key:
                return {name: winreg.QueryValueEx(key, name)[0] for name in ("DisplayName", "DisplayVersion", "UninstallString", "InstallLocation")}
        except OSError:
            pass
    return None


# -= One reading from the running exe =-
def stats():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8790/api/stats", timeout=3) as res:
            return json.loads(res.read())
    except Exception:
        return {}


# -= Exit code 0 when a logon task exists =-
def query(name):
    return subprocess.run(["schtasks", "/Query", "/TN", name], capture_output=True).returncode


subprocess.run(["schtasks", "/Create", "/TN", "MerrickBro Monitor", "/TR", "old.exe", "/SC", "ONLOGON", "/F"], capture_output=True)
assert query("MerrickBro Monitor") == 0, "could not set up the old logon task"
done = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={app}", "/TASKS=desktopicon,autostart", f"/LOG={work / 'install.log'}"], timeout=300)
names = sorted(str(p.relative_to(app)) for p in app.rglob("*") if p.is_file()) if app.exists() else []
found = entry()
task, old = query("Sysmon"), query("MerrickBro Monitor")
print("INSTALL EXIT", done.returncode, "// FILES", len(names), "// ENTRY", found, "// START MENU", menu.exists(), "// TASK QUERY", task)
if done.returncode or not names:
    print((work / "install.log").read_text(encoding="utf-8", errors="replace")[-4000:])
assert done.returncode == 0, "the installer failed"
for need in ("Sysmon.exe", "unins000.exe", "tools\\PresentMon.exe", "tools\\LibreHardwareMonitor\\LibreHardwareMonitor.exe", "Uninstall.bat"):
    assert need in names, f"{need} was not installed: {names[:40]}"
assert found and found["DisplayName"] == "Sysmon" and found["DisplayVersion"][0].isdigit(), found
assert menu.exists(), "no Start menu shortcut"
assert task == 0, "the start-at-sign-in task was not created"
assert old != 0, "the old logon task is still there, so Sysmon would start twice"

env = {**os.environ, "SYSMON_DATA": str(data)}
proc = subprocess.Popen([str(app / "Sysmon.exe"), "--server"], cwd=str(app), env=env)
snap, end = {}, time.time() + 120
while time.time() < end and not snap.get("ok"):
    snap = stats()
    time.sleep(2)
print("RUNNING", snap.get("ok"), "VERSION", (snap.get("app") or {}).get("version"), "// DATA FOLDER", sorted(p.name for p in data.glob("*")) if data.exists() else None)
assert snap.get("ok"), "the installed exe never produced a reading"
(app / "my-notes.txt").write_text("not ours")

done = subprocess.run([str(app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], env=env, timeout=300)
end = time.time() + 90
while time.time() < end and ((app / "Sysmon.exe").exists() or entry()):
    time.sleep(2)
time.sleep(3)
rest = sorted(str(p.relative_to(app)) for p in app.rglob("*")) if app.exists() else []
task, old = query("Sysmon"), query("MerrickBro Monitor")
left = subprocess.run(["tasklist"], capture_output=True, text=True).stdout
print("UNINSTALL EXIT", done.returncode, "// LEFT IN FOLDER", rest, "// ENTRY", entry(), "// START MENU", menu.exists(), "// TASK QUERY", task, "// DATA KEPT", data.exists(), "// FIRST COPY", proc.poll())
assert done.returncode == 0, f"the uninstaller ended with code {done.returncode}"
assert rest == ["my-notes.txt"], f"the uninstaller left or took the wrong files: {rest}"
assert entry() is None, "the Windows Apps entry is still there"
assert not menu.exists(), "the Start menu shortcut is still there"
assert task != 0 and old != 0, "the start-at-sign-in task is still there"
assert data.exists(), "settings were deleted without asking"
assert "Sysmon.exe" not in left and "LibreHardwareMonitor.exe" not in left and "PresentMon.exe" not in left, "something of Sysmon's is still running"
print("INSTALLER OK")
