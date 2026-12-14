import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

# --== VARIABLES ==--

BEFORE, AFTER, OUT = (Path(p) for p in sys.argv[1:4])
LABEL_B = sys.argv[4] if len(sys.argv) > 4 else "BEFORE"
LABEL_A = sys.argv[5] if len(sys.argv) > 5 else "AFTER"
BAR = 56


# -= Font that exists on the runner =-
def font(size):
    for name in ("consola.ttf", "DejaVuSansMono.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


# -= Share of pixels that changed =-
def changed(a, b):
    if a.size != b.size:
        return 1.0
    diff = ImageChops.difference(a.convert("L"), b.convert("L")).point(lambda v: 255 if v > 24 else 0)
    return sum(diff.histogram()[255:]) / (a.width * a.height)


# -= Before above after, labelled =-
def stack(a, b, name):
    w = max(a.width, b.width)
    img = Image.new("RGB", (w, a.height + b.height + BAR * 2), (8, 10, 14))
    pen = ImageDraw.Draw(img)
    f = font(32)
    pen.text((20, 10), f"{LABEL_B}  //  {name}", fill=(150, 160, 175), font=f)
    img.paste(a, (0, BAR))
    pen.text((20, BAR + a.height + 10), f"{LABEL_A}  //  {name}", fill=(90, 200, 255), font=f)
    img.paste(b, (0, BAR * 2 + a.height))
    return img


# --== COMPARE ==--

OUT.mkdir(parents=True, exist_ok=True)
rows = []
for after in sorted(AFTER.glob("*.png")):
    b = Image.open(after).convert("RGB")
    before = BEFORE / after.name
    if before.exists():
        a = Image.open(before).convert("RGB")
        share = changed(a, b)
        img = stack(a, b, after.stem)
    else:
        share = 1.0
        img = b
    img.save(OUT / f"{after.stem}.jpg", quality=85, optimize=True)
    rows.append(f"| {after.stem} | {share * 100:.1f}% | {'new' if not before.exists() else ''} |")
    print(f"> COMPARE {after.stem} {share * 100:.1f}% CHANGED")
(OUT / "README.md").write_text(f"# {LABEL_B} vs {LABEL_A}\n\n| view | pixels changed | |\n|---|---|---|\n" + "\n".join(rows) + "\n")
