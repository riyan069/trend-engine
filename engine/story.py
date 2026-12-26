"""Writes the Shorts: a story format, a first draft, automatic checks, and a tough editor who rewrites it.

Rules come from our own numbers (docs/ANALYSIS-2026-12-27.md): concrete strange-but-true stories win, vague "who will win
this exciting fight" scripts get no views at all.
"""
import json
import random
import re
import statistics

from . import ai
from .util import log

FORMATS = {
    "mystery": "MYSTERY. Open on the strange result, not the cause (\"a village where nobody can fall asleep\"). Each line gives one "
               "clue and makes the riddle bigger. The answer arrives only in the second to last line.",
    "twist": "TWIST. Tell a true story that seems to go one way, then turn it upside down at about 70% with the fact nobody expects.",
    "countdown": "THREE SHOCKS. Three facts, each wilder than the one before. Announce early that number one is the unbelievable one. "
                 "Number them aloud from three down to one.",
    "versus": "FACE-OFF. Two sides (people, teams, animals, machines) compared round by round with real numbers, the lead changing "
              "hands. End before giving your own verdict: the viewer decides.",
    "scale": "HARD TO IMAGINE. Take one enormous or tiny real number and make it felt with everyday Bangladeshi comparisons "
             "(rickshaws, plates of rice, the distance from Dhaka to Cox's Bazar), going bigger each time.",
    "underdog": "UNDERDOG. Start at the lowest, most hopeless moment of a real person or team, then the decision that changed "
                "everything, then the result with its number.",
    "myth": "YOU WERE WRONG. Start with something nearly everyone believes, say it is false, then prove it step by step with the "
            "surprising truth.",
}
MOODS = ("tense", "hype", "wonder", "fun", "emotion")
FILLER = re.compile(r"জমজমাট|টানটান|সমানে সমান|ছেড়ে কথা বলবে না|দেখার বিষয়|সময়ই বলে দেবে|বলার অপেক্ষা রাখে না|নতুন মাত্রা|"
                    r"চরম ড্রামা|রোমাঞ্চকর লড়াই|কমেন্টে (?:জানান|জানাতে)|সাবস্ক্রাইব কর|লাইক (?:দিন|কর)|হ্যালো|বন্ধুরা|আজকের ভিডিও")
LATIN = re.compile(r"[A-Za-z]{2,}")


def pick_format(videos, rng=random):
    """Mostly the formats our viewers watched most, never one of the last two, and always some room to try others."""
    done = sorted((v for v in videos.values() if v.get("format") in FORMATS), key=lambda v: v.get("created", ""))
    last = {v["format"] for v in done[-2:]}
    results = {}
    for v in done:
        if (v.get("stats") or {}).get("total_views") is not None:
            results.setdefault(v["format"], []).append(ai.score(v))
    known = {f: statistics.median(x) for f, x in results.items() if len(x) >= 3}
    middle = statistics.median(known.values()) if known else 1
    weight = {f: min(3.0, max(0.4, known[f] / max(middle, 1))) if f in known else 1.2 for f in FORMATS if f not in last}
    return rng.choices(list(weight), list(weight.values()))[0]


def problems(script):
    """Checks a computer can do better than an AI. -> list of things to fix"""
    scenes = [s for s in script.get("scenes", []) if (s.get("narration") or "").strip()]
    text = " ".join(s["narration"] for s in scenes)
    words = len(text.split())
    out = []
    if not 5 <= len(scenes) <= 9:
        out.append(f"there are {len(scenes)} scenes, use 6 to 8")
    if words > 88:
        out.append(f"{words} words is too long: cut it to 60-80 by removing the weakest facts")
    if words < 48:
        out.append(f"only {words} words: add another concrete fact, 60-80 words in total")
    first = scenes[0]["narration"] if scenes else ""
    if len(re.split(r"[।?!]", first)[0].split()) > 10:
        out.append("the first sentence is too long: at most 9 words")
    bad = sorted(set(FILLER.findall(text)))
    if bad:
        out.append("remove these empty or begging phrases: " + ", ".join(bad))
    if LATIN.search(text):
        out.append("the narration contains Latin letters, write these words in Bangla script: " + ", ".join(sorted(set(LATIN.findall(text)))[:8]))
    if any(len(s["narration"].split()) > 20 for s in scenes):
        out.append("some scenes are longer than 20 words: split them")
    if sum(len(s.get("shots") or []) >= 2 for s in scenes) < len(scenes):
        out.append("every scene needs 3 different \"shots\"")
    return out


SCENE = """{"narration": "one or two short spoken sentences, at most 16 words",
 "beat": "hook" | "build" | "twist" | "end"   (exactly one scene is the "twist": the biggest surprise),
 "shots": ["3 DIFFERENT English stock-video searches, 2-4 plain words each, for this exact moment: a close-up, an action and a wide view (e.g. 'duck eating close up', 'gold nuggets hand', 'river aerial'). Things a camera can film; never names of people, teams or brands"],
 "photo_query": "English Wikipedia title of the real person, animal, place or object in this scene, or empty",
 "commons_query": "1-3 English words to find real footage of it on Wikimedia Commons",
 "on_screen": "the scene's number or key fact in 1-3 Bangla words, or empty (use it in about half the scenes)",
 "image_prompt": "English description of one dramatic, realistic picture for this moment, no text, no recognisable faces"}"""


def _draft_prompt(ctl, cand, facts, fmt, learn, searches, avoid_openings):
    playlists = ", ".join((ctl.get("playlists") or {}).keys()) or "sports, entertainment, tech, news"
    search = (f"\nPeople search YouTube for: {json.dumps(searches, ensure_ascii=False)}. Use the best phrase in the title and as first tag.\n"
              if searches else "")
    return f"""You write the most addictive true-story YouTube Shorts in Bangla. Viewers decide in ONE second whether to swipe.

SUBJECT: {cand['topic']}
IDEA: {cand.get('angle', '')}

FACT SHEET (the only source for names, dates and numbers; never add your own):
{facts}

{ai.RULES}

FIRST DECIDE: does the fact sheet contain a real story, with a concrete event and at least 3 specific, surprising details?
If not (for example only a match announcement, a schedule or general praise), return {{"skip": "why"}} and nothing else.

STORY FORMAT: {FORMATS[fmt]}

HOW TO WRITE IT
- 60 to 80 spoken words, 6 to 8 scenes. Shorter is better than one boring second.
- Sentence 1: at most 9 words, starts in the middle of the strangest moment, and leaves a question the viewer MUST have answered.
  A concrete picture, not a topic. Bad: "আজ জানব হাঁসের সোনা নিয়ে।" Good: "হাঁসের পেট কাটতেই বেরিয়ে এলো সোনা!"
- Sentence 2 must not explain. It makes the question bigger.
- Every sentence adds something new: a name, a number, an action, a consequence. If a sentence could be about any other
  subject, delete it.
- Talk like a friend in Dhaka telling a crazy story: short everyday words, "আপনি", surprise, a little humour. No newspaper Bangla.
- Every 2 sentences plant a new reason to stay ("কিন্তু আসল ঝামেলা তখনও শুরুই হয়নি").
- Compare numbers with things people in Bangladesh know, but only when the calculation is right.
- The last sentence lands the strongest thought and flows straight back into the first sentence, so the video loops.
  It may be a short question people love to argue about. Never ask for likes, comments or subscriptions.
- It will be spoken: no symbols, no abbreviations. Write every foreign name in Bangla script and every number in Bangla words.
{('- These openings were used recently, do something different: ' + ' | '.join(avoid_openings)) if avoid_openings else ''}

{learn}
{search}
TITLE: under 55 characters, mostly Bangla, names the concrete strange thing and keeps the answer secret. At most one emoji, usually none.

Return JSON:
{{"mood": "one of {', '.join(MOODS)}",
"title_options": ["3 clearly different titles"], "title_youtube": "the strongest",
"title_english": "natural English title, max 90 characters", "description_english": "2 lines in English",
"title_facebook": "conversational, max 80 characters",
"hook_text": "2-5 Bangla words slammed on the screen in the first second: the shock itself, different words than sentence 1",
"description_body": "2 lines that make people curious, then 2-3 lines with the facts and search words",
"facebook_caption": "2-4 conversational lines", "comment": "one easy, fun question for the first comment, max 150 characters",
"tags": ["12-18 tags: main search phrase first, then Bangla, English and Banglish variants, under 450 characters in total"],
"hashtags": ["#topic", "#category", "#shorts"], "thumbnail_text": "2-4 Bangla words, max 22 characters, pure curiosity",
"playlist": "one of: {playlists}", "category_id": "YouTube category number as text",
"celebrity": "English Wikipedia name if the video is mainly about ONE famous non-political person, else empty",
"broll": "2-3 word English stock search for the whole subject",
"scenes": [{SCENE}]}}"""


def _editor_prompt(cand, facts, script, issues, fmt):
    keep = {k: script.get(k) for k in ("title_youtube", "hook_text", "mood", "scenes")}
    return f"""You are the toughest editor of a Bangla YouTube Shorts studio whose videos people watch to the last second.
Subject: {cand['topic']}. Format: {FORMATS[fmt]}

FACT SHEET:
{facts}

DRAFT:
{json.dumps(keep, ensure_ascii=False)}

Automatic checks found: {json.dumps(issues, ensure_ascii=False) if issues else 'nothing'}

First judge the draft honestly from 1 to 10 on: hook (would a bored teenager stop scrolling?), curiosity (is there an open
question until the end?), surprise, natural spoken Bangla (does it sound like a real person from Dhaka?), and facts (is every
name, date and number in the fact sheet?). Then REWRITE it so that every score would be 9 or more:
- Replace any sentence that is general, expected or could belong to another video.
- Remove or correct every claim the fact sheet does not support. This matters more than excitement.
- Make sentence 1 shorter, stranger and more visual. Put the best detail earlier and keep the answer later.
- Read it aloud in your head: fix anything that sounds translated or like a newspaper.
- 60 to 80 words, 6 to 8 scenes, every scene with 3 different "shots", exactly one scene with beat "twist".

Return JSON: {{"scores": {{"hook": n, "curiosity": n, "surprise": n, "spoken": n, "facts": n}},
"title_youtube": "...", "hook_text": "...", "mood": "one of {', '.join(MOODS)}",
"scenes": [{SCENE}]}}"""


def write_short(ctl, cand, facts, videos, learn="", searches=None):
    """-> a finished script, or None when the facts hold no story worth telling."""
    fmt = pick_format(videos)
    recent = sorted(videos.values(), key=lambda v: v.get("created", ""))[-8:]
    openings = [re.split(r"[।?!]", v.get("narration", ""))[0][:70] for v in recent if v.get("narration")]
    script = ai.gemini(_draft_prompt(ctl, cand, facts, fmt, learn, searches, openings), ctl.get("gemini_model"), step="script",
                       temperature=1.0)
    if not isinstance(script, dict) or script.get("skip") or not script.get("scenes"):
        log("script", f"No real story in \"{cand['topic']}\": {(script or {}).get('skip', 'empty answer') if isinstance(script, dict) else 'empty answer'}")
        return None
    for turn in (1, 2):
        issues = problems(script)
        if turn == 2 and not issues:
            break
        try:
            better = ai.gemini(_editor_prompt(cand, facts, script, issues, fmt), ctl.get("gemini_model"), step="editor", temperature=0.7)
        except Exception as e:
            log("script", f"The editor was not available ({str(e)[:100]}), keeping the draft", "warn")
            break
        if isinstance(better, dict) and better.get("scenes") and len(problems({**script, **better})) <= max(len(issues), 1):
            log("script", f"Edited (round {turn})", draft_scores=better.get("scores"), fixed=issues)
            script.update({k: better[k] for k in ("title_youtube", "hook_text", "mood", "scenes") if better.get(k)})
    left = problems(script)
    if left:
        log("script", "Still not perfect: " + "; ".join(left), "warn")
    if script.get("mood") not in MOODS:
        script["mood"] = "wonder"
    script["format"] = fmt
    for k in ("title_youtube", "title_facebook"):
        if script.get(k):
            script[k] = ai.fix_title(script[k])
    script["title_options"] = [ai.fix_title(t) for t in script.get("title_options", []) if isinstance(t, str)]
    return script


def rank_evergreen(ctl, ideas, videos):
    """Which unusual true stories would stop a Bangladeshi viewer's thumb?"""
    known = sorted((v for v in videos.values() if v.get("stats")), key=ai.score, reverse=True)
    prompt = f"""You choose subjects for a Bangla YouTube Shorts channel of amazing TRUE stories (viewers: Bangladesh, age 14-35).
Our most watched videos: {[v['topic'] for v in known[:6]] or 'none yet'}
Already covered: {[v['topic'] for v in list(videos.values())[-40:]]}

{ai.RULES}

Unusual subjects (title: description):
{json.dumps([f"{x['title']}: {x['about']}" for x in ideas], ensure_ascii=False)}

Pick the 5 that make anyone say "what?! really?". They must be understandable without knowing another country's culture, have a
visual side that stock video or photos can show (animals, machines, places, sport, food, science, records), and be fun or
amazing, never sad, disgusting, violent, sexual, religious or political.
Return JSON: {{"candidates": [{{"title": "EXACT title from the list", "topic": "the story in one plain English line",
"angle": "the strange moment to open with and the question that keeps people watching", "score": 0-100, "why": "one sentence",
"audience": "who will love it"}}]}} sorted by score, highest first."""
    res = ai.gemini(prompt, ctl.get("gemini_model"), step="evergreen")
    names = {x["title"] for x in ideas}
    return [c for c in (res or {}).get("candidates", []) if c.get("title") in names and c.get("topic")]
