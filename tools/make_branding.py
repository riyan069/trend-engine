"""Make the channel logo (profile picture) and banner for Trend Bangla.

    python tools/make_branding.py OUTPUT_DIR

Needs Pillow and ffmpeg. Shapes and English text are drawn with Pillow; Bangla text is added with ffmpeg (libass),
because it joins Bangla letters correctly. Output: logo.png (800x800) and banner.png (2560x1440).
"""
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "branding").resolve()
OUT.mkdir(parents=True, exist_ok=True)
FONTS = Path("C:/Windows/Fonts") if Path("C:/Windows/Fonts").exists() else Path("/usr/share/fonts")
BOLD = str(FONTS / "segoeuib.ttf")
HEAD = str(FONTS / "bahnschrift.ttf")
NAVY, NAVY2, YELLOW, RED, WHITE = (8, 16, 44), (30, 27, 95), (255, 212, 0), (233, 30, 75), (255, 255, 255)


def head(size):
    f = ImageFont.truetype(HEAD, size)
    try:
        f.set_variation_by_name("Bold")
    except Exception:
        pass
    return f


def gradient(w, h, a, b, angle=True):
    img = Image.new("RGB", (w, h), a)
    px = img.load()
    for y in range(h):
        for x in range(0, w, 1):
            t = ((x / w) * 0.6 + (y / h) * 0.4) if angle else y / h
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return img


def glow(img, xy_draw, radius=30):
    """Draw shapes on a separate layer, blur it, and add it under the sharp version (neon glow)."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    xy_draw(ImageDraw.Draw(layer))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius)))
    img.alpha_composite(layer)


def grid(img, step, horizontal_only=False, alpha=16):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    w, h = img.size
    for y in range(step, h, step):
        d.line([(0, y), (w, y)], fill=(255, 255, 255, alpha), width=2)
    if not horizontal_only:
        for x in range(step, w, step):
            d.line([(x, 0), (x, h)], fill=(255, 255, 255, alpha), width=2)
    img.alpha_composite(layer)


def trend_arrow(d, pts, width, color):
    d.line(pts, fill=color, width=width, joint="curve")
    for p in pts[1:-1]:
        d.ellipse([p[0] - width * .9, p[1] - width * .9, p[0] + width * .9, p[1] + width * .9], fill=color)
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    ang = math.atan2(y2 - y1, x2 - x1)
    L = width * 3.2
    tip = (x2 + math.cos(ang) * L * .55, y2 + math.sin(ang) * L * .55)
    left = (x2 + math.cos(ang + 2.4) * L, y2 + math.sin(ang + 2.4) * L)
    right = (x2 + math.cos(ang - 2.4) * L, y2 + math.sin(ang - 2.4) * L)
    d.polygon([tip, left, right], fill=color)


def logo():
    S = 800
    img = gradient(S, S, NAVY, NAVY2).convert("RGBA")
    grid(img, 100, horizontal_only=True)
    d = ImageDraw.Draw(img)
    f = head(290)
    tw = d.textlength("TB", font=f)
    d.text(((S - tw) / 2, 95), "TB", font=f, fill=WHITE)
    pts = [(140, 660), (290, 560), (410, 615), (630, 420)]
    glow(img, lambda dd: trend_arrow(dd, pts, 34, YELLOW), 22)
    d = ImageDraw.Draw(img)
    d.ellipse([(S + tw) / 2 + 5, 120, (S + tw) / 2 + 75, 190], fill=RED)   # "new" dot
    img.convert("RGB").save(OUT / "logo.png")


def banner_base():
    W, H = 2560, 1440
    img = gradient(W, H, NAVY, NAVY2).convert("RGBA")
    grid(img, 128, alpha=12)
    # rising trend line below the text, climbing on the right (full line on TVs, partly cropped on phones)
    pts = [(0, 1230), (420, 1110), (700, 1170), (1100, 1030), (1450, 1080), (2050, 1000), (2300, 760), (2560, 420)]
    glow(img, lambda dd: dd.line(pts, fill=(255, 212, 0, 150), width=10, joint="curve"), 18)
    # logo badge on the left of the safe area (safe area: x 507-2053, y 508-931)
    lg = Image.open(OUT / "logo.png").resize((360, 360))
    mask = Image.new("L", (360, 360), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, 359, 359], fill=255)
    ring = Image.new("RGBA", (384, 384), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse([0, 0, 383, 383], fill=YELLOW)
    img.alpha_composite(ring, (548, 528))
    img.paste(lg, (560, 540), mask)
    d = ImageDraw.Draw(img)
    f = head(140)
    d.text((990, 545), "TREND BANGLA", font=f, fill=WHITE)
    f2 = ImageFont.truetype(BOLD, 34)
    pw = d.textlength("NEW VIDEOS DAILY", font=f2)
    d.rounded_rectangle([994, 862, 994 + pw + 56, 918], radius=28, fill=RED)
    d.text((1022, 866), "NEW VIDEOS DAILY", font=f2, fill=WHITE)
    img.convert("RGB").save(OUT / "banner_base.png")


def ass_text(base, out, lines, w, h):
    """Add Bangla text lines with ffmpeg/libass: lines = [(text, x, y, size, '&HBBGGRR&', bold)]."""
    ev = "\n".join(f"Dialogue: 0,0:00:00.00,0:00:05.00,S,,0,0,0,,{{\\an7\\pos({x},{y})\\fs{fs}\\c{c}\\b{int(b)}}}{t}"
                   for t, x, y, fs, c, b in lines)
    sub = OUT / "text.ass"
    sub.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: S,Nirmala UI,60,&H00FFFFFF,&H00000000,&H80000000,1,0,1,0,3,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{ev}
""", encoding="utf-8")
    fontsdir = str(FONTS).replace("\\", "/").replace(":", "\\:")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(base), "-vf",
                    f"ass={sub.name}:fontsdir='{fontsdir}'", "-frames:v", "1", str(out)], check=True, cwd=OUT)
    sub.unlink()


logo()
banner_base()
ass_text(OUT / "banner_base.png", OUT / "banner.png", [
    ("প্রতিদিনের ট্রেন্ড, সহজ বাংলায়", 996, 715, 82, "&H00D4FF&", True),
    ("খেলা  •  সিনেমা  •  টেক  •  অবাক করা তথ্য", 1400, 858, 46, "&HFFFFFF&", False),
], 2560, 1440)
(OUT / "banner_base.png").unlink()
print("made", OUT / "logo.png", OUT / "banner.png")
