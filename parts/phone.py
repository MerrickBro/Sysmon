import hashlib
import json
import secrets
import threading
import time
from pathlib import Path

# --== VARIABLES ==--

TRIES = 5
LOCK_S = 300
ALL_TRIES = 30
ALL_WINDOW_S = 600
COOKIE = "sysmon_phone"
NAMES = (("iphone", "IPHONE"), ("ipad", "IPAD"), ("android", "ANDROID"), ("windows", "WINDOWS PC"), ("macintosh", "MAC"))


# -= A fresh four-digit code =-
def new_code():
    return f"{secrets.randbelow(10000):04d}"


# -= Short name for a device from its browser line =-
def device_name(agent):
    low = (agent or "").lower()
    return next((name for key, name in NAMES if key in low), "BROWSER")


# -= Stored form of a login token, so the file never holds a working one =-
def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


# -= Token from a Cookie header =-
def cookie_token(header):
    for part in (header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value:
            return value
    return None


# --== PHONES ==--

class Phones:
    def __init__(self, path, code=None):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.code = code if code and len(code) == 4 and code.isdigit() else new_code()
        self.fails = {}
        self.wrong = []
        self.known = self.load()

    # -= Phones that logged in before =-
    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {h: p for h, p in data.items() if isinstance(p, dict)}
        except (OSError, ValueError, AttributeError):
            return {}

    # -= Keep the phone list across restarts =-
    def save(self):
        try:
            self.path.write_text(json.dumps(self.known, indent=2), encoding="utf-8")
        except OSError:
            pass

    # -= Try a code; a token on success, otherwise why not =-
    def login(self, ip, code, agent, now=None):
        now = time.time() if now is None else now
        with self.lock:
            self.wrong = [t for t in self.wrong if now - t < ALL_WINDOW_S]
            if len(self.wrong) >= ALL_TRIES:
                return None, "TOO MANY WRONG CODES // TRY AGAIN IN 10 MIN"
            count, until = self.fails.get(ip, (0, 0))
            if until > now:
                return None, f"LOCKED // TRY AGAIN IN {int((until - now) // 60) + 1} MIN"
            if not secrets.compare_digest(str(code or "").strip().encode("utf-8", "replace"), self.code.encode()):
                count += 1
                self.wrong.append(now)
                self.fails[ip] = (0, now + LOCK_S) if count >= TRIES else (count, 0)
                left = TRIES - count
                return None, "WRONG CODE // LOCKED FOR 5 MIN" if left <= 0 else f"WRONG CODE // {left} TR{'Y' if left == 1 else 'IES'} LEFT"
            self.fails.pop(ip, None)
            token = secrets.token_urlsafe(32)
            self.known[token_hash(token)] = {"name": device_name(agent), "ip": ip, "seen": now}
            self.save()
            return token, None

    # -= Is this token a phone that logged in; marks it seen =-
    def check(self, token, ip=None, now=None):
        if not token:
            return False
        with self.lock:
            phone = self.known.get(token_hash(token))
            if not phone:
                return False
            phone["seen"] = time.time() if now is None else now
            if ip:
                phone["ip"] = ip
            return True

    # -= New code; phones already in stay in =-
    def renew(self):
        with self.lock:
            self.code = new_code()
            return self.code

    # -= Log one phone out by its short id =-
    def drop(self, short):
        with self.lock:
            gone = [h for h in self.known if h[:10] == short]
            for h in gone:
                del self.known[h]
            if gone:
                self.save()
            return bool(gone)

    # -= Phone list for the settings screen, newest first =-
    def view(self, now=None, live_s=30):
        now = time.time() if now is None else now
        with self.lock:
            rows = [{"id": h[:10], "name": p.get("name", "BROWSER"), "ip": p.get("ip", ""), "seen": p.get("seen", 0),
                     "live": now - p.get("seen", 0) < live_s} for h, p in self.known.items()]
        return sorted(rows, key=lambda r: -r["seen"])
