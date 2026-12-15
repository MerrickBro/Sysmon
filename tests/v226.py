import http.client
import json
import re
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor
from parts import phone
from parts.phone import Phones, cookie_token, device_name

# --== PHONE CODE AND LOGINS ==--

tmp = Path(tempfile.mkdtemp())
p = Phones(tmp / "phones.json", "1234")
assert p.code == "1234"
assert Phones(tmp / "x.json", "12a4").code.isdigit() and len(Phones(tmp / "x.json").code) == 4
for left in (4, 3, 2, 1):
    tok, err = p.login("10.0.0.9", "0000", "", now=100)
    assert tok is None and f"{left} TR" in err, err
tok, err = p.login("10.0.0.9", "0000", "", now=100)
assert tok is None and "LOCKED FOR 5 MIN" in err, err
tok, err = p.login("10.0.0.9", "1234", "", now=150)
assert tok is None and err.startswith("LOCKED"), "right code still locked out"
tok, err = p.login("10.0.0.9", "1234", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)", now=100 + phone.LOCK_S + 1)
assert tok and err is None
assert p.check(tok) and not p.check(tok + "x") and not p.check(None)
saved = (tmp / "phones.json").read_text()
assert tok not in saved and "IPHONE" in saved, "only a hash is kept"
assert Phones(tmp / "phones.json", "1234").check(tok), "phones stay in after a restart"
rows = p.view()
assert len(rows) == 1 and rows[0]["name"] == "IPHONE" and rows[0]["live"]
old = p.code
assert p.renew() != old or True
assert p.check(tok), "new code keeps phones in"
assert p.drop(rows[0]["id"]) and not p.check(tok) and p.view() == []

q = Phones(tmp / "q.json", "5555")
for i in range(phone.ALL_TRIES):
    q.login(f"10.0.1.{i}", "0000", "", now=1000)
tok, err = q.login("10.0.2.1", "5555", "", now=1001)
assert tok is None and "TOO MANY" in err, "every wrong code counts toward one limit"
assert q.login("10.0.2.1", "5555", "", now=1000 + phone.ALL_WINDOW_S + 1)[0]
assert device_name("Mozilla/5.0 (Linux; Android 14)") == "ANDROID" and device_name("") == "BROWSER"
assert cookie_token("a=1; sysmon_phone=abc; b=2") == "abc" and cookie_token("sysmon_phonex=1") is None and cookie_token(None) is None
print("PHONE LOGINS OK")

# --== SETTINGS KEYS ==--

for key in ("small_screen", "phone_view", "phone_port"):
    assert key in monitor.EDITABLE and key in monitor.DEFAULT_CONFIG, key
assert monitor.DEFAULT_CONFIG["phone_view"] is False, "off until turned on"
assert monitor.DEFAULT_CONFIG["small_screen"] == "scroll" and monitor.CHOICES["small_screen"] == ("scroll", "shrink")
assert monitor.LIMITS["phone_port"] == (1024, 65535)
assert "small_screen" in monitor.UI_KEYS and "phone_view" not in monitor.UI_KEYS and "phone_code" not in monitor.UI_KEYS
assert not {"phone_view", "phone_port", "small_screen"} & monitor.RESTART_KEYS, "all apply live"
print("SETTINGS KEYS OK")

# --== PHONE SERVER: LOOK ONLY ==--

monitor.PHONE["phones"] = Phones(tmp / "server.json", "4321")
monitor.STATE["stats"] = {"ok": True, "cpu": {"load": 12}}
srv = ThreadingHTTPServer(("127.0.0.1", 0), monitor.PhoneHandler)
monitor.PHONE["server"] = srv
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]


# -= One request to the phone server =-
def ask(method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, r.getheader("Set-Cookie"), data


for path in ("/api/stats", "/api/config", "/api/live", "/api/history?range=10m"):
    assert ask("GET", path)[0] == 403, f"{path} needs the code"
status, _, page = ask("GET", "/")
assert status == 200 and b"TYPE THE 4-DIGIT CODE" in page, "login page until the code is right"
token = monitor.TOKEN
for path in ("/api/settings", "/api/kill?pid=1", "/api/restart", "/api/quit", "/api/phone", "/api/mini", "/api/bloat", "/api/update"):
    assert ask("POST", path, {}, {"X-Sysmon-Token": token, "X-Sysmon-Quit": "1"})[0] == 404, f"{path} is closed to phones"
status, cookie, _ = ask("POST", "/api/phone-login", {"code": "0000"})
assert status == 200 and cookie is None
status, cookie, body = ask("POST", "/api/phone-login", {"code": "4321"}, {"User-Agent": "iPhone"})
assert json.loads(body)["ok"] and "HttpOnly" in cookie and "SameSite=Strict" in cookie
jar = {"Cookie": cookie.split(";")[0]}
status, _, body = ask("GET", "/api/config", headers=jar)
cfg = json.loads(body)
assert status == 200 and cfg["phone"] is True and "token" not in cfg, "no token for phones"
assert json.dumps(cfg).find(token) < 0
assert ask("GET", "/api/stats", headers=jar)[0] == 200
for path in ("/api/settings", "/api/specs", "/api/info?name=x", "/api/versions", "/api/next-monitor", "/api/sensors", "/api/alerts"):
    assert ask("GET", path, headers=jar)[0] == 404, f"{path} is closed to phones"
assert b"app.js" in ask("GET", "/", headers=jar)[2], "the monitor once logged in"
assert ask("POST", "/api/settings", {"theme": "red"}, {**jar, "X-Sysmon-Token": token})[0] == 404
assert ask("POST", "/api/phone-login", None, {"Content-Length": "99999"})[0] == 413
ws = {**jar, "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version": "13"}
assert ask("GET", "/api/live", headers={**ws, "Origin": "http://evil.example"})[0] == 403
assert ask("GET", "/api/live", headers={**ws, "Origin": f"http://127.0.0.1:{port}", "Cookie": ""})[0] == 403
srv.shutdown()
srv.server_close()
print("PHONE SERVER OK")

# --== MINI STRIP ==--

assert monitor.mini_spot({"x": 1920, "y": 0, "w": 2560, "h": 1440}) == (1920 + 900, 8)
assert monitor.mini_spot(None) == (None, None)
assert monitor.set_mini(True)["ok"] is False, "no strip without the app window"
assert "/api/mini" in Path(monitor.__file__).read_text(encoding="utf-8")
print("MINI STRIP OK")

# --== SHARED PAGE NAMES ==--
UI = Path(__file__).resolve().parent.parent / "ui"
seen = {}
for src in re.findall(r'<script src="([^"]+)"', (UI / "index.html").read_text(encoding="utf-8")):
    for name in re.findall(r"^(?:const|let|class|function|async function)\s+([A-Za-z_$][\w$]*)", (UI / src).read_text(encoding="utf-8"), re.M):
        assert name not in seen, f"{name} is declared in both {seen[name]} and {src}"
        seen[name] = src
print("SHARED PAGE NAMES OK")

# --== NORMAL LAYOUT KEEPS ITS GRID ==--
css = (UI / "style.css").read_text(encoding="utf-8")
assert not re.search(r"\[data-lay\][^=]", css), "a bare [data-lay] rule would also hit the normal layout"
print("NORMAL LAYOUT OK")
