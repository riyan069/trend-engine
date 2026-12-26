"""Make a video: find footage from every free source, let the AI look at it, cut it fast to the voice, add music, effects
and word-by-word captions."""
import json
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from . import captions, edit, memory, sound
from .edit import run
from .images import commons_photo, scene_image, wiki_photo_hits
from .thumbs import find_face, make_thumbnail, pick_source
from .util import WORK, log, use
from .voice import duration, make_voice

SIZES = edit.SIZES
BENGALI = re.compile(r"[\u0980-\u09ff]")
MAX_CLIP_MB = 70


# ---------- footage search ----------
CLIP_UA = {"User-Agent": "TrendEngineVideoMaker/1.0 (automated; python-requests)"}
_commons_busy = [False]
_pexels_off = [False]


def _pick_file(files, kind):
    """files: [(url, width, height, bytes)] -> sharp enough to fill the frame, but not a giant download.
    A wide clip is cropped to a tall picture, so its HEIGHT decides how sharp it looks."""
    want = SIZES[kind][1]
    files = [f for f in files if f[0] and (f[3] or 0) < MAX_CLIP_MB * 1e6]
    if not files:
        return None
    good = [f for f in files if (f[2] or 0) >= want * 0.55]
    return min(good, key=lambda f: abs((f[2] or 0) - want)) if good else max(files, key=lambda f: f[2] or 0)


def pixabay_hits(query, kind):
    """Pixabay videos (free for YouTube, no credit needed), as candidate clips."""
    key = os.environ.get("PIXABAY_API_KEY")
    if not key or not query:
        return []
    try:
        r = requests.get("https://pixabay.com/api/videos/", timeout=30,
                         params={"key": key, "q": query[:100], "per_page": 40, "safesearch": "true"})
        use("pixabay_calls")
        hits = r.json().get("hits", [])
    except Exception as e:
        log("footage", f"Pixabay search failed for '{query}': {str(e)[:100]}", "warn")
        return []
    out = []
    for h in hits:
        v = h.get("videos", {})
        f = _pick_file([(v[x].get("url"), v[x].get("width"), v[x].get("height"), v[x].get("size")) for x in ("large", "medium", "small")
                        if v.get(x)], kind)
        if not f:
            continue
        slug = re.sub(r"[-_/]+", " ", re.sub(r"https?://[^/]+/videos/|\d+/?$", "", h.get("pageURL", ""))).strip()
        out.append({"id": f"pb{h['id']}", "about": f"{h.get('tags', '')} | {slug}", "url": f[0], "width": f[1],
                    "height": f[2], "seconds": h.get("duration", 0), "credit": None, "source": "Pixabay", "type": "clip",
                    "thumb": next((v[x]["thumbnail"] for x in ("small", "tiny", "medium", "large")
                                   if (v.get(x) or {}).get("thumbnail")), None)})
    return out


def pexels_hits(query, kind):
    """Pexels videos (free for YouTube), lots of vertical footage. Needs PEXELS_API_KEY."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key or not query or _pexels_off[0]:
        return []
    try:
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key}, timeout=30,
                         params={"query": query, "per_page": 25, "size": "medium",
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
        f = _pick_file([(x.get("link"), x.get("width"), x.get("height"), x.get("size")) for x in v.get("video_files", [])
                        if x.get("file_type") == "video/mp4"], kind)
        if not f:
            continue
        slug = re.sub(r"[-_/]+", " ", re.sub(r"https?://[^/]+/video/|\d+/?$", "", v.get("url", ""))).strip()
        out.append({"id": f"px{v['id']}", "about": slug, "url": f[0], "width": f[1], "height": f[2],
                    "seconds": v.get("duration", 0), "credit": None, "source": "Pexels", "type": "clip", "thumb": v.get("image")})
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
            "viprop": "url|size|mime|extmetadata|derivatives", "viurlwidth": 320})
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
        ders = [(x.get("src"), x.get("width"), x.get("height"), 0) for x in vi.get("derivatives", [])
                if "webm" in (x.get("type") or "") or "mp4" in (x.get("type") or "")]
        f = _pick_file(ders, kind) or (vi.get("url"), vi.get("width"), vi.get("height"))
        if not f[0] or (f[1] or 0) < 480:
            continue
        artist = _plain((meta.get("Artist") or {}).get("value", ""))[:60] or "unknown"
        out.append({"id": f"wc{p['pageid']}", "about": f"{title} | {desc}"[:220], "url": f[0], "width": f[1],
                    "height": f[2], "seconds": float(vi.get("duration") or 0), "source": "Wikimedia Commons", "type": "clip",
                    "thumb": vi.get("thumburl"),
                    "credit": f"Video: {title} by {artist}, {lic} (Wikimedia Commons)"})
    return out


def _shape(hit, kind):
    """Clips already shaped like our frame lose nothing when they fill the screen."""
    w, h = hit.get("width") or 16, hit.get("height") or 9
    return (h > w) == (kind == "short")


def _thumbs(hits):
    """A small picture of every candidate for the AI to look at. -> {id: jpeg bytes}"""
    import cv2
    import numpy as np

    def one(hit):
        try:
            r = requests.get(hit["thumb"], headers=CLIP_UA, timeout=20)
            img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
            k = 256 / max(img.shape[:2])
            ok, jpg = cv2.imencode(".jpg", cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 72])
            return (hit["id"], jpg.tobytes()) if ok else None
        except Exception:
            return None
    wiki = [h for h in hits if h.get("thumb") and "wikimedia" in h["thumb"]]
    rest = [h for h in hits if h.get("thumb") and "wikimedia" not in h["thumb"]]
    with ThreadPoolExecutor(8) as fast, ThreadPoolExecutor(2) as gentle:      # Wikimedia asks tools to go slowly
        a, b = fast.map(one, rest), gentle.map(one, wiki)
        return dict(x for x in [*a, *b] if x)


def find_footage(ctl, topic, items, kind, star="", article=""):
    """Search every free source for every scene, skip what we showed in earlier videos, and let the AI look at the rest.
    Returns {scene index: [chosen clips and photos, best first]}."""
    _commons_busy[0] = _pexels_off[0] = False
    shown = memory.recent()
    shared = []                                # pictures that fit the whole story: its article, its famous person
    if article:
        shared += wiki_photo_hits(article, whole_article=True)
    if star:
        shared += wiki_photo_hits(star) + [dict(x, about=f"[{star}] " + x["about"]) for x in commons_hits(star, kind)[:6]]
    if not shared and kind == "short":
        shared += commons_hits(topic_words(items), kind)[:5]
    cands, by_id, sentences, per_source, taken = {}, {}, {}, {}, set()
    per_scene = 9 if kind == "short" else 5
    for i, sc in enumerate(items):
        shots = [q for q in (sc.get("shots") or [sc.get("clip_query"), sc.get("visual"), sc.get("visual_backup")]) if isinstance(q, str) and q.strip()]
        lists = []
        for q in shots[:3]:
            hits = pixabay_hits(q, kind) + pexels_hits(q, kind)
            fresh = [h for h in hits if h["id"] not in shown and h["id"] not in taken and (h["seconds"] or 9) >= 2]
            fresh.sort(key=lambda h: (not _shape(h, kind)))
            top = fresh[:10]
            random.shuffle(top)                # not always the same first results
            lists.append(sorted(top, key=lambda h: not _shape(h, kind)))
        lists.append(wiki_photo_hits(sc.get("photo_query"))[:4] if sc.get("photo_query") else [])
        if sc.get("commons_query"):
            lists.append([h for h in commons_hits(sc["commons_query"], kind) if h["id"] not in shown][:3])
        found = []
        for k in range(max((len(x) for x in lists), default=0)):       # one from each search in turn: variety
            for x in lists:
                if k < len(x) and x[k]["id"] not in taken and len(found) < per_scene:
                    found.append(x[k])
                    taken.add(x[k]["id"])
        for h in found:
            per_source[h["source"]] = per_source.get(h["source"], 0) + 1
        cands[i] = found + [h for h in shared if h["id"] not in {x["id"] for x in found}][:6]
        by_id.update({h["id"]: h for h in cands[i]})
        sentences[i] = sc.get("narration", "")
    if not by_id:
        log("footage", "No footage found for any scene", "warn")
        return {}
    chosen = {}
    try:
        from .ai import look_at_clips
        step = len(items) if kind == "short" else 8
        for a in range(0, len(items), step):
            part = range(a, min(len(items), a + step))
            pictures = _thumbs(list({h["id"]: h for i in part for h in cands[i]}.values()))
            chosen.update(look_at_clips(ctl, topic, {i: sentences[i] for i in part}, {i: cands[i] for i in part}, pictures))
    except Exception as e:
        log("footage", f"The AI could not look at the clips ({str(e)[:100]}), matching words instead", "warn")
        for i, sc in enumerate(items):
            words = {w.rstrip("s") for q in (sc.get("shots") or []) for w in re.findall(r"[a-z]{3,}", str(q).lower())}
            chosen[i] = [h["id"] for h in cands[i] if h["type"] == "photo" or sum(w in h["about"].lower() for w in words) >= 2][:4]
    out, used = {}, set()
    for i in range(len(items)):
        out[i] = [by_id[x] for x in dict.fromkeys(chosen.get(i, [])) if x in by_id and x not in used]
        used |= {h["id"] for h in out[i]}
    log("footage", f"Looked at {len(by_id)} clips and photos, {sum(bool(v) for v in out.values())} of {len(items)} scenes have good ones",
        sources=per_source, skipped_as_already_shown=len(shown), approved={str(i): [x["id"] for x in v] for i, v in out.items() if v})
    return out


def topic_words(items):
    return next((sc["commons_query"] for sc in items if sc.get("commons_query")), "")


# ---------- turning footage into shots ----------
class Bench:
    """Downloaded footage of one video, ready to be cut: every clip with its best moments."""

    def __init__(self, folder, kind):
        self.d, self.kind, self.ready, self.credits, self.shown = folder, kind, {}, [], []

    def load(self, hit):
        """-> {"file", "still", "spots": [(start, focus x)], ...} or None"""
        if hit["id"] in self.ready:
            return self.ready[hit["id"]]
        item, still = None, hit["type"] == "photo"
        f = self.d / f"src{len(self.ready):02d}{'.jpg' if still else '.mp4'}"
        try:
            for wait in (0, 6, 15):
                time.sleep(wait + (1 if "wikimedia" in hit["url"] else 0))
                r = requests.get(hit["url"], stream=True, timeout=90, headers=CLIP_UA)
                if r.status_code != 429:
                    break
            r.raise_for_status()
            size = 0
            with open(f, "wb") as out:
                for chunk in r.iter_content(1 << 20):
                    size += len(chunk)
                    if size > MAX_CLIP_MB * 1.5e6:
                        raise RuntimeError("file is too big")
                    out.write(chunk)
            w, h, secs = edit.probe(f)
            item = {"id": hit["id"], "file": f, "still": still, "w": w, "h": h, "secs": secs, "credit": hit.get("credit")}
            if still:
                item["spots"] = [still_focus(f)]
            else:
                item["spots"] = edit.windows(edit.study(f), min(2.2, max(0.8, secs - 0.2)), secs, 4)
                if not item["spots"]:
                    log("footage", f"Skipped a dark or empty clip ({hit['source']})")
                    item = None
        except Exception as e:
            log("footage", f"Could not use {hit['source']} {hit['type']}: {str(e)[:100]}", "warn")
            item = None
        self.ready[hit["id"]] = item
        return item

    def add_picture(self, path):
        self.ready[str(path)] = item = {"id": None, "file": path, "still": True, "spots": [still_focus(path)], "credit": None,
                                        "secs": 0, **dict(zip("wh", edit.probe(path)[:2]))}
        return item

    def mark(self, item):
        if item["id"] and item["id"] not in self.shown:
            self.shown.append(item["id"])
            if item["credit"]:
                self.credits.append(item["credit"])


def still_focus(path):
    """Where to look in a photo: the face, else a little above the middle."""
    face = find_face(path)
    if face:
        x, y, w, h, iw, ih = face
        return ((x + w / 2) / iw, (y + h / 2) / ih)
    return (0.5, 0.42)


def crop_position(centre, visible):
    """The point `centre` (0-1 of the picture) should be in the middle of a crop showing `visible` (0-1) of it."""
    return 0.5 if visible >= 0.995 else min(1.0, max(0.0, (centre - visible / 2) / (1 - visible)))


def build_scene(bench, sources, frames, kind, i, move, extra):
    """Cut one scene. sources: items for this scene. extra: items of other scenes, used when a scene has none."""
    w, h = SIZES[kind]
    parts, uses = [], {}
    pool = sources or extra
    for k, n in enumerate(frames):
        out, length = bench.d / f"s{i:02d}_{k}.mp4", n / 30
        order = sorted(range(len(pool)), key=lambda j: (uses.get(j, 0), j))       # least used first
        for j in order:
            item = pool[j]
            turn = uses.get(j, 0)
            spot = item["spots"][turn % len(item["spots"])]
            style = "slam" if i == 0 and k == 0 else ("close" if turn and (item["still"] or len(item["spots"]) == 1) else next(move, "in"))
            shape = item["w"] / item["h"]
            seen_x, seen_y = min(1.0, (w / h) / shape), min(1.0, shape / (w / h))
            sweep = (1 if (i + k) % 2 else -1) if item["still"] and seen_x < 0.62 and not turn and spot == (0.5, 0.42) else 0
            start = 0 if item["still"] else max(0.0, min(spot[0], item["secs"] - length - 0.05))
            if not item["still"] and item["secs"] < length + 0.05:
                continue
            fx = crop_position(spot[0] if item["still"] else spot[1], seen_x)
            try:
                edit.render(item["file"], item["still"], start, n, kind, style, out, fx,
                            crop_position(spot[1] if item["still"] else 0.45, seen_y), flash=k == 0 and i > 0, sweep=sweep)
            except Exception as e:
                log("render", f"One shot failed, trying another picture: {str(e)[-160:]}", "warn")
                uses[j] = uses.get(j, 0) + 5
                continue
            uses[j] = turn + 1
            bench.mark(item)
            parts.append(out)
            break
        else:
            log("footage", f"No picture for a shot in scene {i + 1}, using a colour background", "warn")
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"gradients=s={w}x{h}:c0=0x1b2a6b:c1=0x7a1b5e:speed=0.03:r=30", "-frames:v", str(n),
                 "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-video_track_timescale", "15360", str(out)])
            parts.append(out)
    return parts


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
    run(args + ["-filter_complex", chains, "-map", "[out]", "-c:a", "pcm_s16le", str(out)])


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


def make_video(vid_id, kind, script, ctl):
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    w, h = SIZES[kind]
    bangla = bool(BENGALI.search(json.dumps(script, ensure_ascii=False)))
    font = "Noto Sans Bengali" if bangla else "Noto Sans"
    items = [sc for sc in script["scenes"] if (sc.get("narration") or "").strip()]
    if not items:
        raise RuntimeError("Script had no scenes")
    mood = script.get("mood") if script.get("mood") in sound.MOODS else "wonder"
    star = (script.get("celebrity") or "").strip()

    # 1) voice, and when every word is spoken
    files, voice = make_voice([sc["narration"].strip() for sc in items], ctl, d, mood, vid_id)
    offset, scenes, words = 0.0, [], []
    for sc, f in zip(items, files):
        dur = duration(f)
        spoken = captions.align(sc["narration"].strip(), dur, captions.silences(f))
        scenes.append({"sc": sc, "audio": f, "offset": offset, "dur": dur, "words": spoken})
        words += [{**x, "start": x["start"] + offset, "end": x["end"] + offset} for x in spoken]
        offset += dur
    total = offset

    # 2) footage the AI has looked at
    chosen = find_footage(ctl, script.get("title_english") or script.get("title_youtube") or script.get("broll", ""), items, kind, star,
                          script.get("article", ""))
    bench, move = Bench(d, kind), edit.moves(vid_id)
    plans, ai_count = [], 0
    for i, s in enumerate(scenes):
        spans = edit.cut_times(s["dur"], s["words"], first=i == 0, kind=kind)
        sources = []
        for hit in chosen.get(i, []):
            if len(sources) >= min(4, len(spans)):
                break
            item = bench.load(hit)
            if item:
                sources.append(item)
        if not sources:
            q = (s["sc"].get("photo_query") or "").strip()
            pic = d / f"img{i:02d}.jpg"
            credit = commons_photo(q, pic, kind, set()) if q else None
            if credit:
                bench.credits.append(credit)
            elif scene_image(s["sc"].get("image_prompt") or script.get("broll", ""), kind, pic, ctl):
                ai_count += 1
            if pic.exists():
                sources.append(bench.add_picture(pic))
        plans.append((spans, sources))

    # 3) cut
    every = [x for _, src in plans for x in src]
    parts = []
    jobs = []
    with ThreadPoolExecutor(3) as pool:
        for i, (s, (spans, sources)) in enumerate(zip(scenes, plans)):
            mine = iter([next(move) for _ in range(len(spans) * 6)])
            jobs.append(pool.submit(build_scene, bench, sources, edit.frame_grid(spans, s["offset"]), kind, i, mine,
                                    every[i % max(1, len(every)):] + every))
    for job in jobs:
        parts += job.result()
    shots = len(parts)
    log("render", f"{shots} shots, a new picture every {total / max(1, shots):.1f} seconds, {len(bench.shown)} different clips and photos, "
                  f"{ai_count} AI pictures")
    (d / "v.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "v.txt"), "-c", "copy", str(d / "video.mp4")])

    # 4) sound: voice + our own music + effects on the cuts, the facts and the twist
    join_audio([s["audio"] for s in scenes], d / "voice.wav")
    facts = [(s["offset"] + 0.1, s["offset"] + min(s["dur"], 2.8), (s["sc"].get("on_screen") or "").strip()) for s in scenes]
    facts = [f for f in facts if f[2]]
    events = [(0.0, "impact", .85)]
    for i, s in enumerate(scenes[1:], 1):
        if s["sc"].get("beat") == "twist":
            events += [(s["offset"], "riser", .5), (s["offset"], "impact", .9)]
        elif kind == "short" or i % 3 == 0:
            events.append((s["offset"], "whoosh", .5))
    events += [(max(a, 2.5), "pop", .4) for a, b, _ in facts if b - max(a, 2.5) > .7]
    sub = None
    if total > 14:
        at = scenes[max(1, int(len(scenes) * .6))]["offset"] + .2       # in the middle: a call at the end tells people to leave
        sub = (at, min(total, at + 2.0), ctl.get("subscribe_text") or ("সাবস্ক্রাইব করুন" if bangla else "Subscribe"))
        events.append((at, "ding", .3))
    sound.save_wav(d / "music.wav", sound.music(total + .1, mood, vid_id))
    sound.save_wav(d / "fx.wav", sound.effects(total + .1, events, vid_id))
    edit.mix(d / "voice.wav", d / "music.wav", d / "fx.wav", d / "audio.m4a", float(ctl.get("music_volume", .30)))

    # 5) captions and the final file
    captions.write(d / "subs.ass", kind, font, words, total, script.get("hook_text", ""), facts, sub)
    out = d / f"{vid_id}.mp4"
    fonts = f":fontsdir={_esc(ctl['fonts_dir'])}" if ctl.get("fonts_dir") else ""
    run(["ffmpeg", "-y", "-i", str(d / "video.mp4"), "-i", str(d / "audio.m4a"), "-filter_complex",
         f"[0:v]ass={_esc(d / 'subs.ass')}{fonts}[v]", "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "fast",
         "-crf", "20", "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest",
         "-movflags", "+faststart", str(out)])
    check_video(out, total)
    thumb, small = thumbnail(d, script, kind, font, bench, star, ctl, out)
    log("render", f"Video rendered: {total:.0f} seconds, {out.stat().st_size / 1e6:.1f} MB")
    clips = sum(1 for x in bench.ready.values() if x and x["id"] in bench.shown and not x["still"])
    return {"file": out, "thumb": thumb, "thumb_small": small, "seconds": round(total, 1), "credits": list(dict.fromkeys(bench.credits)),
            "ai_images": ai_count, "real_photos": len(bench.shown) - clips, "video_clips": clips, "shown": bench.shown, "shots": shots,
            "voice": voice, "mood": mood,
            "chapters": [(round(s["offset"]), s["sc"]["chapter"].strip()) for s in scenes if (s["sc"].get("chapter") or "").strip()]}


def _esc(p):
    return "'" + str(p).replace("\\", "/").replace(":", "\\:") + "'"


def thumbnail(d, script, kind, font, bench, star, ctl, video):
    """A clean picture (a real photo with a face when there is one), a huge headline and a badge."""
    w, h = SIZES[kind]
    thumb, frame, small = d / "thumb.jpg", d / "frame.jpg", d / "thumb_small.jpg"
    try:
        photos = [x["file"] for x in bench.ready.values() if x and x["still"]]
        if photos:
            src, face = pick_source(photos)
        else:
            run(["ffmpeg", "-y", "-ss", "0.6", "-i", str(d / "video.mp4"), "-frames:v", "1", str(frame)])
            src, face = frame, None
        badges = {"sports": "খেলার খবর", "entertainment": "এক্সক্লুসিভ", "tech": "টেক", "news": "অবিশ্বাস্য"}
        badge = (ctl.get("thumb_badges") or badges).get(str(script.get("playlist", "")).lower(), "অবিশ্বাস্য") \
            if font == "Noto Sans Bengali" else "TRUE STORY"
        make_thumbnail(run, d, src, script.get("thumbnail_text") or script.get("hook_text") or script.get("title_youtube", ""),
                       font, w, h, badge, ctl.get("channel_name", "Trend Bangla"), thumb, face)
    except Exception as e:
        # never lose a video over a thumbnail: the first second, with the hook on it, also works
        log("render", f"Thumbnail failed ({str(e)[-160:]}), using a frame of the video", "warn")
        run(["ffmpeg", "-y", "-ss", "0.7", "-i", str(video), "-frames:v", "1", "-q:v", "3", str(thumb)])
    run(["ffmpeg", "-y", "-i", str(thumb), "-vf", "scale=360:-2", "-q:v", "5", str(small)])
    return thumb, small
