"""Eye-catching thumbnails: vivid picture, dark gradient, huge two-colour headline, red badge, channel mark.

Built only with ffmpeg (libass shapes Bangla correctly). Starts from a clean scene picture (no burned-in
captions), never from a video frame with subtitles on it.
"""
import re
from pathlib import Path

from .util import log

# ASS colours are BGR: &HAABBGGRR
YELLOW, WHITE, RED, BLACK = "&H0000E6FF", "&H00FFFFFF", "&H002020E0", "&H00000000"


def _clean(t):
    return re.sub(r"\s+", " ", (t or "").replace("\\", "").replace("{", "(").replace("}", ")")).strip()


def split_headline(text):
    """Split into (line1, line2): short words on top in white, the punchy last words below in yellow."""
    words = _clean(text).split(" ")
    if len(words) <= 1:
        return words[0] if words else "", ""
    # cut where the two lines are closest in length (so a short word like "না!" is not left alone)
    cut = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
    return " ".join(words[:cut]), " ".join(words[cut:])


def _esc(p):
    return str(p).replace("\\", "/").replace(":", "\\:")


def make_thumbnail(run, d, source, text, font, w, h, badge, channel, out):
    """source: a clean image/video frame. Returns path to the finished JPG (w x h)."""
    d = Path(d)
    l1, l2 = split_headline(text)
    portrait = h > w
    big = int(w * (0.145 if portrait else 0.085))        # headline size relative to width
    longest = max(len(l1), len(l2), 1)
    big = min(big, int(w * 0.92 / max(longest * 0.62, 1)))   # shrink long words so they never run off the edge
    big = max(big, int(w * 0.06))
    mv = int(h * 0.06)
    badge_size = int(big * 0.42)
    head = (f"{l1}\\N{{\\1c{YELLOW}&\\fs{int(big * 1.12)}}}{l2}" if l2 else f"{{\\1c{YELLOW}&}}{l1}")
    ass = d / "thumb2.ass"
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Head,{font},{big},{WHITE},&H000000FF,{BLACK},&HA0000000,-1,0,0,0,100,100,0,0,1,{max(9, big // 8)},{max(4, big // 18)},2,40,40,{mv},1
Style: Badge,{font},{badge_size},{WHITE},&H000000FF,{RED},{RED},-1,0,0,0,100,100,0,0,3,{max(10, badge_size // 3)},0,7,{int(w * 0.035)},40,{int(h * 0.04)},1
Style: Chan,{font},{int(badge_size * 0.8)},{WHITE},&H000000FF,{BLACK},&H80000000,-1,0,0,0,100,100,0,0,1,4,2,9,{int(w * 0.035)},{int(w * 0.035)},{int(h * 0.03)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:10.00,Badge,,0,0,0,,{_clean(badge)}
Dialogue: 0,0:00:00.00,0:00:10.00,Chan,,0,0,0,,{_clean(channel)}
Dialogue: 0,0:00:00.00,0:00:10.00,Head,,0,0,0,,{head}
""", encoding="utf-8")

    # picture: fill the frame, punch up colour/contrast, sharpen, darken edges, dark gradient behind the headline
    fx = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
          f"eq=saturation=1.45:contrast=1.15:brightness=0.02,unsharp=5:5:0.8,vignette=PI/5")
    grad = (f"color=c=black:s={w}x{h}:r=1,format=yuva420p,"
            f"geq=lum=0:cb=128:cr=128:a='255*0.92*pow(max(0,(Y/H-0.28)/0.72),1.35)'")
    top = (f"color=c=black:s={w}x{int(h * 0.16)}:r=1,format=yuva420p,"
           f"geq=lum=0:cb=128:cr=128:a='150*(1-Y/H)'")
    fc = (f"[0:v]{fx}[bg];{grad}[g];{top}[t];[bg][g]overlay=0:0:format=auto[a];[a][t]overlay=0:0:format=auto[b];"
          f"[b]ass=filename='{_esc(ass)}'[o]")
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(source), "-filter_complex", fc,
         "-map", "[o]", "-frames:v", "1", "-q:v", "2", str(out)])
    return out
