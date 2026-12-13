import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parts.hardware import DriveFill

GB = 1 << 30
TB = 1000 * GB


def feed(fill, start, minutes, used, rate_per_min, total=TB, key="D:"):
    out = None
    for m in range(minutes + 1):
        out = fill.eta(key, used + rate_per_min * m, total, start + m * 60)
    return out


# --== CHECKS ==--

assert feed(DriveFill(), 0, 30, 500 * GB, GB) is None, "not enough time watched"
eta = feed(DriveFill(), 0, 90, 500 * GB, GB)
left = TB - (500 * GB + 90 * GB)
assert eta is not None and abs(eta - left / GB * 60) < 120, eta

assert feed(DriveFill(), 0, 120, 500 * GB, 0) is None, "flat drive"
assert feed(DriveFill(), 0, 120, 500 * GB, -GB // 2) is None, "shrinking drive"
assert feed(DriveFill(), 0, 120, 500 * GB, 4 << 20) is None, "slow growth under 1 GB in the window"
assert feed(DriveFill(), 0, 120, 100 * GB, GB // 100) is None, "fills later than two weeks"

fill = DriveFill()
feed(fill, 0, 600, 100 * GB, GB // 8)
assert len(fill.seen["D:"]) <= 361, "keeps six hours"
d = [{"mount": "D:\\", "used": 1, "total": TB}, {"mount": "C:\\", "used": 1, "total": 0}]
assert all("full_in" in x for x in DriveFill().mark(d, now=0))

print("DRIVE FILL OK")
