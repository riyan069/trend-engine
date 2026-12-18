"""Click-magnet thumbnails.

Long videos: the person's FACE zoomed big on the right, a dark panel on the left with a huge 2-3 line headline
(white lines, last line yellow), a red circle around the face and a red badge. Shorts / no face found: full-bleed
zoomed picture with the headline at the bottom. Everything is built with ffmpeg (libass shapes Bangla correctly);
OpenCV only finds the face. Starts from a clean picture (never a video frame with subtitles on it).
"""
import re
from pathlib import Path

from .util import log

# ASS colours are BGR: &HAABBGGRR
YELLOW, WHITE, RED, BLACK = "&H0000E6FF", "&H00FFFFFF", "&H002020E0", "&H00000000"


def _clean(t):
    return re.sub(r"\s+", " ", (t or "").replace("\\", "").replace("{", "(").replace("}", ")")).strip()


def split_lines(text, max_lines=3):
    """Words -> up to max_lines lines of similar length (fewest lines that keep each line short)."""
    words = _clean(text).split(" ")
    words = [w for w in words if w]
    if len(words) <= 1:
        return words
    best = None
    for k in range(1, min(max_lines, len(words)) + 1):
        # greedy balanced split into k lines
        target = len(" ".join(words)) / k
        lines, cur = [], []
        for wd in words:
            if cur and len(" ".join(cur + [wd])) > target * 1.15 and len(lines) < k - 1:
                lines.append(" ".join(cur))
                cur = []
            cur.append(wd)
        lines.append(" ".join(cur))
        score = max(len(x) for x in lines) + (k - 1) * 1.5
        if best is None or score < best[0]:
            best = (score, lines)
    return best[1]


def split_headline(text):
    """Kept for tests: two-line version."""
    lines = split_lines(text, 2)
    return (lines[0] if lines else "", " ".join(lines[1:]))


def _esc(p):
    return str(p).replace("\\", "/").replace(":", "\\:")


def find_face(path):
    """Largest real face in the picture as (x, y, w, h, img_w, img_h), or None.
    Uses OpenCV's YuNet face detector (model file in engine/models); fails soft."""
    try:
        import cv2
        img = cv2.imread(str(path))
        if img is None:
            return None
        ih, iw = img.shape[:2]
        scale = 960 / max(iw, ih) if max(iw, ih) > 960 else 1.0
        small = cv2.resize(img, (int(iw * scale), int(ih * scale))) if scale != 1.0 else img
        model = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
        det = cv2.FaceDetectorYN.create(str(model), "", (small.shape[1], small.shape[0]), 0.8, 0.3, 50)
        _, faces = det.detect(small)
        if faces is None or not len(faces):
            return None
        best = None
        for f in faces:
            x, y, w, h = [float(v) for v in f[:4]]
            if w < small.shape[1] * 0.05 or y + h / 2 > small.shape[0] * 0.7:
                continue            # too small, or low in the picture (not the subject's face)
            if not best or w * h > best[2] * best[3]:
                best = (x, y, w, h)
        if not best:
            return None
        x, y, w, h = best
        return (x / scale, y / scale, w / scale, h / scale, iw, ih)
    except Exception as e:
        log("render", f"Face detection unavailable: {str(e)[:80]}", "warn")
        return None


def pick_source(candidates):
    """First candidate (lead photo first) that has a verified face; a face on the thumbnail lifts clicks.
    Falls back to the first picture with no face."""
    for c in candidates:
        f = find_face(c)
        if f:
            return c, f
    return (candidates[0] if candidates else None), None


def _circle(cx, cy, r, color, thick):
    k = 0.5523 * r
    path = (f"m {-r:.0f} 0 b {-r:.0f} {-k:.0f} {-k:.0f} {-r:.0f} 0 {-r:.0f} b {k:.0f} {-r:.0f} {r:.0f} {-k:.0f} {r:.0f} 0 "
            f"b {r:.0f} {k:.0f} {k:.0f} {r:.0f} 0 {r:.0f} b {-k:.0f} {r:.0f} {-r:.0f} {k:.0f} {-r:.0f} 0")
    return (f"{{\\an7\\pos({cx:.0f},{cy:.0f})\\p1\\1a&HFF&\\3c{color}&\\bord{thick}\\shad0}}{path}{{\\p0}}")


def make_thumbnail(run, d, source, text, font, w, h, badge, channel, out, face=None):
    """source: a clean picture. face: result of find_face(source) (looked up when omitted). Returns the JPG path."""
    d = Path(d)
    if face is None:
        face = find_face(source)
    portrait = h > w
    hero = bool(face) and not portrait
    x0 = int(w * 0.42) if hero else 0                    # where the photo panel starts (hero layout)
    text_w = (x0 + int(w * 0.10) - 60) if hero else int(w * 0.92)
    lines = split_lines(text, 3 if hero else 2) or [""]
    longest = max(len(x) for x in lines)
    if hero:
        big = min(int(h * 0.24), int(text_w / max(longest * 0.60, 1)))
        big = max(big, int(h * 0.10))
    else:
        big = int(w * (0.145 if portrait else 0.085))
        big = max(min(big, int(w * 0.92 / max(longest * 0.62, 1))), int(w * 0.06))
    badge_size = int(min(big, h * 0.14) * 0.5)

    # --- picture ---
    ov = ""
    if face:
        fx, fy, fw, fh, iw, ih = face
        rw, rh = (w - x0, h)
        ch = min(ih, fh * (2.7 if hero else 3.4))
        cw = ch * rw / rh
        if cw > iw:
            cw, ch = iw, iw * rh / rw
        cx = min(max(fx + fw / 2 - cw / 2, 0), iw - cw)
        cy = min(max(fy + fh * 0.5 - ch * 0.42, 0), ih - ch)
        crop = f"crop={cw:.0f}:{ch:.0f}:{cx:.0f}:{cy:.0f},scale={rw}:{rh}"
        fcx = (fx + fw / 2 - cx) * rw / cw + x0
        fcy = (fy + fh / 2 - cy) * rh / ch
        frad = max(fw, fh) / 2 * rw / cw * 1.45
        if hero:
            ov = _circle(fcx, fcy, frad, RED, max(10, int(h * 0.014)))
    else:
        crop = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    grade = "eq=saturation=1.5:contrast=1.2:brightness=0.03,unsharp=5:5:0.9"
    if hero:
        fc = (f"[0:v]split[a][b];"
              f"[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=30:5,eq=brightness=-0.25[bg];"
              f"[b]{crop},{grade}[fg];[bg][fg]overlay={x0}:0[p0];")
        # left panel: near-black fading to clear across the photo's left edge
        grad = (f"color=c=black:s={w}x{h}:r=1,format=yuva420p,"
                f"geq=lum=0:cb=128:cr=128:a='255*0.94*clip(({x0 + int(w * 0.10)}-X)/{int(w * 0.16)},0,1)'")
    else:
        fc = f"[0:v]{crop},setsar=1,{grade},vignette=PI/5[p0];"
        grad = (f"color=c=black:s={w}x{h}:r=1,format=yuva420p,"
                f"geq=lum=0:cb=128:cr=128:a='255*0.92*pow(max(0,(Y/H-0.28)/0.72),1.35)'")
    top = (f"color=c=black:s={w}x{int(h * 0.16)}:r=1,format=yuva420p,"
           f"geq=lum=0:cb=128:cr=128:a='150*(1-Y/H)'")
    fc += f"{grad}[g];{top}[t];[p0][g]overlay=0:0:format=auto[a1];[a1][t]overlay=0:0:format=auto[b1];"

    # --- text ---
    n = len(lines)
    last = n - 1
    if hero:
        al, mv, ml, mr = 4, 0, 60, w - text_w - 60
    else:
        al, mv, ml, mr = 2, int(h * 0.06), 40, 40
    parts = []
    for i, ln in enumerate(lines):
        if i == last and n > 1:
            parts.append(f"{{\\1c{YELLOW}&\\fs{int(big * 1.1)}}}{ln}")
        elif n == 1:
            parts.append(f"{{\\1c{YELLOW}&}}{ln}")
        else:
            parts.append(ln)
    head = "\\N".join(parts)
    ass = d / "thumb2.ass"
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Head,{font},{big},{WHITE},&H000000FF,{BLACK},&HA0000000,-1,0,0,0,100,100,0,0,1,{max(9, big // 8)},{max(4, big // 18)},{al},{ml},{mr},{mv},1
Style: Badge,{font},{badge_size},{WHITE},&H000000FF,{RED},{RED},-1,0,0,0,100,100,0,0,3,{max(10, badge_size // 3)},0,7,{int(w * 0.03)},40,{int(h * 0.04)},1
Style: Chan,{font},{int(badge_size * 0.8)},{WHITE},&H000000FF,{BLACK},&H80000000,-1,0,0,0,100,100,0,0,1,4,2,9,{int(w * 0.035)},{int(w * 0.035)},{int(h * 0.03)},1
Style: Ring,{font},20,{WHITE},&H000000FF,{RED},&H00000000,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:10.00,Ring,,0,0,0,,{ov}
Dialogue: 0,0:00:00.00,0:00:10.00,Badge,,0,0,0,,{_clean(badge)}
Dialogue: 0,0:00:00.00,0:00:10.00,Chan,,0,0,0,,{_clean(channel)}
Dialogue: 2,0:00:00.00,0:00:10.00,Head,,0,0,0,,{head}
""", encoding="utf-8")
    fc += f"[b1]ass=filename='{_esc(ass)}'[o]"
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(source), "-filter_complex", fc,
         "-map", "[o]", "-frames:v", "1", "-q:v", "2", str(out)])
    return out
