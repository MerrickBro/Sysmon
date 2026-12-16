import json
import os
import random
import shutil
import threading
import time
import zlib

from parts.core import DATA_DIR, log

# --== QUICK TEST ==--
# A few seconds of real work on this PC: compression on one thread and on all, a memory copy and a file write

FILE = "bench.json"
KEEP = 30
FREE_NEEDED = 2 * 2**30
LOCK = threading.Lock()
NOW = {"running": False}
DEMO_ROWS = []
DEMO = {"cpu1": 46.2, "cpu_all": 598.4, "threads": 24, "ram": 11.3, "drive": 1840.0}


# -= One megabyte that compresses like ordinary data, the same on every PC =-
def block():
    rng = random.Random(3270)
    words = [bytes(rng.randrange(97, 123) for _ in range(rng.randrange(2, 9))) for _ in range(4000)]
    out = bytearray()
    while len(out) < 2**20:
        out += rng.choice(words) + b" "
    return bytes(out[:2**20])


# -= MB/s of compression across this many threads =-
def squeeze(threads, seconds):
    data, done, stop = block(), [0] * threads, time.perf_counter() + seconds

    def work(i):
        while time.perf_counter() < stop:
            zlib.compress(data, 6)
            done[i] += 1

    began = time.perf_counter()
    crew = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(threads)]
    for t in crew:
        t.start()
    for t in crew:
        t.join()
    return sum(done) / max(time.perf_counter() - began, 1e-6)


# -= GB/s copying memory =-
def copy(mb, rounds=6):
    src, dst = bytearray(os.urandom(2**20) * mb), bytearray(mb * 2**20)
    began = time.perf_counter()
    for _ in range(rounds):
        dst[:] = src
    return mb * rounds / 1024 / max(time.perf_counter() - began, 1e-6)


# -= MB/s writing a file to this folder and flushing it to the drive; None when the drive is short of room =-
def write(folder, mb):
    if shutil.disk_usage(folder).free < max(FREE_NEEDED, mb * 2**21):
        return None
    path, chunk = os.path.join(folder, "sysmon-quick-test.tmp"), os.urandom(4 * 2**20)
    try:
        began = time.perf_counter()
        with open(path, "wb", buffering=0) as f:
            for _ in range(max(1, mb // 4)):
                f.write(chunk)
            os.fsync(f.fileno())
        return max(1, mb // 4) * 4 / max(time.perf_counter() - began, 1e-6)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


# -= Run the whole test once and return its numbers =-
def measure(folder, mb=256, seconds=1.5):
    threads = os.cpu_count() or 1
    out = {"at": int(time.time()), "threads": threads, "cpu1": round(squeeze(1, seconds), 1), "cpu_all": round(squeeze(threads, seconds), 1), "ram": round(copy(mb), 1)}
    try:
        speed = write(folder, mb)
    except OSError as err:
        log(f"QUICK TEST DRIVE WRITE FAILED: {err!r}")
        speed = None
    out["drive"] = None if speed is None else round(speed, 1)
    return out


# -= Past results, oldest first =-
def history(demo=False):
    if demo:
        return list(DEMO_ROWS)
    try:
        rows = json.loads((DATA_DIR / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("at"), int)] if isinstance(rows, list) else []


# -= Start a test in the background; False when one is already running =-
def start(demo=False, folder=None, mb=256, seconds=1.5):
    with LOCK:
        if NOW["running"]:
            return False
        NOW["running"] = True

    def go():
        try:
            if demo:
                time.sleep(1.2)
                DEMO_ROWS.append({**DEMO, "at": int(time.time())})
                return
            result = measure(str(folder or DATA_DIR), mb, seconds)
            (DATA_DIR / FILE).write_text(json.dumps((history() + [result])[-KEEP:]), encoding="utf-8")
            log(f"QUICK TEST: {result}")
        except Exception as err:
            log(f"QUICK TEST FAILED: {err!r}")
        finally:
            NOW["running"] = False

    threading.Thread(target=go, daemon=True).start()
    return True


# -= What the screen shows: running or not, the latest result and the one before =-
def view(demo=False):
    rows = history(demo)
    return {"running": NOW["running"], "last": rows[-1] if rows else None, "before": rows[-2] if len(rows) > 1 else None}
