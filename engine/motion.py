"""Animated storytelling: every scene is drawn by our own small studio (engine/stage/stage.html) in a browser, frame by frame.
Maps, rolling numbers, evidence boards, acting characters and cut-out photos, instead of one stock clip after another."""
import base64
import json
import re
import subprocess
import threading
from pathlib import Path

import requests

from .util import log

HERE = Path(__file__).parent / "stage"
FPS = 30
EMOJI = "https://cdn.jsdelivr.net/gh/googlefonts/noto-emoji@v2.047/svg/emoji_u{}.svg"      # Apache 2.0


def data_uri(path, mime=None):
    path = Path(path)
    mime = mime or {"png": "image/png", "svg": "image/svg+xml", "ttf": "font/ttf"}.get(path.suffix[1:], "image/jpeg")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def emoji(char, folder):
    """An emoji as a sharp drawing of any size. -> data address, or None when it does not exist"""
    code = "_".join(f"{ord(c):04x}" for c in char if ord(c) != 0xfe0f)
    f = Path(folder) / f"e_{code}.svg"
    try:
        if not f.exists():
            r = requests.get(EMOJI.format(code), timeout=20)
            r.raise_for_status()
            f.write_bytes(r.content)
        return data_uri(f)
    except Exception:
        return None


def cutout(photo, out, model=HERE / "u2netp.onnx"):
    """Cut the main subject out of a photo. -> height / width of the cut-out, or None when no clear subject was found"""
    import cv2
    import numpy as np
    import onnxruntime as ort
    img = cv2.imdecode(np.fromfile(str(photo), np.uint8), cv2.IMREAD_COLOR)
    k = min(1, 1400 / max(img.shape[:2]))
    img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    x = cv2.cvtColor(cv2.resize(img, (320, 320)), cv2.COLOR_BGR2RGB).astype("float32")
    x = ((x / max(1, x.max()) - [.485, .456, .406]) / [.229, .224, .225]).transpose(2, 0, 1)[None].astype("float32")
    net = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    m = net.run(None, {net.get_inputs()[0].name: x})[0][0, 0]
    m = cv2.resize((m - m.min()) / max(1e-6, m.max() - m.min()), img.shape[1::-1], interpolation=cv2.INTER_CUBIC)
    solid = (m > .5).astype("uint8")
    n, lab, st, _ = cv2.connectedComponentsWithStats(solid)
    if n < 2:
        return None
    big = 1 + st[1:, cv2.CC_STAT_AREA].argmax()
    area = st[big, cv2.CC_STAT_AREA] / solid.size
    unsure = ((m > .2) & (m < .8)).mean()
    if not .05 < area < .8 or unsure > .16:
        return None                        # no clear subject: a bad cut-out looks worse than a normal photo
    keep = cv2.dilate((lab == big).astype("uint8"), np.ones((15, 15)))
    a = np.clip((m - .35) / .4, 0, 1) * keep
    x0, y0, w, h = st[big, :4]
    p = 12
    box = np.s_[max(0, y0 - p):y0 + h + p, max(0, x0 - p):x0 + w + p]
    cv2.imencode(".png", np.dstack([img, (a * 255).astype("uint8")])[box])[1].tofile(str(out))
    return h / w


def film(spec, out, font, workers=3, channel=None, only=None):
    """Draw the whole video. spec: scenes, words, total, brand, bangla. only: list of moments -> pictures instead of a film."""
    from playwright.sync_api import sync_playwright
    page_html = (HERE / "stage.html").read_text(encoding="utf-8").replace("FONT_BLACK", data_uri(font)) \
        .replace("<script>", "<script>const WORLD=" + (HERE / "world.json").read_text(encoding="utf-8") + ";", 1)
    out, errors = Path(out), []
    page_file = out.with_suffix(".html")
    page_file.write_text(page_html, encoding="utf-8")
    times = only or [i / FPS for i in range(round(spec["total"] * FPS))]
    step = -(-len(times) // workers)
    pieces = [times[i:i + step] for i in range(0, len(times), step)]

    def draw(n, part):
        try:
            with sync_playwright() as p:
                b = p.chromium.launch(channel=channel)
                page = b.new_page(viewport={"width": 1080, "height": 1920})
                page.on("pageerror", lambda e: errors.append(f"page: {e}"))
                page.goto(page_file.resolve().as_uri())
                page.evaluate("s => load(s)", spec)
                enc = None if only else subprocess.Popen(
                    ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(FPS), "-i", "-", "-c:v", "libx264",
                     "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out.with_suffix(f".{n}.mp4"))], stdin=subprocess.PIPE)
                for i, t in enumerate(part):
                    page.evaluate("t => seek(t)", t)
                    jpg = page.screenshot(type="jpeg", quality=93)
                    if enc:
                        enc.stdin.write(jpg)
                    else:
                        out.with_name(f"{out.stem}_{n}_{i:02d}.jpg").write_bytes(jpg)
                if enc:
                    enc.stdin.close()
                    if enc.wait():
                        errors.append("ffmpeg could not write the film")
                b.close()
        except Exception as e:
            errors.append(f"{type(e).__name__}: {str(e)[:400]}")
    jobs = [threading.Thread(target=draw, args=x) for x in enumerate(pieces)]
    [j.start() for j in jobs]
    [j.join() for j in jobs]
    if errors:
        raise RuntimeError("; ".join(errors[:3]))
    if not only:
        lst = out.with_suffix(".txt")
        lst.write_text("".join(f"file '{out.with_suffix(f'.{n}.mp4').name}'\n" for n in range(len(pieces))))
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)], check=True)
        log("motion", f"Drew {len(times)} frames of animation")
    return out
