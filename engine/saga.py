"""Story films: an original, emotional Bangla story, told by one warm voice over painted scenes with the same faces throughout.

Why: on 27 Dec 2026 small new channels (600 to 8,000 subscribers) had 300,000 to 1,900,000 views on exactly this kind of video,
while our news Shorts reached 1,290 at best. Long stories also earn watch hours, which Shorts do not."""
import base64
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import captions, edit, sound
from .ai import gemini
from .images import scene_image
from .util import WORK, log, use
from .video import _esc, check_video, join_audio
from .voice import duration, make_voice

PAINTER = "@cf/black-forest-labs/flux-2-klein-4b"      # can look at portraits, so a character keeps the same face; about 88 free a day
LOOK = ("cinematic digital painting, rich detailed illustration, dramatic warm lighting, deep shadows, expressive faces, "
        "film still, rural Bangladesh, no text, no letters, no watermark")
VOICE = ("You are the most loved story narrator in Bangladesh, telling a story to one person sitting beside you at night. Natural, warm, "
         "standard Bangla. Act it: lower your voice in sad or secret moments, let it tremble when a heart breaks, speed up in danger, speak "
         "each character's lines the way that person would say them. Leave a real pause before a reveal. Never sound like someone reading. "
         "A clear pause at every blank line. Read only the text below, exactly as written.")

BASICS = """You write original Bangla stories that make millions of people in Bangladesh and West Bengal stop and listen to the end.
What works: ordinary people viewers recognise (mother, daughter-in-law, poor student, rickshaw puller, landlord, brothers), one clear
injustice in the first ten seconds, a secret the listener knows but a character does not, things getting worse, a reversal nobody saw
coming, and justice or forgiveness that brings tears.
Rules: completely original, never retell a known film, book or another channel's story. Fiction only: no real people, no politics, no
religious figures, no made-up religious claims, no communities shown as bad, nothing sexual, no cruelty in detail. Characters in any
romance are adults. Simple spoken Bangla that a grandmother understands, short sentences, real dialogue. No moral lecture at the end."""


def premise(ctl, done):
    got = gemini(f"""{BASICS}

Think of 8 very different story ideas. Give each: "title" (Bangla, max 60 characters, makes people need to know what happens; no emoji),
"idea" (3 English sentences: injustice, secret, reversal), "surprise" 0-100 (how unlikely a listener guesses the ending),
"tears" 0-100, "original" 0-100. Judge like a producer who has heard every story before.
Already told, avoid anything similar: {json.dumps(done[-60:], ensure_ascii=False)}
Return JSON: {{"ideas": [...]}}""", step="story", temperature=1.1)
    ideas = [x for x in got.get("ideas", []) if x.get("title") and x.get("idea")]
    return max(ideas, key=lambda x: sum(float(x.get(k) or 0) for k in ("surprise", "tears", "original")))


def write(ctl, minutes, done=()):
    """-> {"title", "people": [{name, look}], "shots": [{"say", "picture", "who", "mood"}], ...}"""
    idea, words = premise(ctl, list(done)), int(minutes * 125)
    shots = max(12, round(minutes * 60 / 7))
    ask = f"""{BASICS}

Write this story in full: {json.dumps(idea, ensure_ascii=False)}
Length: about {words} Bangla words, split into about {shots} shots of 1-3 short sentences each (12-22 words).
Shape: shot 1 is the most painful or shocking moment, in the middle of the action, with a line of dialogue. Then how it came to this.
Every 5-6 shots something changes for the worse or a new question opens. The reversal comes at about 75%. The last shot is one quiet
sentence that stays with the listener.
"people": the 2-4 main characters: "name" (English letters), "look": one exact English description used for every painting (age, face,
hair, skin, exact clothes and colours; Bangladeshi, modest clothing).
Every shot: "say" (Bangla narration, exactly what is spoken), "who" (names from people who are visible, at most 3, may be empty),
"picture" (English: what we see at this moment: place, action, feeling on the face, light, camera angle; vary wide, medium and close
shots; nothing written in the picture), "mood": one of tense, sad, warm, hope.
Return JSON: {{"title": "...", "description": "2 Bangla sentences that do not give away the ending", "tags": ["10 Bangla/English tags"],
"thumbnail": {{"who": ["..."], "picture": "English: the single most emotional moment, one or two big faces", "text": "2-4 Bangla words"}},
"people": [...], "shots": [...]}}"""
    draft = gemini(ask, step="story", temperature=1.0)
    better = gemini(f"""{BASICS}

You are the strict script editor. Read this story aloud in your head and rewrite every weak place: sentences nobody would say, repeated
words, things that do not follow logically, a predictable reversal, a slow opening, foreign or bookish words, spelling mistakes. Check names,
ages, relations and objects stay the same from start to end. Keep about {words} words and the same JSON structure. Return the full JSON.
{json.dumps(draft, ensure_ascii=False)}""", step="story editor", temperature=0.6)
    s = better if len(better.get("shots") or []) >= len(draft.get("shots") or []) * .7 else draft
    s["shots"] = [x for x in s.get("shots", []) if (x.get("say") or "").strip() and (x.get("picture") or "").strip()]
    if len(s["shots"]) < shots * .5 or not s.get("people"):
        raise RuntimeError(f"The story came back too short: {len(s['shots'])} shots")
    log("story", f"Story written: {s['title']} ({len(s['shots'])} shots, {sum(len(x['say'].split()) for x in s['shots'])} words)", idea=idea)
    return s


def paint(prompt, path, faces=(), size=(1360, 768)):
    """One painting. faces: portraits of the people in it."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}/ai/run/{PAINTER}"
    for attempt in range(3):
        form = {"prompt": (None, prompt[:1900]), "width": (None, str(size[0])), "height": (None, str(size[1]))}
        for i, f in enumerate(faces[:3]):
            form[f"input_image_{i}"] = (f.name, f.read_bytes(), "image/jpeg")
        r = requests.post(url, headers={"Authorization": f"Bearer {os.environ['CF_API_TOKEN']}"}, files=form, timeout=120)
        use("cf_images")
        if r.ok:
            path.write_bytes(base64.b64decode(r.json()["result"]["image"]))
            return True
        if "daily" in r.text.lower() or "allocation" in r.text.lower():
            raise RuntimeError("free pictures for today are used up")
        time.sleep(4 * (attempt + 1))
    raise RuntimeError(f"{r.status_code} {r.text[:200]}")


def pictures(s, d, ctl):
    """Portraits first, then every shot with those portraits as the model. -> list of files"""
    faces, look = {}, {}
    for i, p in enumerate(s["people"][:4]):
        look[p["name"]] = p["look"]
        f, small = d / f"face{i}.jpg", d / f"face{i}s.jpg"
        try:
            paint(f"Portrait of {p['look']}. Waist up, facing the camera, plain dark background. {LOOK}", f, size=(1024, 1024))
            edit.run(["ffmpeg", "-y", "-v", "error", "-i", str(f), "-vf", "scale=512:512", "-q:v", "2", str(small)])
            faces[p["name"]] = small
        except Exception as e:
            log("paint", f"No portrait of {p['name']}: {str(e)[:150]}", "warn")

    def one(job):
        i, x = job
        who = [n for n in x.get("who") or [] if n in look]
        f = d / f"p{i:03d}.jpg"
        refs = [n for n in who if n in faces]
        cast = " ".join(f"{n} is {look[n]}" + (f" (the same person as in image {refs.index(n) + 1})." if n in refs else ".") for n in who)
        try:
            paint(f"{x['picture']}. {cast} {LOOK}", f, [faces[n] for n in refs])
            return f
        except Exception as e:
            log("paint", f"Shot {i + 1}: {str(e)[:150]}", "warn")
            return f if scene_image(f"{x['picture']}. {cast} {LOOK}", "long", f, ctl) else None
    with ThreadPoolExecutor(3) as pool:
        out = list(pool.map(one, [*enumerate(s["shots"]), (999, {**s.get("thumbnail", {}), "picture": (s.get("thumbnail") or {}).get("picture") or s["shots"][0]["picture"]})]))
    if sum(1 for f in out if f is None) > len(out) * .15:
        raise RuntimeError("Too many pictures are missing")
    return out[:-1], out[-1]


def dust(path, seconds=8):
    """Slow floating specks of light over every scene: still paintings start to breathe."""
    import cv2
    import numpy as np
    rng, w, h, n = np.random.default_rng(7), 960, 540, seconds * 30
    pts = [(rng.random() * w, rng.random() * h, rng.integers(-2, 3), rng.integers(1, 3), rng.uniform(.8, 2.6), rng.random() * 6.28) for _ in range(46)]
    v = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (w, h))
    for k in range(n):
        img, u = np.zeros((h, w, 3), np.uint8), k / n            # whole turns only, so the loop has no jump
        for x, y, a, b, r, ph in pts:
            glow = 70 + 60 * np.sin(6.28 * 2 * u + ph)
            cv2.circle(img, (int((x + a * w * u * .5 + 14 * np.sin(6.28 * u + ph)) % w), int((y - b * h * u) % h)), int(round(r)), (int(glow * .55), int(glow * .85), int(glow)), -1, cv2.LINE_AA)
        v.write(cv2.GaussianBlur(img, (0, 0), 1.3))
    v.release()


def make(vid_id, s, ctl):
    d = WORK / vid_id
    d.mkdir(parents=True, exist_ok=True)
    ctl = {**ctl, "gemini_voice": ctl.get("story_voice", "Sulafat"), "voice_style": VOICE}
    files, voice = make_voice([x["say"].strip() for x in s["shots"]], ctl, d, "emotion", vid_id, story=True)
    paintings, cover = pictures(s, d, ctl)
    dust(d / "dust.mp4")
    t, words, jobs = 0.0, [], []
    for i, (x, f) in enumerate(zip(s["shots"], files)):
        dur = duration(f)
        words += [{**w, "start": w["start"] + t, "end": w["end"] + t} for w in captions.align(x["say"].strip(), dur, captions.silences(f))]
        src = paintings[i] or next(p for p in paintings[i::-1] + paintings if p)
        spans = [(0, dur)] if dur < 5.5 else [(0, dur * .55), (dur * .55, dur)]          # wide first, then closer: two shots from one painting
        for k, n in enumerate(edit.frame_grid(spans, t)):
            jobs.append((src, n, "drift_in" if not k and i % 2 else "drift_out" if not k else "near", d / f"s{i:03d}_{k}.mp4", i % 3))
        t += dur

    def shot(j):
        src, n, move, out, side = j
        edit.render(src, True, 0, n, "long", move, out, .5, .3 if move == "near" else .5)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(shot, jobs))
    (d / "v.txt").write_text("".join(f"file '{j[3].name}'\n" for j in jobs))
    edit.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "v.txt"), "-c", "copy", str(d / "video.mp4")])
    join_audio(files, d / "voice.wav")
    sound.save_wav(d / "music.wav", sound.music(t + .1, "emotion", vid_id))
    sound.save_wav(d / "fx.wav", sound.effects(t + .1, [(0.0, "impact", .4)], vid_id))
    edit.mix(d / "voice.wav", d / "music.wav", d / "fx.wav", d / "audio.m4a", .20)
    captions.write(d / "subs.ass", "long", "Noto Sans Bengali", words, t)
    fonts = f":fontsdir={_esc(ctl['fonts_dir'])}" if ctl.get("fonts_dir") else ""
    out = d / f"{vid_id}.mp4"
    edit.run(["ffmpeg", "-y", "-i", str(d / "video.mp4"), "-stream_loop", "-1", "-i", str(d / "dust.mp4"), "-i", str(d / "audio.m4a"),
              "-filter_complex", f"[1:v]scale=1920:1080,format=gbrp[d];[0:v]format=gbrp[p];[p][d]blend=all_mode=screen:shortest=1,format=yuv420p,vignette=PI/5,"
              f"ass={_esc(d / 'subs.ass')}{fonts}[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(out)])
    check_video(out, t)
    log("story", f"Story film ready: {t / 60:.1f} minutes, {sum(p is not None for p in paintings)} paintings, voice {voice}")
    return {"file": out, "cover": cover, "seconds": round(t, 1), "voice": voice, "paintings": len(paintings)}
