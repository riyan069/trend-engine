"""Make the channel logo (profile picture) and banner for Trend Bangla.

    python tools/make_branding.py OUTPUT_DIR

Needs Pillow, requests and ffmpeg. Downloads the free font Hind Siliguri (SIL Open Font License) and a free-licensed
Wikimedia Commons photo into OUTPUT_DIR/src. Bangla text is drawn with ffmpeg (libass), which joins Bangla letters
correctly. Output: logo.png (800x800) and banner.png (2560x1440).
Design: a Bangla wordmark in Bangladesh green and red (like trusted local news brands), on a real photo.
"""
import subprocess
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "branding").resolve()
SRC = OUT / "src"
SRC.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "trend-engine-branding/1.0"}
GREEN, DARK, RED = (0, 106, 78), (0, 40, 30), (244, 42, 65)
PHOTO = "Sher-e-Bangla National Cricket Stadium at night.jpg"   # by Xkalponik, CC BY-SA 4.0
CREDIT = "Banner photo: Sher-e-Bangla National Cricket Stadium at night, by Xkalponik, CC BY-SA 4.0 (Wikimedia Commons)"


def fetch():
    for name in ("HindSiliguri-Bold.ttf", "HindSiliguri-SemiBold.ttf"):
        if not (SRC / name).exists():
            r = requests.get(f"https://github.com/google/fonts/raw/main/ofl/hindsiliguri/{name}", timeout=60)
            r.raise_for_status()
            (SRC / name).write_bytes(r.content)
    if not (SRC / "photo.jpg").exists():
        for _ in range(5):
            r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=60, params={
                "action": "query", "format": "json", "titles": "File:" + PHOTO, "prop": "imageinfo",
                "iiprop": "url", "iiurlwidth": 2560})
            if r.ok and r.text.startswith("{"):
                break
            time.sleep(8)
        url = list(r.json()["query"]["pages"].values())[0]["imageinfo"][0]["thumburl"]
        img = requests.get(url, headers=UA, timeout=120)
        if not img.content.startswith(b"\xff\xd8"):
            raise RuntimeError(f"Wikimedia did not send the photo (HTTP {img.status_code}); try again in a minute")
        (SRC / "photo.jpg").write_bytes(img.content)


def ass(base, out, w, h, events):
    """events: ASS dialogue lines. Styles: T (plain text) and B (text on a filled red box)."""
    sub = OUT / "text.ass"
    sub.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,Hind Siliguri,60,&H00FFFFFF,&H00000000,&H64000000,1,0,1,0,0,7,0,0,0,1
Style: B,Hind Siliguri,60,&H00FFFFFF,&H00412AF4,&H00000000,1,0,3,14,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(f"Dialogue: 0,0:00:00.00,0:00:05.00,{e}" for e in events) + "\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(base), "-vf", "ass=text.ass:fontsdir=src",
                    "-frames:v", "1", str(out)], check=True, cwd=OUT)
    sub.unlink()


def logo():
    S = 800
    img = Image.new("RGB", (S, S), GREEN)
    px = img.load()
    for y in range(S):                       # soft light from the top: looks printed, not flat
        for x in range(S):
            t = min(1, ((x - 400) ** 2 + (y - 250) ** 2) ** .5 / 650)
            px[x, y] = tuple(int(GREEN[i] + (DARK[i] - GREEN[i]) * t) for i in range(3))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([170, 480, 630, 640], radius=26, fill=RED)    # red tag for "বাংলা"
    img.save(OUT / "logo_base.png")
    ass(OUT / "logo_base.png", OUT / "logo.png", S, S, [
        r"T,,0,0,0,,{\an5\pos(400,330)\fs310\b1\c&HFFFFFF&}ট্রেন্ড",
        r"T,,0,0,0,,{\an5\pos(400,566)\fs150\b1\c&HFFFFFF&}বাংলা",
    ])
    (OUT / "logo_base.png").unlink()


def banner():
    W, H = 2560, 1440
    ph = Image.open(SRC / "photo.jpg").convert("RGB")
    scale = max(W / ph.width, H / ph.height)
    ph = ph.resize((int(ph.width * scale) + 1, int(ph.height * scale) + 1))
    top = int((ph.height - H) * 0.55)
    ph = ph.crop((ph.width - W, top, ph.width, top + H))
    ph = ImageEnhance.Color(ph).enhance(1.1).filter(ImageFilter.GaussianBlur(1.2))
    # dark green wash, strong on the left where the text is, lighter on the right so the stadium shows
    shade = Image.new("RGBA", (W, H))
    sp = shade.load()
    for x in range(W):
        a = int(205 - 150 * (x - 1300) / 1260) if x > 1300 else 205
        for y in range(H):
            sp[x, y] = (0, 30, 22, a)
    img = ph.convert("RGBA")
    img.alpha_composite(shade)
    d = ImageDraw.Draw(img)
    d.rectangle([0, H - 18, W, H], fill=RED)
    # logo badge with a white ring
    lg = Image.open(OUT / "logo.png").resize((330, 330))
    mask = Image.new("L", (330, 330), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, 329, 329], fill=255)
    d.ellipse([557, 553, 903, 899], fill=(255, 255, 255))
    img.paste(lg, (565, 561), mask)
    img.convert("RGB").save(OUT / "banner_base.png")
    ass(OUT / "banner_base.png", OUT / "banner.png", W, H, [
        r"T,,0,0,0,,{\an7\pos(965,500)\fs200\b1\shad4}ট্রেন্ড বাংলা",
        r"T,,0,0,0,,{\an7\pos(978,722)\fs62\b0\c&HE6F0EB&}বাংলাদেশে যা ট্রেন্ড করছে, তার আসল গল্প",
        r"B,,0,0,0,,{\an7\pos(992,842)\fs44\b1}প্রতিদিন নতুন ভিডিও",
        r"T,,0,0,0,,{\an7\pos(1265,838)\fs48\b0}খেলা  •  সিনেমা  •  টেক  •  অবাক করা তথ্য",
    ])
    (OUT / "banner_base.png").unlink()


fetch()
logo()
banner()
print("made", OUT / "logo.png", OUT / "banner.png")
print(CREDIT)
