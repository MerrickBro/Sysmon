import re
from pathlib import Path

# --== VARIABLES ==--

ITEMS = ("fps", "cpu", "gpu", "ram", "ping")
CORNERS = ("tl", "tr", "bl", "br")
EDGE = 16
FONT_PX = 30
FALLBACK = 0.75
FONTS = ("consolab.ttf", "consola.ttf", "DejaVuSansMono-Bold.ttf", "DejaVuSansMono.ttf")
BLUE = {"text": "#b0e0ff", "bright": "#dceeff", "muted": "#a3b8c4", "warn": "#ffe0b0", "hot": "#ffb0c0"}


# --== READINGS ==--

# -= Keep only known readouts, in their fixed order =-
def clean_items(value):
    got = value.split(",") if isinstance(value, str) else list(value or [])
    want = {str(x).strip().lower() for x in got}
    return [k for k in ITEMS if k in want]


# -= A number, or -- when there is none =-
def fix(v, d=0):
    try:
        return f"{float(v):.{d}f}"
    except (TypeError, ValueError):
        return "--"


# -= Colour name for a temperature =-
def heat(part, v, warn, hot):
    if v is None:
        return "text"
    return "hot" if v >= (hot or {}).get(part, 85) else "warn" if v >= (warn or {}).get(part, 75) else "text"


# -= Rows to draw: a label, then pieces of (text, colour name) =-
def rows(s, items, warn=None, hot=None):
    out = []
    for key in items:
        if key == "fps":
            f = s.get("fps") or {}
            out.append(("FPS", [(fix(f.get("fps")) if f.get("status") == "on" else "--", "bright")]))
        elif key in ("cpu", "gpu"):
            part = s.get(key)
            if not part:
                out.append((key.upper(), [("--", "bright")]))
                continue
            out.append((key.upper(), [(f"{fix(part.get('load'))}%", "bright"), (f"{fix(part.get('temp'))}°", heat(key, part.get("temp"), warn, hot))]))
        elif key == "ram":
            out.append(("RAM", [(f"{fix((s.get('ram') or {}).get('load'))}%", "bright")]))
        elif key == "ping":
            pings = (s.get("net") or {}).get("ping") or []
            p = next((x for x in pings if x.get("name") != "ROUTER"), pings[0] if pings else None)
            if not p:
                out.append(("PING", [("--", "bright")]))
            elif p.get("ms") is None:
                out.append(("PING", [("LOST", "hot")]))
            else:
                out.append(("PING", [(f"{fix(p['ms'], 1 if p['ms'] < 10 else 0)} ms", "bright")]))
    return out


# --== LOOK ==--

# -= Theme colours read from the app's own stylesheet =-
def palette(css, theme, main=None):
    def grab(head):
        m = re.search(head + r"\s*\{([^}]*)\}", css or "")
        return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", m.group(1))) if m else {}
    out = {**BLUE, **{k: v for k, v in grab(r":root").items() if k in BLUE}}
    out.update({k: v for k, v in grab(rf':root\[data-theme="{re.escape(theme or "blue")}"\]').items() if k in BLUE})
    if theme == "custom" and re.fullmatch(r"#[0-9a-fA-F]{6}", main or ""):
        r, g, b = (int(main[i:i + 2], 16) for i in (1, 3, 5))
        out.update(text=main, bright=main, muted="#%02x%02x%02x" % (r * 6 // 10, g * 6 // 10, b * 6 // 10))
    return {k: tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)) for k, v in out.items()}


# -= The 3270 font if Sysmon has it, else a plain monospace one =-
def font(px, path=None):
    from PIL import ImageFont
    for name in ([str(path)] if path and Path(path).exists() else []) + list(FONTS):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    try:
        return ImageFont.load_default(px)
    except TypeError:
        return ImageFont.load_default()


# -= Draw the corner text with a soft shadow on a clear picture =-
def image(lines, size=100, corner="tl", colours=None, font_path=None):
    from PIL import Image, ImageDraw, ImageFilter
    k = max(75, min(150, int(size or 100))) / 100
    col = colours or palette("", "blue")
    px = FONT_PX * k * (1 if font_path and Path(font_path).exists() else FALLBACK)
    big, small = font(round(px), font_path), font(round(px * 0.8), font_path)
    row, label, gap, pad = round(px * 1.15), round(px * 2.1), round(px * 0.4), round(px * 0.3)
    meas = ImageDraw.Draw(Image.new("L", (1, 1)))
    width = lambda t, f: meas.textlength(t, font=f)
    spans = [sum(width(t, big) for t, _ in parts) + gap * (len(parts) - 1) for _, parts in lines]
    w, h = max(1, int(pad * 2 + label + max(spans, default=0)) + 1), max(1, pad * 2 + row * len(lines))
    text = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    mask = Image.new("L", (w, h), 0)
    ink, shade = ImageDraw.Draw(text), ImageDraw.Draw(mask)
    right = corner in ("tr", "br")
    for i, ((name, parts), span) in enumerate(zip(lines, spans)):
        base = pad + row * i + round(row * 0.8)
        x = w - pad - span if right else pad + label
        for draw, fill in ((shade, 255), (ink, col["muted"] + (255,))):
            draw.text((pad, base), name, font=small, fill=fill, anchor="ls")
        for t, c in parts:
            for draw, fill in ((shade, 255), (ink, col.get(c, col["text"]) + (255,))):
                draw.text((x, base), t, font=big, fill=fill, anchor="ls")
            x += width(t, big) + gap
    mask = mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(3 * k)).point(lambda v: min(255, v * 2) * 3 // 4)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.putalpha(mask)
    return Image.alpha_composite(out, text)


# -= Premultiplied BGRA bytes for a layered window =-
def bgra(img):
    from PIL import Image, ImageChops
    r, g, b, a = img.convert("RGBA").split()
    r, g, b = (ImageChops.multiply(c, a) for c in (r, g, b))
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


# --== PLACE ==--

# -= Top-left point for a picture of w x h in a corner of a monitor =-
def spot(mon, corner, w, h, edge=EDGE):
    x = mon["x"] + edge if corner in ("tl", "bl") else mon["x"] + mon["w"] - w - edge
    y = mon["y"] + edge if corner in ("tl", "tr") else mon["y"] + mon["h"] - h - edge
    return x, y


# -= Whether the overlay shows: off, with a game in front, or toggled by the hotkey =-
def wanted(cfg, game, flip):
    if not cfg.get("overlay"):
        return False
    if cfg.get("overlay_show") == "hotkey":
        return bool(flip)
    return bool(game) and not flip


# -= True when the program in front is one Sysmon counts as a game =-
def is_game(name, kinds):
    games = {str(k).lower() for k, v in (kinds or {}).items() if v == "game"}
    return bool(name) and str(name).lower() in games
