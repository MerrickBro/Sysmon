import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

# --== FPS READER CHECK ==--

GAME, CHAT = 900001, 900002
WALL = 1000.0


# -= Fresh reader fed by hand =-
def reader():
    r = monitor.FpsReader("PresentMon.exe")
    r.clock_wall = WALL
    return r


# -= Rows for one app at a steady rate, timed on PresentMon's clock =-
def frames(pid, app, fps, t0, t1):
    ms, t, rows = 1000 / fps, t0, []
    while t + ms / 1000 <= t1 + 1e-9:
        t += ms / 1000
        rows.append({"application": app, "processid": str(pid), "swapchainaddress": "0x1", "timeinseconds": f"{t:.6f}", "msbetweenpresents": f"{ms:.4f}"})
    return rows


# -= Deliver rows the way ETW does: a batch arriving all at once =-
def deliver(r, rows, wall):
    for rec in rows:
        r.feed(rec, now=wall)


# -= FPS of one swapchain at a wall-clock moment =-
def reading(r, pid, wall):
    q = r.frames.get((pid, "0x1"))
    return r.rate(q, r.now_pm(wall) - r.LAG) if q else 0.0


# -= Full compute at a wall-clock moment =-
def compute(r, wall):
    real = time.time
    time.time = lambda: wall
    try:
        return r.compute()
    finally:
        time.time = real


# -= 60 FPS stays 60 between batches instead of sagging or flatlining =-
r = reader()
for sec in range(5):
    deliver(r, frames(GAME, "game.exe", 60, sec, sec + 1), WALL + sec + 1)
    for gap in (0.0, 0.3, 0.6, 0.9):
        fps = reading(r, GAME, WALL + sec + 1 + gap)
        if sec >= 1:
            assert 59 <= fps <= 61, (sec, gap, fps)
print("STEADY 60 FPS OK")

# -= 144 FPS reads as 144 =-
r = reader()
deliver(r, frames(GAME, "game.exe", 144, 0, 3), WALL + 3)
fps = reading(r, GAME, WALL + 3)
assert abs(fps - 144) < 1.5, fps
print("144 FPS OK", round(fps, 2))

# -= A stopped app falls to 0 once its frames leave the window =-
r = reader()
deliver(r, frames(GAME, "game.exe", 60, 0, 3), WALL + 3)
assert reading(r, GAME, WALL + 3.5) > 55
assert reading(r, GAME, WALL + 5.5) == 0.0, reading(r, GAME, WALL + 5.5)
print("STOPPED APP FALLS TO 0 OK")

# -= A late batch does not zero the reading =-
r = reader()
deliver(r, frames(GAME, "game.exe", 60, 0, 2), WALL + 2)
fps = reading(r, GAME, WALL + 2.9)
assert fps > 59, fps
print("LATE BATCH OK", round(fps, 2))

# -= Auto source keeps a game through a loading screen instead of jumping to another app =-
r = reader()
deliver(r, frames(GAME, "game.exe", 90, 0, 3) + frames(CHAT, "discord.exe", 30, 0, 3), WALL + 3)
fps, app = compute(r, WALL + 3)
assert app == "game.exe" and fps >= 85, (fps, app)
deliver(r, frames(CHAT, "discord.exe", 30, 3, 5), WALL + 5)
fps, app = compute(r, WALL + 5)
assert app == "game.exe", (fps, app)
print("LOADING SCREEN HOLD OK", fps, app)

# -= A new PresentMon session starts the clock over =-
r = reader()
deliver(r, frames(GAME, "game.exe", 60, 100, 103), WALL + 3)
with r.lock:
    r.frames.clear()
    r.clock, r.clock_wall = 0.0, WALL + 4
deliver(r, frames(GAME, "game.exe", 60, 0, 2), WALL + 6)
fps = reading(r, GAME, WALL + 6)
assert 59 <= fps <= 61, fps
print("RESTART OK")
