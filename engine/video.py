"""Make a video: Edge TTS voice-over + Pixabay/Pexels stock footage + burned-in captions, rendered with ffmpeg."""
import asyncio
import json
import os
import random
import re
import subprocess
import time
from pathlib import Path

import requests
import edge_tts

from .util import log, use, WORK

SIZES = {"short": (1080, 1920), "long": (1920, 1080)}
BENGALI = re.compile(r"[ঀ-৿]")


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {p.stderr[-600:]}")
    return p.stdout


def duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)])
    return float(json.loads(out)["format"]["duration"])


# ---------- voice ----------
async def _tts(text, voice, mp3):
    try:
        com = edge_tts.Communicate(text, voice, boundary="WordBoundary")
    except TypeError:
        com = edge_tts.Communicate(text, voice)
    words = []
    with open(mp3, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] in ("WordBoundary", "SentenceBoundary"):
                words.append({"start": ch["offset"] / 1e7, "end": (ch["offset"] + ch["duration"]) / 1e7,
                              "text": ch["text"], "kind": ch["type"]})
    return words


def tts(text, voice, mp3):
    use("tts_chars", len(text))
    for attempt in range(3):
        try:
            return asyncio.run(_tts(text, voice, mp3))
        except Exception as e:
            log("voice", f"Voice attempt {attempt + 1} failed: {e}", "warn")
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("Voice generation failed 3 times")


# ---------- stock footage ----------
def _download(url, dest):
    with requests.get(url, stream=True, timeout=120) as s:
        s.raise_for_status()
        with open(dest, "wb") as out:
            for chunk in s.iter_content(1 << 20):
                out.write(chunk)


def _queries(query):
    qs = query if isinstance(query, list) else [query]
    out = []
    for q in qs:
        if not q:
            continue
        words = q.split()
        out += [q, " ".join(words[:2])]
    return list(dict.fromkeys(out or ["city"]))


def _relevant(tags, query):
    """True when at least one meaningful query word appears in the clip's tags."""
    t = (tags or "").lower()
    words = [w for w in query.lower().split() if len(w) > 2]
    return not words or any(w.rstrip("s") in t for w in words)


def pixabay_clip(query, kind, dest, used):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return None
    for q in _queries(query):
        try:
            r = requests.get("https://pixabay.com/api/videos/",
                             params={"key": key, "q": q[:100], "per_page": 20, "safesearch": "true"}, timeout=30)
            use("pixabay_calls")
            hits = [h for h in r.json().get("hits", []) if ("pb", h["id"]) not in used and _relevant(h.get("tags"), q)]
        except Exception as e:
            log("footage", f"Pixabay search failed for '{q}': {e}", "warn")
            continue
        if not hits:
            continue
        def shape(h):
            m = h["videos"].get("medium") or {}
            portrait = (m.get("height") or 0) > (m.get("width") or 1)
            return portrait == (kind == "short")
        pool = [h for h in hits if shape(h)] or hits
        h = random.choice(pool[:6])
        files = [f for f in (h["videos"].get(k) for k in ("large", "medium", "small")) if f and f.get("url")]
        if not files:
            continue
        f = min(files, key=lambda f: abs((f.get("width") or 0) - SIZES[kind][0]))
        _download(f["url"], dest)
        used.add(("pb", h["id"]))
        return {"file": dest, "credit": f"{h.get('user', 'Pixabay')} (Pixabay)", "query": q}
    return None


def pexels_clip(query, kind, dest, used):
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    orient = "portrait" if kind == "short" else "landscape"
    want_w = SIZES[kind][0]
    for q in _queries(query):
        try:
            r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key},
                             params={"query": q, "orientation": orient, "per_page": 12, "size": "medium"},
                             timeout=30)
            use("pexels_calls")
            vids = [v for v in r.json().get("videos", []) if ("px", v["id"]) not in used]
        except Exception as e:
            log("footage", f"Pexels search failed for '{q}': {e}", "warn")
            continue
        if not vids:
            continue
        v = random.choice(vids[:6])
        files = [f for f in v["video_files"] if f.get("width") and f.get("file_type") == "video/mp4"]
        if not files:
            continue
        f = min(files, key=lambda f: abs(f["width"] - want_w))
        _download(f["link"], dest)
        used.add(("px", v["id"]))
        return {"file": dest, "credit": f"{v.get('user', {}).get('name', 'Pexels')} (Pexels)", "query": q}
    return None


def stock_clip(query, kind, dest, used):
    """Try each free stock source in turn (Pixabay, then Pexels)."""
    sources = [pixabay_clip, pexels_clip]
    if kind == "short":
        sources.reverse()  # Pexels has more vertical footage, when a key is available
    for src in sources:
        try:
            clip = src(query, kind, dest, used)
            if clip:
                return clip
        except Exception as e:
            log("footage", f"{src.__name__} failed: {e}", "warn")
    return None


# ---------- captions (ASS subtitles, shaped by libass so Bangla renders correctly) ----------
def _ts(s):
    s = max(0, s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{sec:05.2f}"


def _clean(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def ass_header(kind, font, size=None, align=None, margin=None):
    w, h = SIZES[kind]
    size = size or (82 if kind == "short" else 58)
    align = align or (5 if kind == "short" else 2)
    margin = margin if margin is not None else (0 if kind == "short" else 70)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,3,{align},70,70,{margin},1
Style: Hot,{font},{size},&H0000E6FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,3,{align},70,70,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def caption_lines(scenes, kind):
    """scenes: [{offset, dur, narration, words}] -> [(start, end, text)]"""
    per = 3 if kind == "short" else 7
    lines = []
    for sc in scenes:
        words = [w for w in sc["words"] if w["kind"] == "WordBoundary"]
        if words:
            for i in range(0, len(words), per):
                g = words[i:i + per]
                end = words[i + per]["start"] if i + per < len(words) else sc["dur"]
                lines.append((sc["offset"] + g[0]["start"], sc["offset"] + end, " ".join(w["text"] for w in g)))
        else:
            toks = sc["narration"].split()
            chunks = [toks[i:i + per] for i in range(0, len(toks), per)] or [[]]
            step = sc["dur"] / len(chunks)
            for i, c in enumerate(chunks):
                lines.append((sc["offset"] + i * step, sc["offset"] + (i + 1) * step, " ".join(c)))
    return lines


def write_ass(path, kind, font, lines):
    out = [ass_header(kind, font)]
    for i, (a, b, t) in enumerate(lines):
        style = "Hot" if (kind == "short" and i % 2 == 1) else "Default"
        out.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},{style},,0,0,0,,{_clean(t)}")
    Path(path).write_text("\n".join(out), encoding="utf-8")


def _esc_filter_path(p):
    return str(p).replace("\\", "/").replace(":", "\\:")


# ---------- render ----------
def make_video(vid_id, kind, script, voice, language):
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    w, h = SIZES[kind]
    font = "Noto Sans Bengali" if (BENGALI.search(json.dumps(script, ensure_ascii=False)) or language.lower().startswith("bang")) else "Noto Sans"
    scenes, used, credits = [], set(), []
    offset = 0.0
    total = len(script["scenes"])
    for i, sc in enumerate(script["scenes"]):
        text = sc["narration"].strip()
        if not text:
            continue
        mp3 = d / f"a{i:02d}.mp3"
        words = tts(text, voice, mp3)
        dur = duration(mp3)
        queries = [sc.get("visual"), sc.get("visual_backup"), script.get("broll")]
        clip = stock_clip(queries, kind, d / f"raw{i:02d}.mp4", used)
        seg = d / f"v{i:02d}.mp4"
        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1"
        if clip:
            credits.append(clip["credit"])
            run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(clip["file"]), "-t", f"{dur:.3f}", "-vf", vf,
                 "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(seg)])
        else:
            log("footage", f"No matching stock clip for '{sc.get('visual')}', using a colour background", "warn")
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x0b1f4b:s={w}x{h}:r=30", "-t", f"{dur:.3f}",
                 "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(seg)])
        scenes.append({"offset": offset, "dur": dur, "narration": text, "words": words, "audio": mp3, "video": seg})
        offset += dur
        if (i + 1) % 5 == 0 or i + 1 == total:
            log("render", f"Scene {i + 1}/{total} ready ({offset:.0f}s so far)")

    if not scenes:
        raise RuntimeError("Script had no scenes")
    (d / "v.txt").write_text("".join(f"file '{s['video'].name}'\n" for s in scenes))
    (d / "a.txt").write_text("".join(f"file '{s['audio'].name}'\n" for s in scenes))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "v.txt"), "-c", "copy", str(d / "video.mp4")])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "a.txt"), "-c:a", "aac", "-b:a", "160k", str(d / "audio.m4a")])
    write_ass(d / "subs.ass", kind, font, caption_lines(scenes, kind))
    out = d / f"{vid_id}.mp4"
    run(["ffmpeg", "-y", "-i", str(d / "video.mp4"), "-i", str(d / "audio.m4a"),
         "-vf", f"ass={_esc_filter_path(d / 'subs.ass')}", "-map", "0:v", "-map", "1:a",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)])

    # thumbnail: a frame + big text
    frame = d / "frame.jpg"
    run(["ffmpeg", "-y", "-ss", str(min(1.5, offset / 2)), "-i", str(out), "-frames:v", "1", str(frame)])
    tass = d / "thumb.ass"
    tsize = 150 if kind == "short" else 130
    Path(tass).write_text(ass_header(kind, font, tsize, 5, 0) +
                          f"Dialogue: 0,0:00:00.00,0:00:10.00,Hot,,0,0,0,,{_clean(script.get('thumbnail_text', ''))}",
                          encoding="utf-8")
    thumb = d / "thumb.jpg"
    run(["ffmpeg", "-y", "-i", str(frame), "-vf", f"ass={_esc_filter_path(tass)}", "-frames:v", "1", "-q:v", "3", str(thumb)])
    small = d / "thumb_small.jpg"
    run(["ffmpeg", "-y", "-i", str(thumb), "-vf", "scale=360:-2", "-q:v", "5", str(small)])
    log("render", f"Video rendered: {offset:.0f} seconds, {out.stat().st_size / 1e6:.1f} MB")
    return {"file": out, "thumb": thumb, "thumb_small": small, "seconds": round(offset, 1),
            "credits": sorted(set(credits))}
