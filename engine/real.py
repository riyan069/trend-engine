"""Real clips first: find real filmed events, let the AI watch them with sound, then tell what really happens on screen.

The old way wrote a script and then looked for stock clips to put behind it, so the picture never showed the story.
Here the clip IS the story. Sources are only footage we may use: public domain from the agency that filmed it, CC0, and
CC BY / BY-SA with credit. Clips from TV, films, sport broadcasts and other channels are never taken.
"""
import json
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
                    r"podcast|speech|briefing|news ?conference|\bSDO \d|webinar|documentary|flyover map|trailer|hologlobe|relief|airlift|ring (camera|video)", re.I)
WAR = re.compile(r"missile|warship|air ?strike|attack(s|ed)? (on|near)|centcom|irgc|iskander|kalibr|ukrain|russian|crimea|gaza|israel|hamas|syria|terroris|"
                 r"ordnance|\bbombs?\b|bombing|artillery|\bwar\b|warfare|troops|soldier|combat (mission|footage)|nuclear test|friday prayer|\bdod\b|militant|shelling", re.I)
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
    if WAR.search(title + " " + desc):
        return "war"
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
                    "when": val("DateTimeOriginal")[:40], "url": f[0], "original": vi.get("url"), "width": f[1], "height": f[2],
                    "seconds": float(vi["duration"]), "source": "Wikimedia Commons", "thumb": vi.get("thumburl"),
                    "credit": f"Video: {title} by {maker}, {val('LicenseShortName')} (Wikimedia Commons)"})
    return out


def collection(name, order="desc"):
    return _clips(_ask({"generator": "categorymembers", "gcmtitle": f"Category:{name}", "gcmtype": "file", "gcmsort": "timestamp",
                        "gcmdir": order, "gcmlimit": 50, **INFO}))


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
        if BORING.search(d["title"]) or POLITICAL.search(d["title"]) or WAR.search(d["title"]):
            continue
        out.append({"id": f"na{d['nasa_id']}", "type": "clip", "title": d["title"], "desc": _plain(d.get("description", ""))[:500],
                    "about": f"{d['title']} | {_plain(d.get('description', ''))}"[:260], "when": d.get("date_created", "")[:10],
                    "listing": it["href"], "seconds": 0, "width": 1280, "height": 720, "source": "NASA",
                    "thumb": next((x["href"] for x in it.get("links", []) if x.get("render") == "image"), None),
                    "credit": f"Video: {d['title']} (NASA)"})
    return out


def pool():
    """Every real clip we may use and have not shown: all collections (newest and oldest) and NASA's newest launches."""
    shown, found = memory.recent(), []
    for names in COLLECTIONS.values():
        for name in names:
            found += collection(name) + collection(name, "asc")
    for words in ("caught on camera", "CCTV footage", "demolition", "robot combat", "train Bangladesh", "wild animal"):
        found += search(words)
    found += nasa("launch slow motion")
    found = [x for x in {x["id"]: x for x in found}.values() if x["id"] not in shown]
    log("footage", f"Hunting through {len(found)} real clips we may use and have not shown",
        sources={k: sum(x["source"] == k for x in found) for k in {x["source"] for x in found}})
    return found


def hunt(ctl, clips, done=()):
    """Read all titles and keep the events people would send to a friend. -> [clips], best first"""
    rising = [t["title"] for t in trends.google_trends(ctl["region"])[:15]]
    news = [n["title"] for q in ("earthquake OR tornado OR volcano OR flood", "rocket OR robot OR space", "wildlife OR rescue")
            for n in trends.google_news(q, "US", limit=7, days=4, quiet=True)]
    listing = [f"{i}: {c['title'][:90]} | {c['desc'][:110]} | {c['when'][:12]} | {c['seconds']:.0f}s" for i, c in enumerate(clips)]
    prompt = f"""You find real clips that go viral as Bangla YouTube Shorts. Below are {len(clips)} free clips from archives (title | text | date | length).
In the news now: {json.dumps(news, ensure_ascii=False)}
Trending in Bangladesh: {json.dumps(rising, ensure_ascii=False)}
Our last Shorts were about: {list(done)[-12:] or 'nothing'} (choose clearly different kinds of events)

Choose the 24 clips most likely to show ONE unbelievable moment that needs no explanation: something huge breaking, falling, exploding, escaping,
fighting or appearing, filmed by a witness, a security camera or close up. Prefer events like those in the news now, events in Asia, and
events many people have heard of. NOT: ceremonies, factory or transport work, aid deliveries, aftermath and ruins, maps, press films, people talking,
wars or attacks, politics. At most 4 clips of the same kind of event.
{chr(10).join(listing)}
Return JSON: {{"numbers": [..]}}, best first."""
    res = ai.gemini(prompt, ctl.get("gemini_model"), step="hunt", temperature=0.4)
    out = [clips[int(n)] for n in (res or {}).get("numbers", []) if str(n).isdigit() and int(n) < len(clips)]
    return list({c["id"]: c for c in out}.values())[:26]


# ---------- watching ----------
def shortlist(ctl, clips, most=10):
    pictures = _thumbs(clips)
    clips = [c for c in clips if c["id"] in pictures]
    if not clips:
        return []
    prompt = f"""You pick real clips for viral Shorts. One frame and the description of each clip follow.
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
    for wait, url in ((2, clip["url"]), (12, clip.get("original") or clip["url"]), (30, clip["url"])):
        time.sleep(wait)
        r = requests.get(url, stream=True, timeout=90, headers=CLIP_UA)
        if r.ok:
            break
    if not r.ok:
        raise RuntimeError(f"the archive answered {r.status_code}")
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


def watch(ctl, clips):
    """The AI watches every clip from start to end, with sound, and notes the exact seconds worth showing."""
    prompt = f"""Watch every clip completely, with sound. They may be used in viral Bangla Shorts.
For each clip say honestly what is REALLY visible and when. Times are seconds from the start of that clip.
{json.dumps({c['id']: {'archive description': c['about'], 'filmed': c['when'], 'seconds': round(min(c['secs'], PROXY_SECONDS), 1)} for c in clips}, ensure_ascii=False)}

Return JSON: {{"clips": [{{"id": "...", "what_happens": "2-3 exact sentences: what is seen, in which order",
"moments": [{{"start": s, "end": s, "what": "what is seen", "wow": 0-10, "focus_x": 0.0-1.0 (where the action is, 0 = left edge, 1 = right edge),
 "spread": true when the action fills the whole width}}]   (1-4 moments, the best first, each at least 1.5 seconds),
"event": "3-6 English words naming the event, the same words for clips of the same event",
"wow": 0-10 (would a bored teenager stop scrolling and send it to a friend? 9 = unbelievable, 7 = strong, 5 = nice but swiped away; be strict), "clear": 0-10 (picture sharp and bright enough on a phone),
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
        if bad or not moments or (_number(n.get("wow")) or 0) < 6 or (_number(n.get("clear")) or 0) < 5:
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


SCENE = """{"clip": "id", "start": second in that clip where this shot begins, "speed": 1 or 0.5 (slow motion, only for the biggest moment),
 "narration": "one short, complete spoken Bangla sentence, 4-11 words",
 "hold": 0 to 1.5 (seconds AFTER the sentence where the voice is silent and people only see and hear the real moment; use it once or twice),
 "replay": true only when the same moment is shown again, "focus_x": 0.0-1.0, "whole": true only when the action really fills the whole width (then the picture gets smaller),
 "on_screen": "place, year or key number in 1-3 Bangla words, or empty", "beat": "hook" | "build" | "twist" | "end"}"""


def write(ctl, subject, clips, facts, learn=""):
    notes = {c["id"]: {"archive": c["about"], "filmed": c["when"], "seconds": round(c["secs"], 1), "what_happens": c["notes"].get("what_happens"),
                       "moments": c["notes"]["moments"], "sound": c["notes"].get("sound")} for c in clips}
    base = f"""You are the storyteller of a Bangla YouTube Shorts channel. You show REAL footage and make people feel they are standing there.
SUBJECT: {subject['subject']} (why now: {subject.get('why_now', '')})

THE FOOTAGE (a colleague watched it; this is all that can be shown; the first clip is the hero):
{json.dumps(notes, ensure_ascii=False)}

WHAT IS KNOWN (archive, encyclopedia, news; use a line only when it is surely about this same event):
{facts or 'none'}

{ai.RULES}
{learn}
HOW TO BUILD IT
- ONE event, told as a tiny true story: the unbelievable second, what was happening just before, the moment itself, what nobody notices at first, how it ended.
  Use other clips only when they show the same event, or the very same kind of thing and just as wild. A weak picture is worse than showing the hero clip again
  closer, slower or from an earlier second.
- 6 to 8 scenes, 45 to 60 spoken words, about 30 seconds.
- Scene 1 opens ON the wildest second and stops before we see how it ends. At most 7 words, and it raises a question.
- The eye already sees the picture, so NEVER just describe it ("দেখুন, আগুন জ্বলছে" is worthless). Every sentence gives what the eye cannot know: how strong,
  how high, how many seconds, who filmed it and from where, why it happened, what came next. Use "দেখুন" at most once, to point at a hidden detail.
- At least 3 real facts (a number, a place, a cause) from the notes. Keep the most surprising one for the "twist", second to last.
- NEVER claim anything that is not in the notes: no invented deaths, names, places or numbers, and no wrong words (a planned engine test is not an
  "explosion"). Say place and year. If the clip is old, never present it as new.
- Speak like an excited friend in Dhaka, everyday words, no newspaper Bangla, no greetings, no "like and subscribe".
- Foreign names in Bangla script, numbers in Bangla words. The last sentence is complete, and leads back to the first, so the video loops.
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
    if not 5 <= len(sc) <= 9:
        out.append(f"{len(sc)} scenes: use 6 to 8")
    if not 40 <= words <= 66:
        out.append(f"{words} words: use 45 to 60")
    if len((sc[0].get("narration") or "").split()) > 10:
        out.append("the first sentence is too long")
    text = " ".join(s.get("narration") or "" for s in sc)
    if len(re.findall("দেখুন|দেখো", text)) > 1:
        out.append("\"দেখুন\" is used too often: say something the eye cannot know instead")
    if not re.search(r"[।!?…]\s*$", sc[-1].get("narration") or "") or re.search(r"[—-]\s*$|\.\.\.$", sc[-1].get("narration") or ""):
        out.append("the last sentence is not finished")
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


def shot(clip, start, speed, frames, focus, whole, close, out):
    """One moving picture. `whole`: the clip's full height of action in a big square on a dark blurred copy of itself."""
    w, h = SIZES["short"]
    length = frames / 30
    z = f"({1.16 if close else 1.0}+0.05*t/{length:.3f})"
    ratio = clip["w"] / clip["h"]
    head = f"setpts=(PTS-STARTPTS)/{speed:.4f},fps=30,tpad=stop_mode=clone:stop_duration=2"
    if speed < 0.75:
        head = f"setpts=(PTS-STARTPTS)/{speed:.4f},minterpolate=fps=30:mi_mode=blend,tpad=stop_mode=clone:stop_duration=2"
    tail = f"{edit.LOOK},setsar=1,format=yuv420p"
    if whole and ratio > 1:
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


def listen(ctl, files, scenes, d):
    """The AI listens to the recording: is every word there, nothing extra, and does it sound like a person? Only noted in the log."""
    try:
        join_audio(files, d / "listen.wav")
        run(["ffmpeg", "-y", "-i", str(d / "listen.wav"), "-ac", "1", "-b:a", "48k", str(d / "listen.mp3")])
        res = ai.gemini("Listen to this Bangla recording. The text should be: " + " ".join(s["narration"] for s in scenes) +
                        '\nReturn JSON: {"heard": "exactly what is said", "missing_or_extra": "words, or empty", "wrong_pronunciation": ["..."], '
                        '"natural": 0-10, "energy": 0-10, "too_slow": true/false, "advice": "one sentence"}',
                        ctl.get("gemini_model"), step="listen", temperature=0.1, images=[("[recording]", (d / "listen.mp3").read_bytes(), "audio/mp3")])
        log("voice", f"Listened: natural {res.get('natural')}, energy {res.get('energy')}", report=res, seconds=[round(duration(f), 1) for f in files])
    except Exception as e:
        log("voice", f"Could not listen to the recording: {str(e)[:100]}", "warn")


def make(vid_id, script, clips, ctl):
    """-> {"file", "seconds", "credits", "shown", "voice", "mood"}"""
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    by = {c["id"]: c for c in clips}
    scenes = script["scenes"]
    mood = script.get("mood") if script.get("mood") in sound.MOODS else "tense"
    files, voice = make_voice([s["narration"].strip() for s in scenes], ctl, d, mood, vid_id)
    listen(ctl, files, scenes, d)
    at, words, rows = 0.0, [], []
    spare = max(0.0, 38 - sum(duration(f) for f in files))             # seconds left for moments without a voice
    for s, f in zip(scenes, files):
        said = duration(f)
        hold = min(1.5, spare, max(0.0, _number(s.get("hold")) or 0.0))
        spare -= hold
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
                    jobs.append(pool.submit(shot, clip, start + skip / 30 * speed, speed, n, focus, bool(s.get("whole")), k == 1, out))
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
    captions.write(d / "subs.ass", "short", font, words, total, script.get("hook_text", ""), facts, None)
    out = d / f"{vid_id}.mp4"
    fonts = f":fontsdir={_esc(ctl['fonts_dir'])}" if ctl.get("fonts_dir") else ""
    run(["ffmpeg", "-y", "-i", str(d / "video.mp4"), "-i", str(d / "audio.m4a"), "-filter_complex", f"[0:v]ass={_esc(d / 'subs.ass')}{fonts}[v]",
         "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p",
         "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(out)])
    check_video(out, total)
    used = list(dict.fromkeys(s["clip"] for s in scenes))
    log("render", f"Real-clip video: {total:.0f} seconds, {len(used)} real clips, {len(videos)} shots")
    return {"file": out, "seconds": round(total, 1), "shown": used, "credits": [by[i]["credit"] for i in used], "voice": voice, "mood": mood}


def story(ctl, vid_id, done=(), learn=""):
    """Hunt, watch, choose the most unbelievable clip and tell its story. -> (subject, script, watched clips)"""
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    chosen = shortlist(ctl, hunt(ctl, pool(), done))
    good = watch(ctl, fetch(chosen, d))
    if not good or _number(good[0]["notes"]["wow"]) < 7:
        raise RuntimeError("No clip today is strong enough")
    hero = good[0]
    event = str(hero["notes"].get("event") or hero["title"])
    clips = [hero] + [c for c in good[1:] if c["notes"].get("event") == hero["notes"].get("event")][:3]
    facts = "\n".join([f"Archive: {hero['title']}. {hero['desc']} (filmed {hero['when'] or 'date unknown'})",
                       *[f"Encyclopedia: {x}" for x in background({"title": event}) + background(hero)]])
    subject = {"subject": event, "why_now": hero["title"], "ids": [c["id"] for c in clips]}
    log("footage", f"Today's moment: {event} (wow {hero['notes']['wow']}), {len(clips)} clips")
    return subject, write(ctl, subject, clips, facts, learn), clips
