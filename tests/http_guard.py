import http.client
import json
import os
import socket
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

# --== VARIABLES ==--

os.environ["SYSMON_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor
from parts.phone import Phones

KEY = {"X-Sysmon-Token": monitor.TOKEN}
monitor.STATE["stats"] = {"ok": True}
monitor.STATE["demo"] = True


# -= Run a server on a free port =-
def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.handle_error = lambda req, addr: None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# -= One request; status 0 when the server hangs up without an answer =-
def ask(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read()
    except (http.client.HTTPException, ConnectionError):
        return 0, b""
    finally:
        c.close()


srv = serve(monitor.Handler)
port = srv.server_address[1]

# --== ONLY THIS PC'S OWN ADDRESSES ==--

for host in (f"127.0.0.1:{port}", f"localhost:{port}", f"LOCALHOST:{port}", "127.0.0.1"):
    status, body = ask(port, "GET", "/api/config", headers={"Host": host})
    assert status == 200 and json.loads(body)["token"] == monitor.TOKEN, f"{host} is this PC"
for host in (f"evil.example:{port}", "evil.example", f"127.0.0.1.evil.example:{port}", f"localhost.evil.example:{port}", ""):
    for path in ("/", "/api/config", "/api/stats", "/api/settings", "/api/next-monitor"):
        status, body = ask(port, "GET", path, headers={"Host": host})
        assert status == 403 and monitor.TOKEN.encode() not in body, f"{path} as {host!r} gave {status}"
    assert ask(port, "POST", "/api/look", b"{}", {**KEY, "Host": host})[0] == 403, f"a POST as {host!r}"
    assert ask(port, "POST", "/api/quit", b"", {"X-Sysmon-Quit": "1", "Host": host})[0] == 403, f"quit as {host!r}"
s = socket.create_connection(("127.0.0.1", port), timeout=5)
s.sendall(b"GET /api/config HTTP/1.0\r\n\r\n")
assert b" 403 " in s.recv(4096).split(b"\r\n")[0], "no Host at all"
s.close()
print("HOST CHECK OK")

# --== OTHER SITES CANNOT MOVE THE WINDOW ==--

for site, want in ((None, 200), ("same-origin", 200), ("none", 200), ("cross-site", 403), ("same-site", 403)):
    assert ask(port, "GET", "/api/next-monitor", headers={"Sec-Fetch-Site": site} if site else {})[0] == want, f"next monitor from {site}"
print("NEXT MONITOR OK")

# --== A BAD BODY GETS AN ANSWER ==--

for path in ("/api/settings", "/api/look", "/api/startup", "/api/kill"):
    for body in (b"{", b"[]", b"[1]", b'"text"', b"7", b"null", b"\xff\xfe", b"[" * 100000):
        status, got = ask(port, "POST", path, body, KEY)
        assert status == 200 and json.loads(got)["ok"] is False, f"{path} with {body[:8]} gave {status}"
    status, got = ask(port, "POST", path, b"", {**KEY, "Content-Length": "-1"})
    assert status == 200 and json.loads(got)["ok"] is False, f"{path} with a negative length gave {status}"
assert json.loads(ask(port, "POST", "/api/look", b"", KEY)[1])["ok"], "an empty body is an empty object"
assert json.loads(ask(port, "POST", "/api/look", b'{"kind": "ram"}', KEY)[1])["ok"] and monitor.WATCH["look"] == "ram"
assert ask(port, "POST", "/api/look", b"{}")[0] == 403, "still needs the token"
real, monitor.what_post = monitor.what_post, lambda data: {}["missing"]
status, got = ask(port, "POST", "/api/what", b"{}", KEY)
monitor.what_post = real
assert status == 200 and json.loads(got)["ok"] is False, "a failure inside a handler is reported"
srv.shutdown()
srv.server_close()
print("BAD BODY OK")

# --== PHONES COME IN BY ANY NAME ==--

monitor.PHONE["phones"] = Phones(Path(os.environ["SYSMON_DATA"]) / "guard.json", "4321")
srv = serve(monitor.PhoneHandler)
port = srv.server_address[1]
for host in (f"192.168.1.20:{port}", f"my-pc.local:{port}"):
    status, body = ask(port, "GET", "/", headers={"Host": host})
    assert status == 200 and b"TYPE THE 4-DIGIT CODE" in body, f"phone page on {host}"
status, body = ask(port, "POST", "/api/phone-login", '{"code": "\u0661\u0662\u0663\u0664"}'.encode())
assert status == 200 and json.loads(body)["ok"] is False, "a code in other digits is just wrong"
srv.shutdown()
srv.server_close()
print("PHONE NAMES OK")
