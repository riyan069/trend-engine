"""Real clips first: find real filmed events, let the AI watch them with sound, then tell what really happens on screen.

The old way wrote a script and then looked for stock clips to put behind it, so the picture never showed the story.
Here the clip IS the story. Sources are only footage we may use: public domain from the agency that filmed it, CC0, and
CC BY / BY-SA with credit. Clips from TV, films, sport broadcasts and other channels are never taken.
"""
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import ai, captions, edit, memory, sound, trends
from .edit import run
from .images import FREE_LICENCE, POLITICAL, _plain
from .util import WORK, log, use
from .video import CLIP_UA, SIZES, _esc, _pick_file, _thumbs, check_video, crop_position, join_audio
from .voice import duration, make_voice

API = "https://commons.wikimedia.org/w/api.php"
# Wikimedia collections of real events. Reading a collection is light for their servers; searching often fails ("too busy").
COLLECTIONS = {
    "tornado": ["Videos of tornadoes"], "volcano": ["Videos of volcanic eruptions"], "earthquake": ["Videos of earthquakes"],
    "tsunami": ["Videos of tsunamis"], "flood": ["Videos of floods"], "lightning": ["Videos of lightning"],
    "explosion": ["Videos of explosions"], "wildfire": ["Videos of wildfires"], "avalanche": ["Videos of avalanches"],
    "rocket": ["Videos of rocket launches"], "robot": ["Videos of robots"], "whale": ["Videos of whales"],
}
# "Public domain" is only believed when the maker is a body whose films really are free
AGENCY = re.compile(r"nasa|noaa|national weather service|\bnws\b|usgs|geological survey|coast guard|u\.?s\.? (navy|air force|army)|dvids|"
                    r"national park|fish and wildlife|forest service|department of|\bcira\b|chemical safety|ntsb|fema|"
                    r"own work|fire department", re.I)
BORING = re.compile(r"satellite|\(cira|nolabels|radar|simulation|animation|render|interview|lecture|presentation|tutorial|conference|"
                    r"podcast|speech|briefing|news ?conference|\bSDO \d|webinar|documentary|flyover map|trailer|ring (camera|video)", re.I)
MAX_SECONDS, PROXY_SECONDS = 420, 75


# ---------- finding ----------
def _ask(params):
    for wait in (0, 8, 20):
        time.sleep(wait + 1.5)
        try:
            r = requests.get(API, headers=CLIP_UA, timeout=40, params={"action": "query", "format": "json", **params})
            use("commons_calls")
            j = r.json() if r.status_code == 200 else {}
            if "query" in j:
                return j["query"].get("pages", {})
            if j and "error" not in j:
                return {}
        except Exception:
            pass
    return {}


INFO = {"prop": "videoinfo", "viprop": "url|size|mime|extmetadata|derivatives|timestamp", "viurlwidth": 320}


def usable(title, desc, lic, maker, seconds):
    """May we show it, and could it be interesting? -> "" or the reason to skip it"""
    if not FREE_LICENCE.search(lic):
        return "licence"
    if re.match(r"public domain|pd", lic, re.I) and not AGENCY.search(f"{maker} {desc}"):
        return "not sure it is really free"
    if POLITICAL.search(title + " " + desc):
        return "politics"
    if BORING.search(title):
        return "not a real event"
    if not 4 <= seconds <= MAX_SECONDS:
        return "length"
    return ""


def _clips(pages):
    out = []
    for p in pages.values():
        vi = (p.get("videoinfo") or [{}])[0]
        meta = vi.get("extmetadata", {})

        def val(k):
            return _plain((meta.get(k) or {}).get("value", ""))
        title, desc = re.sub(r"\.\w{3,4}$", "", p.get("title", "")[5:]), val("ImageDescription")[:500]
        maker = val("Artist")[:80] or "unknown"
        if usable(title, desc, val("LicenseShortName"), f"{maker} {val('Credit')}", float(vi.get("duration") or 0)):
            continue
        ders = [(x.get("src"), x.get("width"), x.get("height"), 0) for x in vi.get("derivatives", [])
                if re.search("webm|mp4", x.get("type") or "")]
        f = _pick_file([x for x in ders if (x[2] or 0) <= 1100], "long") or (vi.get("url"), vi.get("width"), vi.get("height"))
        if not f[0] or min(f[1] or 0, f[2] or 0) < 400:
            continue
        out.append({"id": f"wc{p['pageid']}", "type": "clip", "title": title, "about": f"{title} | {desc}"[:260], "desc": desc,
                    "when": val("DateTimeOriginal")[:40], "url": f[0], "width": f[1], "height": f[2],
                    "seconds": float(vi["duration"]), "source": "Wikimedia Commons", "thumb": vi.get("thumburl"),
                    "credit": f"Video: {title} by {maker}, {val('LicenseShortName')} (Wikimedia Commons)"})
    return out


def collection(name):
    return _clips(_ask({"generator": "categorymembers", "gcmtitle": f"Category:{name}", "gcmtype": "file", "gcmsort": "timestamp",
                        "gcmdir": "desc", "gcmlimit": 50, **INFO}))


def search(words):
    return _clips(_ask({"generator": "search", "gsrsearch": f"filetype:video {words}", "gsrnamespace": 6, "gsrlimit": 25, **INFO}))


def nasa(words):
    """NASA's own films: public domain, often 4K, many from this year."""
    try:
        r = requests.get("https://images-api.nasa.gov/search", timeout=40, headers=CLIP_UA,
                         params={"q": words, "media_type": "video", "year_start": time.gmtime().tm_year - 1, "page_size": 40})
        items = r.json()["collection"]["items"]
    except Exception as e:
        log("footage", f"NASA search failed: {type(e).__name__}", "warn")
        return []
    out = []
    for it in items:
        d = it["data"][0]
        if BORING.search(d["title"]) or POLITICAL.search(d["title"]):
            continue
        out.append({"id": f"na{d['nasa_id']}", "type": "clip", "title": d["title"], "desc": _plain(d.get("description", ""))[:500],
                    "about": f"{d['title']} | {_plain(d.get('description', ''))}"[:260], "when": d.get("date_created", "")[:10],
                    "listing": it["href"], "seconds": 0, "width": 1280, "height": 720, "source": "NASA",
                    "thumb": next((x["href"] for x in it.get("links", []) if x.get("render") == "image"), None),
                    "credit": f"Video: {d['title']} (NASA)"})
    return out


def subjects(ctl, done):
    """What are people talking about today that real, free footage can show?"""
    rising = [{"search": t["title"], "news": t["news"]} for t in trends.google_trends(ctl["region"])[:20]]
    news = [n["title"] for q in ("viral video amazing", "volcano OR tornado OR earthquake OR flood", "robot OR rocket OR space",
                                 "animal rescue OR wildlife")
            for n in trends.google_news(q, "US", limit=8, days=4, quiet=True)]
    prompt = f"""You choose today's subject for a Bangla YouTube Shorts channel that shows REAL filmed moments with a storyteller's voice.
Trending searches in Bangladesh: {json.dumps(rising, ensure_ascii=False)}
World news of the last days: {json.dumps(news, ensure_ascii=False)}
Already shown lately: {done[-20:] or 'nothing'}

We can only use free footage: nature's power, space, machines, robots, animals, rescues, street life, engineering, science.
We can NOT use sport broadcasts, films, music videos, TV or other people's viral clips, so do not choose those.

{ai.RULES}

Pick 3 subjects that are in the news now or that people always stop for, and for which spectacular real clips surely exist.
"collections": zero to two of {list(COLLECTIONS)}. "search": 1-2 plain English words to search a free video archive (one main thing, e.g. "tornado").
"nasa": 1-3 words when it is about space, else empty.
Return JSON: {{"subjects": [{{"subject": "...", "why_now": "the news item or trend it connects to, or 'always popular'",
"collections": [], "search": "", "nasa": ""}}]}}, best first."""
    return ((ai.gemini(prompt, ctl.get("gemini_model"), step="subject") or {}).get("subjects") or [])[:3]


def gather(subject, shown):
    found = []
    for c in (subject.get("collections") or [])[:2]:
        for name in COLLECTIONS.get(c, []):
            found += collection(name)
    if subject.get("nasa"):
        found += nasa(subject["nasa"])
    if subject.get("search"):
        found += search(subject["search"])
    found = [x for x in {x["id"]: x for x in found}.values() if x["id"] not in shown]
    log("footage", f"{subject['subject']}: {len(found)} real clips we may use and have not shown",
        sources={s: sum(x["source"] == s for x in found) for s in {x["source"] for x in found}})
    return found


# ---------- watching ----------
def shortlist(ctl, subject, clips, most=8):
    clips = sorted(clips, key=lambda _: random.random())[:45]
    pictures = _thumbs(clips)
    clips = [c for c in clips if c["id"] in pictures]
    if not clips:
        return []
    prompt = f"""You pick real clips for a viral video about "{subject}". One frame and the description of each clip follow.
Choose up to {most} that most likely contain a jaw-dropping, clearly visible moment, best first. Prefer action close to the camera, daylight,
real people's or security cameras catching something unbelievable, and different events. Skip fog, darkness, maps, talking heads, computer
graphics, dead or badly hurt people, and anything political or military.
{json.dumps({c['id']: c['about'] for c in clips}, ensure_ascii=False)}
Return JSON: {{"ids": ["..."]}}"""
    res = ai.gemini(prompt, ctl.get("gemini_model"), step="shortlist", images=[(f"[{k}]", v) for k, v in pictures.items()], temperature=0.3)
    by = {c["id"]: c for c in clips}
    return [by[i] for i in dict.fromkeys(str(x).strip("[]") for x in (res or {}).get("ids", [])) if i in by][:most]


def _download(clip, d, n):
    if clip.get("listing"):                        # NASA lists its files in a small json
        files = requests.get(clip["listing"].replace(" ", "%20"), timeout=30, headers=CLIP_UA).json()
        url = next((u for size in ("~large.mp4", "~medium.mp4", "~orig.mp4", "~mobile.mp4") for u in files if u.endswith(size)
                    and int(requests.head(u.replace("http:", "https:").replace(" ", "%20"), timeout=20).headers.get("content-length", 9e9)) < 120e6), None)
        if not url:
            raise RuntimeError("no file of a sensible size")
        clip["url"] = url.replace("http:", "https:").replace(" ", "%20")
    f = d / f"real{n:02d}.bin"
    for wait in (1, 10, 25):
        time.sleep(wait)
        r = requests.get(clip["url"], stream=True, timeout=90, headers=CLIP_UA)
        if r.status_code != 429:
            break
    r.raise_for_status()
    size = 0
    with open(f, "wb") as out:
        for chunk in r.iter_content(1 << 20):
            size += len(chunk)
            if size > 130e6:
                raise RuntimeError("file is too big")
            out.write(chunk)
    w, h, secs = edit.probe(f)
    has_sound = "audio" in run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(f)])
    clip.update(file=f, w=w, h=h, secs=secs, has_sound=has_sound)
    small = d / f"look{n:02d}.mp4"                 # a tiny copy for the AI to watch
    run(["ffmpeg", "-y", "-t", str(PROXY_SECONDS), "-i", str(f), "-vf", "scale=-2:270,fps=10", "-c:v", "libx264", "-preset", "veryfast", "-crf", "31",
         "-pix_fmt", "yuv420p", "-ac", "1", "-b:a", "32k", "-movflags", "+faststart", str(small)])
    clip["small"] = small
    return clip


def fetch(clips, d):
    out = []
    for n, c in enumerate(clips):
        try:
            out.append(_download(c, d, n))
        except Exception as e:
            log("footage", f"Could not get \"{c['title'][:60]}\": {str(e)[-120:]}", "warn")
    return out


def watch(ctl, subject, clips):
    """The AI watches every clip from start to end, with sound, and notes the exact seconds worth showing."""
    prompt = f"""Watch every clip completely, with sound. They may be used in a viral Bangla video about "{subject}".
For each clip say honestly what is REALLY visible and when. Times are seconds from the start of that clip.
{json.dumps({c['id']: {'archive description': c['about'], 'filmed': c['when'], 'seconds': round(min(c['secs'], PROXY_SECONDS), 1)} for c in clips}, ensure_ascii=False)}

Return JSON: {{"clips": [{{"id": "...", "what_happens": "2-3 exact sentences: what is seen, in which order",
"moments": [{{"start": s, "end": s, "what": "what is seen", "wow": 0-10, "focus_x": 0.0-1.0 (where the action is, 0 = left edge, 1 = right edge),
 "spread": true when the action fills the whole width}}]   (1-4 moments, the best first, each at least 1.5 seconds),
"wow": 0-10 (would a bored teenager stop scrolling? be strict, 7 is rare), "clear": 0-10 (picture sharp and bright enough on a phone),
"sound": "natural" | "speech" | "music" | "silent", "bars_or_big_logo": true/false, "computer_made": true/false,
"death_or_gore": true/false, "political_or_military": true/false}}]}}"""
    res = ai.gemini(prompt, ctl.get("gemini_model"), step="watch", temperature=0.2,
                    images=[(f"[{c['id']}]", c["small"].read_bytes(), "video/mp4") for c in clips])
    notes = {str(x.get("id", "")).strip("[]"): x for x in (res or {}).get("clips", []) if isinstance(x, dict)}
    good = []
    for c in clips:
        n = notes.get(c["id"])
        bad = not n or n.get("death_or_gore") or n.get("political_or_military") or n.get("computer_made") or n.get("bars_or_big_logo")
        moments = [m for m in (n or {}).get("moments", []) if isinstance(m, dict) and _number(m.get("start")) is not None
                   and 0 <= _number(m["start"]) < c["secs"] - 1]
        if bad or not moments or (_number(n.get("wow")) or 0) < 5 or (_number(n.get("clear")) or 0) < 5:
            continue
        good.append({**c, "notes": {**n, "moments": moments}})
    good.sort(key=lambda c: -(_number(c["notes"]["wow"]) + 0.4 * _number(c["notes"]["clear"])))
    log("footage", f"Watched {len(clips)} clips, {len(good)} are worth showing",
        verdicts=[f"{c['title'][:50]}: wow {notes.get(c['id'], {}).get('wow')}, clear {notes.get(c['id'], {}).get('clear')}" for c in clips])
    return good


def _number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ---------- telling ----------
SCENE = """{"clip": "id", "start": second in that clip where this shot begins, "speed": 1 or 0.5 (slow motion, only for the biggest moment),
 "narration": "one short spoken Bangla sentence, 5-14 words, about what is visible at that second",
 "hold": 0 to 2 (seconds AFTER the sentence where the voice is silent and people only see and hear the real moment; use it 2 or 3 times),
 "replay": true only when the same moment is shown again, "focus_x": 0.0-1.0, "whole": true if the full width must be seen,
 "on_screen": "place, year or key number in 1-3 Bangla words, or empty", "beat": "hook" | "build" | "twist" | "end"}"""


def write(ctl, subject, clips, facts, learn=""):
    notes = {c["id"]: {"archive": c["about"], "filmed": c["when"], "seconds": round(c["secs"], 1), "what_happens": c["notes"].get("what_happens"),
                       "moments": c["notes"]["moments"], "sound": c["notes"].get("sound")} for c in clips}
    base = f"""You are the storyteller of a Bangla YouTube Shorts channel. You show REAL footage and make people feel they are standing there.
SUBJECT: {subject['subject']} (why now: {subject.get('why_now', '')})

THE FOOTAGE (you or a colleague watched it; this is all that can be shown):
{json.dumps(notes, ensure_ascii=False)}

OTHER FACTS (news, use only when it is surely about the same event):
{facts or 'none'}

{ai.RULES}
{learn}
HOW TO BUILD IT
- Either ONE amazing clip told from beginning to end, or 3 to 5 clips of the same kind that get wilder and wilder. Choose what is stronger.
- 7 to 10 scenes, 60 to 85 spoken words, 28 to 42 seconds in total.
- Scene 1 opens ON the wildest second of the footage and is cut off before we see how it ends. Its sentence has at most 8 words.
- Every sentence is about what the eye sees in that very shot and tells the viewer where to look ("ডান দিকের গাড়িটা দেখুন"), then adds the
  thing the eye cannot know: how fast, how heavy, what happened one second later.
- NEVER claim anything that is not in the notes or facts: no invented deaths, names, places or numbers. Say the place and year when known.
  If the clip is old, never present it as new.
- Speak like an excited friend in Dhaka, everyday words, no newspaper Bangla, no greetings, no "like and subscribe".
- Foreign names in Bangla script, numbers in Bangla words. The last sentence leads back into the first, so the video loops.
"""
    form = f"""Return JSON: {{"mood": "one of tense, hype, wonder, fun, emotion", "title_youtube": "under 55 characters, Bangla, the concrete event, keeps the ending secret",
"title_english": "...", "hook_text": "2-4 Bangla words for the first second", "thumbnail_text": "2-4 Bangla words",
"description_body": "4-5 Bangla lines with the facts", "comment": "one easy question for the first comment",
"tags": ["12-18 tags"], "hashtags": ["#..", "#..", "#shorts"], "playlist": "news", "category_id": "28",
"scenes": [{SCENE}]}}"""
    script = ai.gemini(base + form, ctl.get("gemini_model"), step="script", temperature=0.9)
    for _ in range(2):
        issues = check(script, clips)
        prompt = f"""{base}
A colleague wrote this draft:
{json.dumps(script, ensure_ascii=False)}
Automatic checks: {json.dumps(issues, ensure_ascii=False) if issues else 'nothing found'}
You are the toughest editor of the studio. Compare every sentence with the footage notes: remove everything that is not visible or not
supported. Replace dull, general or translated-sounding sentences. Make scene 1 impossible to swipe away. Fix all the checks.
{form}"""
        better = ai.gemini(prompt, ctl.get("gemini_model"), step="editor", temperature=0.6)
        if isinstance(better, dict) and better.get("scenes") and len(check(better, clips)) <= len(issues):
            script = {**(script if isinstance(script, dict) else {}), **better}
        if not check(script, clips):
            break
    left = check(script, clips)
    if left:
        log("script", "Still not perfect: " + "; ".join(left), "warn")
    ids = {c["id"] for c in clips}
    script["scenes"] = [s for s in script.get("scenes", []) if s.get("clip") in ids and (s.get("narration") or "").strip()]
    if len(script["scenes"]) < 4:
        raise RuntimeError("The script does not use the footage")
    return script


def check(script, clips):
    if not isinstance(script, dict) or not script.get("scenes"):
        return ["there are no scenes"]
    by, out, sc = {c["id"]: c for c in clips}, [], script["scenes"]
    words = sum(len((s.get("narration") or "").split()) for s in sc)
    if not 6 <= len(sc) <= 11:
        out.append(f"{len(sc)} scenes: use 7 to 10")
    if not 50 <= words <= 92:
        out.append(f"{words} words: use 60 to 85")
    if len((sc[0].get("narration") or "").split()) > 10:
        out.append("the first sentence is too long")
    seen = {}
    for i, s in enumerate(sc, 1):
        c, t = by.get(s.get("clip")), _number(s.get("start"))
        if not c:
            out.append(f"scene {i}: clip id {s.get('clip')} does not exist")
        elif t is None or not 0 <= t <= c["secs"] - 1:
            out.append(f"scene {i}: start must be between 0 and {c['secs'] - 1:.0f}")
        elif not s.get("replay") and i > 2 and any(abs(t - u) < 1 for u in seen.get(s["clip"], [])):
            out.append(f"scene {i} shows the same second as an earlier scene")
        if c and t is not None:
            seen.setdefault(s["clip"], []).append(t)
    if ai_latin := re.findall(r"[A-Za-z]{2,}", " ".join(s.get("narration") or "" for s in sc)):
        out.append("write in Bangla script: " + ", ".join(sorted(set(ai_latin))[:6]))
    return out


# ---------- cutting ----------
def plan_shot(clip, start, speed, length):
    """Which part of the clip fills `length` seconds. Short clips are slowed down rather than looped. -> (start, speed)"""
    room = clip["secs"] - 0.08
    speed = min(1.0, max(0.4, speed))
    if length * speed > room:
        speed = max(0.25, room / length)
    return max(0.0, min(start, room - length * speed)), speed


def shot(clip, start, speed, frames, focus, whole, close, out, kind="short"):
    """One moving picture. `whole`: the clip's full height of action in a big square on a dark blurred copy of itself."""
    w, h = SIZES[kind]
    length = frames / 30
    z = f"({1.16 if close else 1.0}+0.05*t/{length:.3f})"
    ratio = clip["w"] / clip["h"]
    head = f"setpts=(PTS-STARTPTS)/{speed:.4f},fps=30,tpad=stop_mode=clone:stop_duration=2"
    if speed < 0.75:
        head = f"setpts=(PTS-STARTPTS)/{speed:.4f},minterpolate=fps=30:mi_mode=blend,tpad=stop_mode=clone:stop_duration=2"
    tail = f"{edit.LOOK},setsar=1,format=yuv420p"
    if kind == "long" and ratio < 1.2:                 # a phone clip in a wide video: all of it, on a blurred copy
        vf = (f"[0:v]{head},split[a][b];[a]scale={w // 6}:-2,crop={w // 6}:{h // 6},boxblur=8:2,scale={w}:{h},eq=brightness=-0.22[bg];"
              f"[b]scale=-2:{h}[fg];[bg][fg]overlay=(W-w)/2:0,{tail}[v]")
    elif kind == "short" and whole and ratio > 1:
        size = 1240                                  # taller than a square: the action stays big on a phone
        seen = min(1.0, (w / size) / ratio)
        x = crop_position(focus, seen)
        vf = (f"[0:v]{head},split[a][b];[a]scale=-2:{h // 6},crop={w // 6}:{h // 6},boxblur=8:2,scale={w}:{h},eq=brightness=-0.22[bg];"
              f"[b]crop=w='min(iw,ih*{w}/{size})':h=ih:x='(iw-ow)*{x:.3f}':y=0,scale=w='2*trunc({w}*{z}/2)':h='2*trunc({size}*{z}/2)':eval=frame:flags=bicubic,"
              f"crop={w}:{size}:(iw-ow)/2:(ih-oh)/2[fg];[bg][fg]overlay=0:{(h - size) // 2 - 60},{tail}[v]")
    else:
        x = crop_position(focus, min(1.0, (w / h) / ratio))
        vf = (f"[0:v]{head},crop=w='min(iw,ih*{w}/{h})':h='min(ih,iw*{h}/{w})':x='(iw-ow)*{x:.3f}':y='(ih-oh)*0.45',"
              f"scale=w='2*trunc({w}*{z}/2)':h='2*trunc({h}*{z}/2)':eval=frame:flags=bicubic,crop={w}:{h}:(iw-ow)/2:(ih-oh)/2,{tail}[v]")
    run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{length * speed + 0.2:.3f}", "-i", str(clip["file"]), "-filter_complex", vf, "-map", "[v]",
         "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-r", "30", "-video_track_timescale", "15360", str(out)])
    if abs(edit.probe(out)[2] - length) > 0.12:
        raise RuntimeError(f"a shot of \"{clip['title'][:40]}\" has the wrong length")


def natural(clip, start, speed, length, out):
    """The clip's own sound for this shot. Music and speech are left out: music can belong to somebody else."""
    if clip["has_sound"] and clip["notes"].get("sound") == "natural":
        slow = f"atempo={max(0.5, speed):.3f}," if speed < 0.99 else ""
        run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{length * speed:.3f}", "-i", str(clip["file"]), "-vn", "-af",
             f"{slow}aresample=44100,dynaudnorm=f=200:g=11:m=12,afade=t=in:d=0.04,apad,atrim=0:{length:.3f},afade=t=out:st={max(0, length - .08):.3f}:d=0.08",
             "-ac", "1", "-c:a", "pcm_s16le", str(out)])
    else:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", f"{length:.3f}", "-c:a", "pcm_s16le", str(out)])
    return out


def make(vid_id, script, clips, ctl, kind="short"):
    """-> {"file", "seconds", "credits", "shown", "voice", "mood", "chapters"}"""
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    by = {c["id"]: c for c in clips}
    scenes = script["scenes"]
    mood = script.get("mood") if script.get("mood") in sound.MOODS else "tense"
    files, voice = make_voice([s["narration"].strip() for s in scenes], ctl, d, mood, vid_id)
    at, words, rows = 0.0, [], []
    for s, f in zip(scenes, files):
        said = duration(f)
        hold = min(2.0, max(0.0, _number(s.get("hold")) or 0.0))
        frames = max(20, round((at + said + hold) * 30) - round(at * 30))
        rows.append({"s": s, "at": at, "said": said, "len": frames / 30, "frames": frames})
        words += [{**x, "start": x["start"] + at, "end": x["end"] + at} for x in captions.align(s["narration"].strip(), said, captions.silences(f))]
        at += frames / 30
    total = at
    jobs, videos, own, spoken = [], [], [], []
    with ThreadPoolExecutor(3) as pool:
        for i, (r, f) in enumerate(zip(rows, files)):
            s, clip = r["s"], by[r["s"]["clip"]]
            start, speed = plan_shot(clip, _number(s.get("start")) or 0, _number(s.get("speed")) or 1, r["len"])
            focus = min(1.0, max(0.0, _number(s.get("focus_x")) if _number(s.get("focus_x")) is not None else 0.5))
            half = r["frames"] // 2 if r["len"] > 3.2 else r["frames"]          # a long shot jumps closer halfway: never still
            for k, (skip, n) in enumerate([(0, half), (half, r["frames"] - half)]):
                if n > 0:
                    out = d / f"r{i:02d}_{k}.mp4"
                    videos.append(out)
                    jobs.append(pool.submit(shot, clip, start + skip / 30 * speed, speed, n, focus, bool(s.get("whole")), k == 1, out, kind))
            own.append(natural(clip, start, speed, r["len"], d / f"own{i:02d}.wav"))
            full = d / f"say{i:02d}.wav"
            run(["ffmpeg", "-y", "-i", str(f), "-af", f"aresample=44100,apad,atrim=0:{r['len']:.4f}", "-ac", "1", "-c:a", "pcm_s16le", str(full)])
            spoken.append(full)
        for j in jobs:
            j.result()
    (d / "v.txt").write_text("".join(f"file '{p.name}'\n" for p in videos))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "v.txt"), "-c", "copy", str(d / "video.mp4")])
    join_audio(spoken, d / "voice.wav")
    join_audio(own, d / "own.wav")
    events, facts = [(0.0, "impact", .8)], []
    for prev, r in zip([None, *rows], rows):
        s = r["s"]
        if prev and s.get("beat") == "twist":
            events += [(r["at"], "riser", .5), (r["at"], "impact", .8)]
        elif prev and s["clip"] != prev["s"]["clip"]:
            events.append((r["at"], "whoosh", .45))
        label = "আবার দেখুন" if s.get("replay") else (s.get("on_screen") or "").strip()
        if label:
            facts.append((r["at"] + .1, r["at"] + min(r["len"], 2.8), label))
    sound.save_wav(d / "music.wav", sound.music(total + .1, mood, vid_id))
    sound.save_wav(d / "fx.wav", sound.effects(total + .1, events, vid_id))
    has_own = any(by[r["s"]["clip"]]["notes"].get("sound") == "natural" and by[r["s"]["clip"]]["has_sound"] for r in rows)
    edit.mix(d / "voice.wav", d / "music.wav", d / "fx.wav", d / "audio.m4a", .20 if has_own else .30, own=d / "own.wav")
    font = "Noto Sans Bengali"
    captions.write(d / "subs.ass", kind, font, words, total, script.get("hook_text", ""), facts, None)
    out = d / f"{vid_id}.mp4"
    fonts = f":fontsdir={_esc(ctl['fonts_dir'])}" if ctl.get("fonts_dir") else ""
    run(["ffmpeg", "-y", "-i", str(d / "video.mp4"), "-i", str(d / "audio.m4a"), "-filter_complex", f"[0:v]ass={_esc(d / 'subs.ass')}{fonts}[v]",
         "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p",
         "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(out)])
    check_video(out, total)
    used = list(dict.fromkeys(s["clip"] for s in scenes))
    log("render", f"Real-clip video: {total:.0f} seconds, {len(used)} real clips, {len(videos)} shots")
    return {"file": out, "seconds": round(total, 1), "shown": used, "credits": [by[i]["credit"] for i in used], "voice": voice, "mood": mood,
            "chapters": [(round(r["at"]), r["s"]["chapter"]) for r in rows if r["s"].get("chapter")]}


def story(ctl, vid_id, done=(), learn=""):
    """Try today's subjects until one has footage worth stopping for. -> (subject, script, watched clips)"""
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    shown = memory.recent()
    for subject in subjects(ctl, list(done)):
        clips = gather(subject, shown)
        if len(clips) < 3:
            continue
        good = watch(ctl, subject["subject"], fetch(shortlist(ctl, subject["subject"], clips), d))
        best = _number(good[0]["notes"]["wow"]) if good else 0
        if not good or (len(good) < 3 and best < 7):
            log("footage", f"{subject['subject']}: the clips are not exciting enough, trying the next subject")
            continue
        facts = ai.research(ctl, good[0]["title"], subject["subject"], lambda q, region: trends.google_news(q, "US", limit=8, days=14))
        return subject, write(ctl, subject, good[:6], facts, learn), good[:6]
    raise RuntimeError("No subject today has real footage good enough")


# ---------- the countdown: 8 real moments in one long video ----------
# Research of 27 December 2026 (docs/GROWTH.md): the Bangla real-footage videos with millions of views are mostly 7-12 minute countdowns.
THEMES = {
    "প্রকৃতির ভয়ংকর মুহূর্ত, ক্যামেরায় ধরা পড়া": (["tornado", "volcano", "tsunami", "lightning", "flood"], ["avalanche", "landslide"], ""),
    "মাটি যখন কেঁপে ওঠে: ক্যামেরায় ধরা ভূমিকম্প ও সুনামি": (["earthquake", "tsunami"], ["earthquake CCTV"], ""),
    "কয়েক সেকেন্ডে সব শেষ: বিস্ফোরণ ও ধ্বংস": (["explosion", "volcano"], ["building demolition", "bridge collapse"], ""),
    "পৃথিবীর সবচেয়ে অদ্ভুত মেশিন ও রোবট": (["robot", "rocket"], ["robot combat", "giant machine"], "robot"),
    "মহাকাশের অবিশ্বাস্য আসল ভিডিও": (["rocket"], [], "launch astronaut"),
    "বন্য প্রাণীর অবিশ্বাস্য মুহূর্ত": (["whale"], ["elephant", "crocodile", "bear", "shark"], ""),
}
PART = """{"clip": "id", "start": s, "speed": 1 or 0.5, "narration": "one or two spoken Bangla sentences, 8-20 words", "hold": 0-2.5,
 "replay": true/false, "focus_x": 0.0-1.0, "on_screen": "1-4 Bangla words or empty", "beat": "hook" | "build" | "twist" | "end"}"""


def background(clip):
    """What an encyclopedia knows about the event, so the storyteller has true details."""
    words = re.sub(r"[^A-Za-z0-9 ]+", " ", clip["title"])[:120]
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=CLIP_UA, timeout=30, params={
            "action": "query", "format": "json", "generator": "search", "gsrsearch": words, "gsrlimit": 2, "prop": "extracts",
            "exintro": 1, "explaintext": 1, "exlimit": 2})
        return [f"{p['title']}: {p.get('extract', '')[:900]}" for p in r.json().get("query", {}).get("pages", {}).values()]
    except Exception:
        return []


def best_clips(ctl, theme, d, items):
    collections, words, space = THEMES[theme]
    shown, found = memory.recent(), []
    for c in collections:
        for name in COLLECTIONS[c]:
            found += collection(name)
    for w in words:
        found += search(w)
    if space:
        found += nasa(space)
    found = [x for x in {x["id"]: x for x in found}.values() if x["id"] not in shown]
    random.shuffle(found)
    log("footage", f"{theme}: {len(found)} real clips we may use")
    picked = []
    for a in range(0, min(len(found), 90), 45):
        picked += shortlist(ctl, theme, found[a:a + 45], items)
    files, good = fetch(picked, d), []
    for a in range(0, len(files), 6):                 # a few at a time, so the AI really watches each one
        good += watch(ctl, theme, files[a:a + 6])
    good.sort(key=lambda c: -_number(c["notes"]["wow"]))
    return good[:items]


def countdown(ctl, vid_id, theme=None, done=(), items=8):
    """-> (theme, script, clips): the clips in rising order, the wildest last, with a taste of it in the first seconds."""
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    left = [t for t in THEMES if t not in done] or list(THEMES)
    for theme in [theme] if theme else random.sample(left, min(2, len(left))):
        clips = best_clips(ctl, theme, d, items)
        if len(clips) >= min(5, items):
            break
        log("footage", f"{theme}: only {len(clips)} good clips, trying another theme", "warn")
    else:
        raise RuntimeError("Not enough good real clips for a countdown")
    clips = clips[::-1]
    notes = [{"id": c["id"], "number": len(clips) - i, "archive": c["about"], "filmed": c["when"], "seconds": round(c["secs"], 1),
              "what_happens": c["notes"].get("what_happens"), "moments": c["notes"]["moments"], "encyclopedia (may be about something else)": background(c)}
             for i, c in enumerate(clips)]
    rules = f"""You are the storyteller of a hit Bangla YouTube channel that counts down REAL filmed moments. Theme: {theme}.
{ai.RULES}
- Say only what the notes, the archive text or a clearly matching encyclopedia text support. No invented deaths, names, places or numbers.
- Say where and when it was filmed when known. Never present an old clip as new.
- Every sentence belongs to what the eye sees at that second: tell people where to look, then what the eye cannot know.
- Everyday Dhaka Bangla, excited friend, no newspaper words, no greetings, no "subscribe". Foreign names in Bangla script, numbers in words.
"""
    scenes, last = [], ""
    for a in range(0, len(clips), 2):
        pair = notes[a:a + 2]
        extra = (f"Before the first one, write 3 opening scenes using clip {clips[-1]['id']} (number one): show its wildest second, stop before the ending, "
                 "and promise that it comes last.\n" if a == 0 else "") + ("Finish with one closing sentence that leaves people amazed.\n" if a + 2 >= len(clips) else "")
        prompt = f"""{rules}
Write this part of the countdown: {json.dumps(pair, ensure_ascii=False)}
{extra}For EACH clip: 7 to 9 scenes, 90 to 120 words. Build it like a small story: a calm or strange start, a question, the moment itself with "hold" so people
hear and see it, a slow-motion replay with a detail nobody noticed, then the surprising fact. Say its number aloud at the start. End each clip with one
line that makes people wait for the next. Previous part ended with: "{last}"
Return JSON: {{"parts": [{{"clip": "id", "name": "2-5 Bangla words for the chapter", "scenes": [{PART}]}}], "opening": [{PART}]}}"""
        res = ai.gemini(prompt, ctl.get("gemini_model"), step="script", temperature=0.9) or {}
        ok = {c["id"]: c for c in clips}
        parts = [p for p in res.get("parts", []) if isinstance(p, dict) and p.get("scenes")]
        blocks = ([{"name": "শুরু", "scenes": res.get("opening") or []}] if a == 0 else []) + parts
        for b in blocks:
            kept = [x for x in b["scenes"] if x.get("clip", b.get("clip")) in ok and (x.get("narration") or "").strip()]
            for i, x in enumerate(kept):
                x["clip"] = x.get("clip", b.get("clip"))
                if i == 0:
                    x["chapter"] = b.get("name", "")
            scenes += kept
        last = scenes[-1]["narration"] if scenes else ""
    if len({x["clip"] for x in scenes}) < min(4, items):
        raise RuntimeError("The countdown script does not use the footage")
    text = [x["narration"] for x in scenes]
    check_prompt = f"""{rules}
Footage notes: {json.dumps(notes, ensure_ascii=False)}
Narration, numbered: {json.dumps(dict(enumerate(text)), ensure_ascii=False)}
You are the fact checker and Bangla editor. Correct every line that the notes do not support, sounds translated, or repeats an earlier line. Keep the length.
Also write the packaging. Return JSON: {{"fixes": {{"line number": "new line"}}, "title_youtube": "Bangla, under 70 characters, curiosity without lying",
"title_english": "...", "hook_text": "2-4 Bangla words", "thumbnail_text": "2-4 Bangla words", "description_body": "5-6 Bangla lines",
"comment": "one easy question", "tags": ["15 tags"], "hashtags": ["#..", "#.."], "playlist": "news", "category_id": "28", "mood": "tense or wonder"}}"""
    pack = ai.gemini(check_prompt, ctl.get("gemini_model"), step="editor", temperature=0.4) or {}
    fixes = pack.pop("fixes", None) or {}
    for k, v in fixes.items():
        if str(k).isdigit() and int(k) < len(scenes) and isinstance(v, str) and v.strip():
            scenes[int(k)]["narration"] = v.strip()
    log("script", f"Countdown written: {len(clips)} moments, {sum(len(x['narration'].split()) for x in scenes)} words, {len(fixes)} lines corrected")
    return theme, {**pack, "scenes": scenes}, clips
