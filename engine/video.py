"""Make a video: natural AI voice + AI pictures matched to each sentence (stock video as backup) + captions, via ffmpeg."""
import json
import os
import random
import re
import subprocess
import time
from pathlib import Path

import requests

from .images import scene_image, commons_photo, wiki_photos
from .thumbs import make_thumbnail, pick_source
from .util import log, use, WORK
from .voice import make_voice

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


CLIP_UA = {"User-Agent": "TrendEngineVideoMaker/1.0 (automated; python-requests)"}
_commons_busy = [False]
_pexels_off = [False]


def _pick_file(files, want_w):
    """files: [(url, width, height)] -> the one closest to our frame width (not tiny)."""
    files = [f for f in files if f[0]]
    if not files:
        return None
    return min(files, key=lambda f: abs((f[1] or 0) - want_w) + (0 if (f[1] or 0) >= want_w * 0.6 else 5000))


def pixabay_hits(query, kind):
    """Pixabay videos (free for YouTube, no credit needed), as candidate clips."""
    key = os.environ.get("PIXABAY_API_KEY")
    if not key or not query:
        return []
    try:
        r = requests.get("https://pixabay.com/api/videos/", timeout=30,
                         params={"key": key, "q": query[:100], "per_page": 30, "safesearch": "true"})
        use("pixabay_calls")
        hits = r.json().get("hits", [])
    except Exception as e:
        log("footage", f"Pixabay search failed for '{query}': {str(e)[:100]}", "warn")
        return []
    out = []
    for h in hits:
        v = h.get("videos", {})
        f = _pick_file([(v[x].get("url"), v[x].get("width"), v[x].get("height")) for x in ("large", "medium", "small")
                        if v.get(x)], SIZES[kind][0])
        if not f:
            continue
        slug = re.sub(r"[-_/]+", " ", re.sub(r"https?://[^/]+/videos/|\d+/?$", "", h.get("pageURL", ""))).strip()
        out.append({"id": f"pb{h['id']}", "about": f"{h.get('tags', '')} | {slug}", "url": f[0], "width": f[1],
                    "height": f[2], "seconds": h.get("duration", 0), "credit": None, "source": "Pixabay"})
    return out


def pexels_hits(query, kind):
    """Pexels videos (free for YouTube), lots of vertical footage. Needs PEXELS_API_KEY."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key or not query or _pexels_off[0]:
        return []
    try:
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key}, timeout=30,
                         params={"query": query, "per_page": 15, "size": "medium",
                                 "orientation": "portrait" if kind == "short" else "landscape"})
        use("pexels_calls")
        if r.status_code != 200:
            _pexels_off[0] = True       # e.g. the key is paused: ask once per video, not per scene
            log("footage", f"Pexels unavailable ({r.status_code}), using the other sources")
            return []
        vids = r.json().get("videos", [])
    except Exception as e:
        log("footage", f"Pexels search failed: {str(e)[:100]}", "warn")
        return []
    out = []
    for v in vids:
        f = _pick_file([(x.get("link"), x.get("width"), x.get("height")) for x in v.get("video_files", [])
                        if x.get("file_type") == "video/mp4"], SIZES[kind][0])
        if not f:
            continue
        slug = re.sub(r"[-_/]+", " ", re.sub(r"https?://[^/]+/video/|\d+/?$", "", v.get("url", ""))).strip()
        out.append({"id": f"px{v['id']}", "about": slug, "url": f[0], "width": f[1], "height": f[2],
                    "seconds": v.get("duration", 0), "credit": None, "source": "Pexels"})
    return out


def commons_hits(query, kind):
    """Free-licensed or public-domain videos on Wikimedia Commons, including real news and event footage.
    CC BY / BY-SA footage is credited in the description."""
    from .images import FREE_LICENCE, POLITICAL, _plain
    if not query or _commons_busy[0]:
        return []
    try:
        time.sleep(1.5)                       # Wikimedia asks automated tools to go slowly
        r = requests.get("https://commons.wikimedia.org/w/api.php", headers=CLIP_UA, timeout=30, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 12,
            "gsrsearch": f"{query} filetype:video", "prop": "videoinfo",
            "viprop": "url|size|mime|extmetadata|derivatives"})
        use("commons_calls")
        if r.status_code == 429 or "too-busy" in r.text[:300]:
            _commons_busy[0] = True
            log("footage", "Wikimedia is busy, no Commons clips for the rest of this video", "warn")
            return []
        pages = (r.json().get("query") or {}).get("pages", {})
    except Exception as e:
        log("footage", f"Commons video search failed: {str(e)[:100]}", "warn")
        return []
    out = []
    for p in pages.values():
        vi = (p.get("videoinfo") or [{}])[0]
        meta = vi.get("extmetadata", {})
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        desc = _plain((meta.get("ImageDescription") or {}).get("value", ""))[:200]
        title = p.get("title", "")[5:]
        if not FREE_LICENCE.search(lic) or POLITICAL.search(title + " " + desc):
            continue
        if not 3 <= float(vi.get("duration") or 0) <= 1200:
            continue
        ders = [(x.get("src"), x.get("width"), x.get("height")) for x in vi.get("derivatives", [])
                if "webm" in (x.get("type") or "") or "mp4" in (x.get("type") or "")]
        f = _pick_file(ders, SIZES[kind][0]) or (vi.get("url"), vi.get("width"), vi.get("height"))
        if not f[0] or (f[1] or 0) < 480:
            continue
        artist = _plain((meta.get("Artist") or {}).get("value", ""))[:60] or "unknown"
        out.append({"id": f"wc{p['pageid']}", "about": f"{title} | {desc}"[:220], "url": f[0], "width": f[1],
                    "height": f[2], "seconds": float(vi.get("duration") or 0), "source": "Wikimedia Commons",
                    "credit": f"Video: {title} by {artist}, {lic} (Wikimedia Commons)"})
    return out


def find_clips(ctl, topic, items, kind, star=""):
    """Search ALL free footage sources for every scene (Pixabay, Pexels, Wikimedia Commons), then let the AI approve
    only clips that truly fit each sentence. Returns {scene index: [approved clips, best first]}."""
    _commons_busy[0] = _pexels_off[0] = False
    cands, by_id, sentences, per_source = {}, {}, {}, {}
    star_hits = []
    if star:
        # free-licensed footage of the famous person themself (Wikimedia Commons), searched once for the whole video
        star_hits = commons_hits(star, kind)
        for x in star_hits:
            x["person"] = True
            x["about"] = f"[{star}] " + x["about"]
        if star_hits:
            log("footage", f"Found {len(star_hits)} free-licensed clips of {star} on Wikimedia Commons")
    for i, sc in enumerate(items):
        found = []
        if star_hits and (sc.get("visual_type") == "photo" or (sc.get("photo_query") or "").strip().lower() == star.lower()):
            found.extend(star_hits)
        main_q = sc.get("clip_query") or sc.get("visual")
        searches = [(pixabay_hits, q) for q in (main_q, sc.get("visual"), sc.get("visual_backup")) if q]
        searches += [(pexels_hits, main_q), (commons_hits, sc.get("commons_query") or main_q)]
        for fn, q in searches:
            for hit in fn(q, kind):
                if hit["id"] not in {x["id"] for x in found}:
                    found.append(hit)
                    per_source[hit["source"]] = per_source.get(hit["source"], 0) + 1
        found = found[:16]
        if found:
            cands[i] = [{"id": x["id"], "about": x["about"][:160]} for x in found]
            by_id.update({x["id"]: x for x in found})
            sentences[i] = sc.get("narration", "")
    if not cands:
        log("footage", "No clip candidates found for any scene", "warn")
        return {}
    try:
        from .ai import pick_clips
        chosen = pick_clips(ctl, topic, sentences, cands)
    except Exception as e:
        log("footage", f"AI clip check unavailable ({str(e)[:100]}), using strict word matching instead", "warn")
        chosen = {}
        for i, sc in enumerate(items):
            words = [w for w in re.findall(r"[a-z]+", (sc.get("clip_query") or "").lower()) if len(w) > 2]
            need = max(1, -(-len(words) // 2))
            chosen[i] = [c["id"] for c in cands.get(i, [])
                         if sum(w.rstrip("s") in by_id[c["id"]]["about"].lower() for w in words) >= need]
    out = {i: [by_id[x] for x in ids if x in by_id] for i, ids in chosen.items()}
    log("footage", f"Matched video clips: {sum(1 for v in out.values() if v)} of {len(items)} scenes have clips that "
                   f"really fit ({sum(len(c) for c in cands.values())} candidates checked)", sources=per_source,
        approved={str(i): [x["id"] for x in v] for i, v in out.items() if v})
    return out


def scene_clips(approved, kind, dur, d, i, used, credits):
    """Real moving footage for one scene from the approved clips: 1 clip per ~4.5 s (max 4), all different.
    Returns the rendered scene parts, or [] when there is no approved footage."""
    w, h = SIZES[kind]
    n = max(1, min(4, round(dur / 4.5)))
    picks = [x for x in approved if x["id"] not in used][:n]
    if not picks:
        return []
    parts, part_len = [], dur / len(picks)
    for k, hit in enumerate(picks):
        raw = d / f"raw{i:02d}_{k}{Path(hit['url'].split('?')[0]).suffix or '.mp4'}"
        try:
            with requests.get(hit["url"], stream=True, timeout=120, headers=CLIP_UA) as s:
                s.raise_for_status()
                with open(raw, "wb") as fh:
                    for chunk in s.iter_content(1 << 20):
                        fh.write(chunk)
            src_len = duration(raw)
        except Exception as e:
            log("footage", f"Clip download failed ({hit['source']}): {str(e)[:100]}", "warn")
            raw.unlink(missing_ok=True)
            continue
        start = max(0.0, (src_len - part_len) / 2) if src_len > part_len else 0.0
        # real footage already moves: show it steady and complete, no extra pan or zoom (that looks shaky)
        try:
            sw, sh = _dims(raw)
        except Exception:
            sw, sh = hit.get("width") or w, hit.get("height") or h
        tail = "fps=30,setsar=1,format=yuv420p"
        if kind == "short" and sw > sh * 1.05:
            # a wide clip in a vertical Short: the whole clip across the full width, over a blurred copy of itself
            vf = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=22:3,"
                  f"eq=brightness=-0.15[bg];[0:v]scale={w}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,{tail}")
        else:
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},{tail}"
        out = d / f"v{i:02d}_{k}.mp4"
        loop = ["-stream_loop", "-1"] if src_len < part_len else []
        try:
            run(["ffmpeg", "-y", *loop, "-ss", f"{start:.2f}", "-i", str(raw), "-t", f"{part_len:.3f}",
                 "-filter_complex" if ";" in vf else "-vf", vf,
                 "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-video_track_timescale", "15360",
                 str(out)])
        except Exception as e:
            log("footage", f"Clip could not be used ({hit['source']}): {str(e)[:100]}", "warn")
            continue
        finally:
            raw.unlink(missing_ok=True)
        used.add(hit["id"])
        if hit.get("credit"):
            credits.append(hit["credit"])
        parts.append(out)
    if not parts:
        return []
    if len(parts) < len(picks):           # a download failed: stretch the others to fill the scene
        return scene_clips_fill(parts, dur, d, i)
    return parts


def scene_clips_fill(parts, dur, d, i):
    out = d / f"v{i:02d}_fill.mp4"
    lst = d / f"v{i:02d}_fill.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    run(["ffmpeg", "-y", "-stream_loop", "-1", "-f", "concat", "-safe", "0", "-i", str(lst), "-t", f"{dur:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-video_track_timescale", "15360", str(out)])
    return [out]


def join_parts(parts, out):
    if len(parts) == 1:
        parts[0].replace(out)
        return
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])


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
    align = align or 2
    margin = margin if margin is not None else (400 if kind == "short" else 70)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,3,{align},70,70,{margin},1
Style: Hot,{font},{size},&H0000E6FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,3,{align},70,70,{margin},1
Style: Hook,{font},{int(size * 1.15)},&H00FFFFFF,&H000000FF,&H005F11E0,&H005F11E0,-1,0,0,0,100,100,0,0,3,18,0,8,80,80,{230 if kind == "short" else 70},1
Style: Sub,{font},{int(size * 0.95)},&H00FFFFFF,&H000000FF,&H000000CC,&H000000CC,-1,0,0,0,100,100,0,0,3,16,0,8,80,80,{230 if kind == "short" else 70},1
Style: Fact,{font},{int(size * 1.2)},&H0000E6FF,&H000000FF,&H30101010,&H30101010,-1,0,0,0,100,100,0,0,3,20,0,8,80,80,{560 if kind == "short" else 90},1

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
            # no word timing (natural AI voice): time each caption by its share of the characters
            toks = sc["narration"].split()
            chunks = [" ".join(toks[i:i + per]) for i in range(0, len(toks), per)] or [""]
            weights = [len(c) + 2 for c in chunks]
            t = sc["offset"]
            for c, wgt in zip(chunks, weights):
                step = sc["dur"] * wgt / sum(weights)
                lines.append((t, t + step, c))
                t += step
    return lines


POP = r"{\fad(60,140)\fscx70\fscy70\t(0,170,\fscx112\fscy112)\t(170,280,\fscx100\fscy100)}"


def write_ass(path, kind, font, lines, hook="", total=0, sub_text="", facts=()):
    out = [ass_header(kind, font)]
    for a, b, t in facts:
        if hook:
            a = max(a, 3.3)
        if t and b - a >= 0.8:
            out.append(f"Dialogue: 2,{_ts(a)},{_ts(b)},Fact,,0,0,0,,{POP}{_clean(t)}")
    if hook:
        out.append(f"Dialogue: 1,{_ts(0)},{_ts(min(3.2, total))},Hook,,0,0,0,,{_clean(hook)}")
    if sub_text and total > 12:
        out.append(f"Dialogue: 1,{_ts(total - 3.0)},{_ts(total)},Sub,,0,0,0,,{_clean(sub_text)}")
    for i, (a, b, t) in enumerate(lines):
        style = "Hot" if (kind == "short" and i % 2 == 1) else "Default"
        out.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},{style},,0,0,0,,{_clean(t)}")
    Path(path).write_text("\n".join(out), encoding="utf-8")


def _esc_filter_path(p):
    return str(p).replace("\\", "/").replace(":", "\\:")


# ---------- render ----------
def _dims(path):
    p = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
             "-of", "csv=p=0", str(path)])
    w, h = p.strip().split(",")[:2]
    return int(w), int(h)


def still_to_clip(img, dur, kind, out, i):
    """Turn one picture into a shot with a slow, gentle zoom, exactly `dur` seconds long."""
    w, h = SIZES[kind]
    frames = max(2, int(round(dur * 30)))
    iw, ih = _dims(img)
    comp = out.with_suffix(".png")
    if abs(iw / ih - w / h) > 0.12:
        # different shape: picture in the middle over a blurred copy of itself
        run(["ffmpeg", "-y", "-i", str(img), "-filter_complex",
             f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=28:4,eq=brightness=-0.12[bg];"
             + (f"[0:v]scale=-2:{int(h * 0.56)},crop='min(iw,{w})':ih[fg];" if (h > w and iw > ih)   # wide photo in a Short: show it big
                else f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];")
             + "[bg][fg]overlay=(W-w)/2:(H-h)/2",
             "-frames:v", "1", str(comp)])
    else:
        run(["ffmpeg", "-y", "-i", str(img), "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
             "-frames:v", "1", str(comp)])
    # calm, professional movement: a slow, gentle zoom only (no sideways pans)
    moves = [
        ("1+0.06*on/{f}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),                   # gentle zoom in
        ("1.06-0.06*on/{f}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),                # gentle zoom out
        ("1.02+0.05*on/{f}", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*0.35"),               # gentle zoom in, upper part
    ]
    z, x, y = (m.format(f=frames) for m in moves[i % len(moves)])
    run(["ffmpeg", "-y", "-i", str(comp), "-vf",
         f"scale={w * 2}:{h * 2},zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps=30,format=yuv420p",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(out)])


def join_audio(files, out):
    """Join the voice clips by decoding each one (any format: mp3, wav, ...) into one clean track.
    The old way (concat demuxer) copied the first file's format onto all others: on 2026-12-16 a WAV first clip
    followed by MP3 clips gave a video with voice only in scene 1 and an '85 minute' sound track."""
    args = ["ffmpeg", "-y"]
    for f in files:
        args += ["-i", str(f)]
    chains = "".join(f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=mono[a{i}];"
                     for i in range(len(files)))
    chains += "".join(f"[a{i}]" for i in range(len(files))) + f"concat=n={len(files)}:v=0:a=1[out]"
    run(args + ["-filter_complex", chains, "-map", "[out]", "-c:a", "aac", "-b:a", "160k", str(out)])


def check_video(path, expected):
    """Never upload a broken file: picture and sound must both be there and about as long as the script."""
    out = json.loads(run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration",
                          "-of", "json", str(path)]))
    total = float(out["format"]["duration"])
    lens = {st["codec_type"]: float(st.get("duration") or 0) for st in out.get("streams", [])}
    problems = []
    if "audio" not in lens or "video" not in lens:
        problems.append(f"missing {'sound' if 'audio' not in lens else 'picture'}")
    if abs(total - expected) > 2:
        problems.append(f"length {total:.1f}s but the voice-over is {expected:.1f}s")
    if lens.get("audio") and lens.get("video") and abs(lens["audio"] - lens["video"]) > 1.5:
        problems.append(f"sound {lens['audio']:.1f}s vs picture {lens['video']:.1f}s")
    if problems:
        raise RuntimeError("Broken video, not uploading: " + "; ".join(problems))
    log("render", f"Checked the file: picture and sound both {total:.1f}s")


def shot(img, dur, kind, out, i):
    """One scene from one picture. On Shorts, a long scene becomes 2 quick shots (a punch-in cut half way),
    so the picture changes about every 2-3 seconds and viewers don't swipe away."""
    if kind != "short" or dur <= 3.4:
        return still_to_clip(img, dur, kind, out, i)
    a, b = out.with_name(out.stem + "a.mp4"), out.with_name(out.stem + "b.mp4")
    first = round(dur * 0.5, 3)
    still_to_clip(img, first, kind, a, i)
    still_to_clip(img, dur - first, kind, b, i + 1)   # a different gentle move for the second shot
    lst = out.with_name(out.stem + ".txt")
    lst.write_text(f"file '{a.name}'\nfile '{b.name}'\n")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])


def make_video(vid_id, kind, script, ctl):
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    w, h = SIZES[kind]
    language = ctl.get("language", "Bangla")
    font = "Noto Sans Bengali" if (BENGALI.search(json.dumps(script, ensure_ascii=False)) or language.lower().startswith("bang")) else "Noto Sans"
    items = [sc for sc in script["scenes"] if sc.get("narration", "").strip()]
    if not items:
        raise RuntimeError("Script had no scenes")
    voices = make_voice([sc["narration"].strip() for sc in items], ctl, d)
    star = (script.get("celebrity") or "").strip()
    if star:
        # a famous person is the subject: open on their real photo and come back to it every other scene
        for n, sc in enumerate(items):
            if n % 2 == 0 and not (sc.get("photo_query") or "").strip():
                sc["photo_query"] = star
            if n % 2 == 0:
                sc["visual_type"] = "photo"
    approved = find_clips(ctl, script.get("title_youtube") or script.get("broll", ""), items, kind, star)
    style = ctl.get("visual_style", "ai")
    scenes, used, credits, ai_count, real_count, photos_used, clip_count = [], set(), [], 0, 0, set(), 0
    offset = 0.0
    total = len(items)
    thumb_pics = []   # real photos used, the first one becomes the thumbnail
    for i, (sc, vo) in enumerate(zip(items, voices)):
        if i == 0:
            # the voice must start at the very first frame: cut any silence before the first word
            trimmed = d / ("a_first" + Path(vo["audio"]).suffix)   # same format as the other voice files
            try:
                run(["ffmpeg", "-y", "-i", str(vo["audio"]), "-af",
                     "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05", str(trimmed)])
                if duration(trimmed) > 0.5:
                    vo["audio"] = trimmed
            except Exception:
                pass
        dur = duration(vo["audio"])
        seg = d / f"v{i:02d}.mp4"
        done = False
        img = d / f"img{i:02d}.jpg"
        want_photo = sc.get("visual_type") == "photo" and (sc.get("photo_query") or "").strip()
        if any(x.get("person") for x in approved.get(i, [])):
            want_photo = False      # real footage of the famous person exists and was approved: show it before photos

        def try_clips():
            parts = scene_clips(approved.get(i, []), kind, dur, d, i, used, credits)
            if parts:
                join_parts(parts, seg)
            return bool(parts)

        def try_photo():
            q = (sc.get("photo_query") or "").strip()
            if not q:
                return False
            # 1) the subject's own Wikipedia article: up to 3 real photos, shown one after another
            got = wiki_photos(q, d, f"wp{i:02d}", photos_used, 3 if dur > 5 else 1)
            if got:
                parts = []
                for k, (pic, credit) in enumerate(got):
                    part = d / f"p{i:02d}_{k}.mp4"
                    shot(pic, dur / len(got), kind, part, i + k)
                    parts.append(part)
                    credits.append(credit)
                    thumb_pics.append(pic)
                join_parts(parts, seg)
                return True
            # 2) Wikimedia Commons search
            credit = commons_photo(q, img, kind, photos_used)
            if credit:
                shot(img, dur, kind, seg, i)
                credits.append(credit)
                thumb_pics.append(img)
            return bool(credit)

        # moving footage first (it holds viewers best); a real photo first only when the named person/thing matters
        for attempt in ((try_photo, try_clips) if want_photo else (try_clips, try_photo)):
            if attempt():
                done = True
                if attempt is try_clips:
                    clip_count += 1
                else:
                    real_count += 1
                break
        if style == "ai" and not done:
            src = scene_image(sc.get("image_prompt") or sc.get("visual") or script.get("broll", ""), kind, img, ctl)
            if src:
                shot(img, dur, kind, seg, i)
                ai_count += 1
                done = True
        if not done:
            clip = None     # unchecked stock footage is never used: better a plain background than an unrelated clip
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1"
            if clip:
                credits.append(clip["credit"])
                run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(clip["file"]), "-t", f"{dur:.3f}", "-vf", vf,
                     "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(seg)])
            else:
                log("footage", f"No picture or clip for scene {i + 1}, using a colour background", "warn")
                run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x0b1f4b:s={w}x{h}:r=30", "-t", f"{dur:.3f}",
                     "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(seg)])
        scenes.append({"offset": offset, "dur": dur, "narration": sc["narration"].strip(), "words": vo["words"],
                       "fact": (sc.get("on_screen") or "").strip(),
                       "audio": vo["audio"], "video": seg, "chapter": (sc.get("chapter") or "").strip()})
        offset += dur
        if (i + 1) % 5 == 0 or i + 1 == total:
            log("render", f"Scene {i + 1}/{total} ready ({offset:.0f}s so far, {clip_count} video clips, {real_count} real photos, {ai_count} AI pictures)")

    if not scenes:
        raise RuntimeError("Script had no scenes")
    (d / "v.txt").write_text("".join(f"file '{s['video'].name}'\n" for s in scenes))
    (d / "a.txt").write_text("".join(f"file '{s['audio'].name}'\n" for s in scenes))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "v.txt"), "-c", "copy", str(d / "video.mp4")])
    join_audio([sc["audio"] for sc in scenes], d / "audio.m4a")
    sub_text = ctl.get("subscribe_text") or ("সাবস্ক্রাইব করুন 🔔" if font == "Noto Sans Bengali" else "Subscribe for more")
    write_ass(d / "subs.ass", kind, font, caption_lines(scenes, kind), script.get("hook_text", ""), offset,
              sub_text.replace("🔔", "").strip(),
              [(s["offset"] + 0.15, s["offset"] + min(s["dur"], 3.6), s["fact"]) for s in scenes if s["fact"]])
    out = d / f"{vid_id}.mp4"
    vf = f"[0:v]ass={_esc_filter_path(d / 'subs.ass')}[s]"
    if kind == "short":
        # thin progress bar along the top: viewers see how little is left, so they stay to the end
        vf += (f";color=c=0xFFD400:s={w}x12:r=30:d={offset:.2f}[bar];"
               f"[s][bar]overlay=x='-w+w*t/{offset:.2f}':y=0:eof_action=pass[v]")
    else:
        vf += ";[s]null[v]"
    run(["ffmpeg", "-y", "-i", str(d / "video.mp4"), "-i", str(d / "audio.m4a"),
         "-filter_complex", vf, "-map", "[v]", "-map", "1:a",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)])

    check_video(out, offset)

    # thumbnail: clean scene picture (no burned-in captions) + punched-up colours + huge two-colour headline + badge
    thumb = d / "thumb.jpg"
    frame = d / "frame.jpg"
    pics = sorted(d.glob("img[0-9][0-9].jpg"))
    try:
        if star and not thumb_pics:       # the person's footage replaced the photos: fetch their photo just for the thumbnail
            thumb_pics.extend(pic for pic, _ in wiki_photos(star, d, "thumb", set(), 3))
        cands = list(thumb_pics) + [p for p in pics if p not in thumb_pics]
        if cands:
            src, face = pick_source(cands)      # real photo with a clear face first: faces lift clicks
        else:
            run(["ffmpeg", "-y", "-ss", str(min(1.5, offset / 2)), "-i", str(d / "video.mp4"), "-frames:v", "1", str(frame)])
            src, face = frame, None
        badges = {"sports": "খেলার খবর", "entertainment": "এক্সক্লুসিভ", "tech": "টেক", "news": "ব্রেকিং"}
        badge = (ctl.get("thumb_badges") or badges).get(str(script.get("playlist", "")).lower(), "ট্রেন্ডিং") \
            if font == "Noto Sans Bengali" else "TRENDING"
        make_thumbnail(run, d, src, script.get("thumbnail_text") or script.get("hook_text") or script.get("title_youtube", ""),
                       font, w, h, badge, ctl.get("channel_name", "Trend Bangla"), thumb, face)
    except Exception as e:
        # never lose a video over a thumbnail: fall back to the old plain frame + text
        log("render", f"New thumbnail failed ({str(e)[-200:]}), using the plain one", "warn")
        run(["ffmpeg", "-y", "-ss", str(min(1.5, offset / 2)), "-i", str(out), "-frames:v", "1", str(frame)])
        tass = d / "thumb.ass"
        tsize = 150 if kind == "short" else 130
        Path(tass).write_text(ass_header(kind, font, tsize, 5, 0) +
                              f"Dialogue: 0,0:00:00.00,0:00:10.00,Hot,,0,0,0,,{_clean(script.get('thumbnail_text', ''))}",
                              encoding="utf-8")
        run(["ffmpeg", "-y", "-i", str(frame), "-vf", f"ass={_esc_filter_path(tass)}", "-frames:v", "1", "-q:v", "3", str(thumb)])
    small = d / "thumb_small.jpg"
    run(["ffmpeg", "-y", "-i", str(thumb), "-vf", "scale=360:-2", "-q:v", "5", str(small)])
    log("render", f"Video rendered: {offset:.0f} seconds, {out.stat().st_size / 1e6:.1f} MB")
    return {"file": out, "thumb": thumb, "thumb_small": small, "seconds": round(offset, 1),
            "credits": list(dict.fromkeys(credits)), "ai_images": ai_count, "real_photos": real_count, "video_clips": clip_count,
            "chapters": [(round(sc["offset"]), sc["chapter"]) for sc in scenes if sc["chapter"]]}
