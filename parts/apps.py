import base64
import hashlib
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

from parts.core import CFG, DATA_DIR, log

# --== OBS ==--

class ObsWatch:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.data = None
        self.status = "off"
        self.sock = None
        self.buf = b""
        self.rec_hist = deque()

    # -= Start the connect loop =-
    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    # -= Latest stats, or just the status =-
    def read(self):
        with self.lock:
            return dict(self.data, status="on") if self.status == "on" and self.data else {"status": self.status}

    # -= Reconnect forever, quietly while OBS is closed =-
    def loop(self):
        while True:
            try:
                self.session()
            except PermissionError:
                self.set_status("auth", "OBS PASSWORD REJECTED // SET IT IN SETTINGS > SOURCES")
            except (OSError, ValueError, KeyError) as err:
                was = self.status
                self.set_status("off", f"OBS DISCONNECTED ({err})" if was == "on" else None)
            finally:
                try:
                    self.sock and self.sock.close()
                except OSError:
                    pass
                self.sock = None
            time.sleep(30 if self.status == "auth" else 5)

    # -= Change status and log it once =-
    def set_status(self, status, msg=None):
        with self.lock:
            changed = status != self.status
            self.status = status
            if status != "on":
                self.data = None
        if changed and msg:
            log(msg)

    # -= Raw bytes from the socket =-
    def take(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    # -= Send one masked text or control frame =-
    def send_frame(self, payload, op=1):
        head = bytes([0x80 | op])
        n = len(payload)
        head += bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + n.to_bytes(2, "big") if n < 65536 else bytes([0xFF]) + n.to_bytes(8, "big")
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    # -= One JSON message =-
    def send(self, op, d):
        self.send_frame(json.dumps({"op": op, "d": d}).encode())

    # -= Next JSON message, answering pings =-
    def recv(self):
        parts = []
        while True:
            b0, b1 = self.take(2)
            n = b1 & 0x7F
            n = int.from_bytes(self.take(2 if n == 126 else 8), "big") if n >= 126 else n
            mask = self.take(4) if b1 & 0x80 else None
            data = self.take(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            op = b0 & 0x0F
            if op == 8:
                code = int.from_bytes(data[:2], "big") if len(data) >= 2 else 0
                if code in (4008, 4009):
                    raise PermissionError(code)
                raise ConnectionError(f"closed {code}")
            if op == 9:
                self.send_frame(data, 0xA)
                continue
            if op in (0, 1):
                parts.append(data)
                if b0 & 0x80:
                    return json.loads(b"".join(parts))

    # -= Connect, log in, then poll once a second =-
    def session(self):
        url = (self.cfg.get("obs_url") or "ws://127.0.0.1:4455").split("://", 1)[-1].strip("/")
        host, _, port = url.partition(":")
        self.buf = b""
        self.sock = socket.create_connection((host or "127.0.0.1", int(port or 4455)), timeout=3)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET / HTTP/1.1\r\nHost: {host}:{port or 4455}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: obswebsocket.json\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("no websocket")
        hello = self.recv()["d"]
        ident = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = hello.get("authentication")
        if auth:
            pw = self.cfg.get("obs_password") or ""
            if not pw:
                raise PermissionError("no password")
            secret = base64.b64encode(hashlib.sha256((pw + auth["salt"]).encode()).digest())
            ident["authentication"] = base64.b64encode(hashlib.sha256(secret + auth["challenge"].encode()).digest()).decode()
        self.send(1, ident)
        if self.recv().get("op") != 2:
            raise ConnectionError("not identified")
        self.set_status("on", f"OBS CONNECTED {host}:{port or 4455} (OBS {hello.get('obsWebSocketVersion', '?')})")
        prev, base, n = None, {}, 0
        while True:
            t0 = time.time()
            n += 1
            for kind in ("GetStats", "GetStreamStatus", "GetRecordStatus"):
                self.send(6, {"requestType": kind, "requestId": f"{kind}{n}"})
            got = {}
            while len(got) < 3:
                msg = self.recv()
                if msg.get("op") == 7 and msg["d"].get("requestId", "").endswith(str(n)):
                    got[msg["d"]["requestType"]] = msg["d"].get("responseData") or {}
            data, prev, base = self.shape(got, prev, base, t0)
            with self.lock:
                self.data = data
            time.sleep(max(0.1, 1 - (time.time() - t0)))

    # -= Bytes a second the recording grows by, averaged over the last minute =-
    def rec_rate(self, rc, rec, now):
        hist = self.rec_hist
        if not rec or rc.get("outputPaused"):
            hist.clear()
            return 0.0
        size = rc.get("outputBytes", 0)
        if hist and size < hist[-1][1]:
            hist.clear()
        hist.append((now, size))
        while now - hist[0][0] > 60:
            hist.popleft()
        span = now - hist[0][0]
        if span >= 5:
            return max(0.0, (size - hist[0][1]) / span)
        secs = (rc.get("outputDuration") or 0) / 1000
        return size / secs if secs >= 5 else 0.0

    # -= Turn the three replies into one snapshot with per second rates =-
    def shape(self, got, prev, base, now):
        st, sm, rc = got.get("GetStats", {}), got.get("GetStreamStatus", {}), got.get("GetRecordStatus", {})
        live, rec = bool(sm.get("outputActive")), bool(rc.get("outputActive"))
        cur = {"render": st.get("renderSkippedFrames", 0), "render_total": st.get("renderTotalFrames", 0),
               "encode": st.get("outputSkippedFrames", 0), "encode_total": st.get("outputTotalFrames", 0),
               "drop": sm.get("outputSkippedFrames", 0) if live else 0, "drop_total": sm.get("outputTotalFrames", 0) if live else 0,
               "bytes": sm.get("outputBytes", 0) if live else 0, "t": now}
        rec_bps, free = self.rec_rate(rc, rec, now), (st.get("availableDiskSpace") or 0) * 1048576
        on = live or rec
        if on and not base.get("on"):
            base = {"on": True, **{k: cur[k] for k in ("render", "render_total", "encode", "encode_total")}}
        elif not on:
            base = {}
        dt = max(0.2, now - prev["t"]) if prev else 1
        per = lambda k: max(0, cur[k] - prev[k]) / dt if prev else 0
        since = lambda k: cur[k] - base.get(k, 0)
        pct = lambda a, b: round(100 * a / b, 2) if b else 0.0
        out = {"live": live, "rec": rec, "paused": bool(rc.get("outputPaused")), "reconnecting": bool(sm.get("outputReconnecting")),
               "live_ms": sm.get("outputDuration", 0) if live else 0, "rec_ms": rc.get("outputDuration", 0) if rec else 0,
               "render": since("render"), "render_pct": pct(since("render"), since("render_total")),
               "encode": since("encode"), "encode_pct": pct(since("encode"), since("encode_total")),
               "drop": cur["drop"], "drop_pct": pct(cur["drop"], cur["drop_total"]),
               "render_ps": round(per("render"), 2), "encode_ps": round(per("encode"), 2), "drop_ps": round(per("drop"), 2),
               "kbps": round(per("bytes") * 8 / 1000, 1) if live else round(rec_bps * 8 / 1000, 1),
               "rec_bps": round(rec_bps), "rec_left_s": round(free / rec_bps) if rec_bps > 0 and free else None,
               "congestion": round(100 * (sm.get("outputCongestion") or 0), 1) if live else 0,
               "cpu": st.get("cpuUsage"), "fps": st.get("activeFps"), "frame_ms": st.get("averageFrameRenderTime"),
               "mem": (st.get("memoryUsage") or 0) * 1048576, "disk_free": (st.get("availableDiskSpace") or 0) * 1048576}
        return out, cur, base


# --== PARSEC ==--

class ParsecWatch:
    API = "https://kessel-api.parsec.app"
    UA = "parsec/150-93b Windows/11 libmatoya/4.0"
    FILE = DATA_DIR / "parsec_session.json"

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.hosts = []
        self.status = "login"
        self.checked = 0
        self.up = {}
        self.events = deque(maxlen=20)
        self.wake = threading.Event()
        try:
            self.session = json.loads(self.FILE.read_text()).get("session_id")
        except (OSError, ValueError):
            self.session = None
        if self.session:
            self.status = "on"

    # -= One HTTPS call to Parsec =-
    def call(self, path, body=None, auth=True):
        req = urllib.request.Request(self.API + path, data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET")
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", self.UA)
        if auth:
            req.add_header("Authorization", f"Bearer {self.session}")
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read() or b"{}")
            except ValueError:
                return err.code, {}

    # -= Log in once; only the session id is kept =-
    def login(self, email, password, tfa=""):
        code, data = self.call("/v1/auth", {"email": email, "password": password, "tfa": tfa or ""}, auth=False)
        if code == 201 and data.get("session_id"):
            self.session = data["session_id"]
            try:
                self.FILE.write_text(json.dumps({"session_id": self.session}))
            except OSError as err:
                log(f"PARSEC SESSION SAVE FAILED: {err}")
            self.status = "on"
            log("PARSEC LOGGED IN")
            self.wake.set()
            return {"ok": True}
        if data.get("tfa_required"):
            return {"ok": False, "tfa": True, "error": "ENTER YOUR 2FA CODE"}
        return {"ok": False, "error": str(data.get("error") or f"LOGIN FAILED (HTTP {code})").upper()}

    # -= Forget the session =-
    def logout(self):
        self.session = None
        with self.lock:
            self.hosts, self.up = [], {}
        self.status = "login"
        try:
            self.FILE.unlink()
        except OSError:
            pass
        log("PARSEC LOGGED OUT")
        return {"ok": True}

    # -= Watched names, lower case, with or without #id =-
    def watched(self):
        return [w.strip().lower() for w in self.cfg.get("parsec_watch") or [] if w.strip()]

    # -= Does a host belong to a watched name =-
    @staticmethod
    def match(host, names):
        u = host.get("user") or {}
        full = f"{u.get('name', '')}#{u.get('id', '')}".lower()
        return next((n for n in names if n == full or n == str(u.get("name", "")).lower()), None)

    # -= Poll the host list on the set interval =-
    def loop(self):
        while True:
            if self.session:
                try:
                    self.poll()
                except (OSError, ValueError) as err:
                    if self.status != "error":
                        log(f"PARSEC POLL FAILED: {err}")
                    self.status = "error"
            self.wake.wait(max(10, CFG.get("parsec_s", 30)))
            self.wake.clear()

    # -= Read hosts and note who came and went =-
    def poll(self):
        code, data = self.call("/v2/hosts?mode=desktop&public=false")
        if code == 401:
            log("PARSEC SESSION EXPIRED // LOG IN AGAIN")
            self.logout()
            self.status = "expired"
            return
        if code != 200:
            raise ValueError(f"HTTP {code} {data.get('error', '')}")
        names = self.watched()
        hosts = []
        for h in data.get("data") or []:
            u = h.get("user") or {}
            hosts.append({"user": u.get("name", "?"), "id": u.get("id"), "host": h.get("name", "?"), "players": h.get("players", 0),
                          "max": h.get("max_players", 0), "online": h.get("online", True), "watch": bool(self.match(h, names))})
        up = {}
        for h in hosts:
            if h["watch"] and h["online"]:
                up.setdefault(h["user"], h["host"])
        now = time.time()
        with self.lock:
            for u, host in up.items():
                if u not in self.up:
                    self.events.append({"t": now, "user": u, "host": host, "up": True})
                    log(f"PARSEC {u} AVAILABLE ON {host}")
            for u in self.up:
                if u not in up:
                    self.events.append({"t": now, "user": u, "host": self.up[u], "up": False})
                    log(f"PARSEC {u} GONE")
            self.hosts, self.up = sorted(hosts, key=lambda h: (not h["watch"], h["user"].lower())), up
            self.checked = now
        self.status = "on"

    # -= Snapshot for the UI =-
    def read(self):
        with self.lock:
            return {"status": self.status, "watch": self.cfg.get("parsec_watch") or [], "up": [{"user": u, "host": h} for u, h in self.up.items()],
                    "hosts": list(self.hosts), "events": list(self.events), "checked": self.checked}
