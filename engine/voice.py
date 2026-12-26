"""Voice-over. Gemini's natural AI voice first, Microsoft Edge neural voices as the fallback."""
import asyncio
import base64
import os
import random
import re
import subprocess
import time

import edge_tts
import requests

from .captions import silences
from .util import log, use

TTS_API = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts", "gemini-2.5-flash-tts", "gemini-2.5-pro-preview-tts"]
GEMINI_VOICES = ["Puck", "Kore", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr", "Sadachbia", "Achird"]


# the narrator fits the story: (Gemini voices to choose from, how to perform it)
MOODS = {
    "tense": (["Charon", "Algenib", "Fenrir"],
              "Tell it like the best true-mystery storyteller: start low and close to the microphone, as if sharing a secret. "
              "Slow down for half a second right before a reveal, then hit the reveal hard."),
    "hype": (["Fenrir", "Puck", "Sadachbia"],
             "Tell it like an excited sports commentator talking to his best friend: fast, breathless and full of energy, "
             "voice rising towards the big moment, punching every number and name."),
    "wonder": (["Puck", "Achird", "Leda"],
               "Tell it with honest amazement, like someone who has just found out something unbelievable and cannot wait "
               "to share it. Eyes wide, smiling, quick, with real surprise on the surprising words."),
    "fun": (["Puck", "Zephyr", "Sadachbia"],
            "Tell it like a stand-up comedian telling a true story: playful, teasing, amused, a hint of laughter in the voice, "
            "with perfect comic timing before the funny part."),
    "emotion": (["Achird", "Kore", "Charon"],
                "Tell it warmly and personally, like a friend telling a story that moved them: soft at first, then stronger "
                "and proud at the turning point."),
}
WORDS_PER_SECOND = 2.75      # lively Bangla storytelling; slower recordings are gently sped up


class QuotaError(RuntimeError):
    pass


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {p.stderr[-400:]}")
    return p


def duration(path):
    p = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    return float(p.stdout.strip())


# ---------- Gemini TTS ----------
def gemini_tts(text, voice_name, out_wav, model=None):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("no Gemini key")
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}}}}
    last = ""
    for m in list(dict.fromkeys([model] + TTS_MODELS if model else TTS_MODELS)):
        for attempt in range(2):
            r = requests.post(TTS_API.format(m=m), params={"key": key}, json=body, timeout=300)
            use("gemini_tts_calls")
            if r.status_code >= 500:
                time.sleep(15)
                continue
            break
        if r.status_code == 404 or (r.status_code == 400 and "not supported" in r.text.lower()):
            last = f"{m} unavailable"
            continue
        if r.status_code == 429:           # every voice model has its own free allowance: try the next one
            last = f"{m} free limit reached"
            log("voice", last, "warn")
            continue
        if r.status_code != 200:
            last = f"{r.status_code} {r.text[:200]}"
            continue
        data = r.json()
        meta = data.get("usageMetadata", {})
        use("gemini_in", meta.get("promptTokenCount", 0))
        use("gemini_out", meta.get("candidatesTokenCount", 0))
        parts = data["candidates"][0]["content"]["parts"]
        inline = next(p["inlineData"] for p in parts if "inlineData" in p)
        rate = re.search(r"rate=(\d+)", inline.get("mimeType", ""))
        raw = str(out_wav) + ".pcm"
        with open(raw, "wb") as f:
            f.write(base64.b64decode(inline["data"]))
        _run(["ffmpeg", "-y", "-f", "s16le", "-ar", rate.group(1) if rate else "24000", "-ac", "1",
              "-i", raw, str(out_wav)])
        return m
    raise RuntimeError(f"Gemini voice unavailable: {last}")


def _cut_points(total, weights, gaps):
    """Which pauses separate the scenes? Pick one pause per boundary, in order, preferring long pauses close to the
    expected place (dynamic programming over all pauses, so one wrong guess cannot shift every later scene)."""
    want, acc = [], 0
    for w in weights[:-1]:
        acc += w
        want.append(total * acc / sum(weights))
    if len(gaps) < len(want):
        return want
    cost = lambda k, g: abs((g[0] + g[1]) / 2 - want[k]) - 6 * min(g[1] - g[0], 1.0)
    best = [[(cost(0, g), None) for g in gaps]]
    for k in range(1, len(want)):
        row, low, arg = [], float("inf"), None
        for j, g in enumerate(gaps):
            row.append((low + cost(k, g), arg))
            if best[k - 1][j][0] < low:
                low, arg = best[k - 1][j][0], j
        best.append(row)
    j = min(range(len(gaps)), key=lambda j: best[-1][j][0])
    picks = []
    for k in range(len(want) - 1, -1, -1):
        picks.append(gaps[j])
        j = best[k][j][1]
        if j is None and k:
            return want
    return [(a + b) / 2 for a, b in reversed(picks)]


def _split(wav, texts, d, start_index):
    """Cut one narration recording into one file per scene."""
    total = duration(wav)
    gaps = [g for g in silences(wav, -38, 0.16) if g[0] > 0.4 and g[1] < total - 0.4]
    bounds = [0.0] + _cut_points(total, [max(1, len(t)) for t in texts], gaps) + [total]
    out = []
    for k in range(len(texts)):
        f = d / f"a{start_index + k:02d}_raw.wav"
        _run(["ffmpeg", "-y", "-i", str(wav), "-ss", f"{bounds[k]:.3f}", "-to", f"{bounds[k + 1]:.3f}", str(f)])
        out.append(f)
    return out


def tighten(files, texts, d, start_index=0, target=WORDS_PER_SECOND):
    """Cut dead air and bring a slow reading up to storytelling speed (pitch stays the same)."""
    cut = ("silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.03,"
           "silenceremove=stop_periods=-1:stop_duration=0.26:stop_threshold=-40dB")
    trimmed = []
    for k, f in enumerate(files):
        t = d / f"a{start_index + k:02d}_cut.wav"
        _run(["ffmpeg", "-y", "-i", str(f), "-af", cut, "-ar", "44100", "-ac", "1", str(t)])
        trimmed.append(t if duration(t) > 0.4 else f)
    spoken = sum(duration(t) for t in trimmed)
    speed = min(1.22, max(1.0, target * spoken / max(1, sum(len(t.split()) for t in texts))))
    out = []
    for k, t in enumerate(trimmed):
        f = d / f"a{start_index + k:02d}.wav"
        _run(["ffmpeg", "-y", "-i", str(t), "-af", f"atempo={speed:.3f},apad=pad_dur=0.05", "-ar", "44100", "-ac", "1", str(f)])
        out.append(f)
    return out, speed


def _chunks(texts, limit=1400):
    group, size = [], 0
    for i, t in enumerate(texts):
        if group and size + len(t) > limit:
            yield group
            group, size = [], 0
        group.append(i)
        size += len(t)
    if group:
        yield group


def gemini_voice(texts, ctl, d, mood="", seed=""):
    voices, acting = MOODS.get(mood) or MOODS["wonder"]
    fixed = ctl.get("gemini_voice")
    voice = fixed if fixed and fixed != "auto" else random.Random(f"{seed}{mood}").choice(voices)
    style = ctl.get("voice_style") or (
        "You are a young Bangladeshi storyteller with millions of Shorts viewers, speaking natural, everyday Dhaka Bangla. "
        + acting + " Sound like a real person talking, never like someone reading: change speed and pitch all the time, stress "
        "the surprising words, breathe naturally. The very first words must grab people instantly. No long pauses inside a "
        "paragraph; a short pause at each blank line. Read only the text below, exactly as written.")
    files = [None] * len(texts)
    for n, idx in enumerate(_chunks(texts)):
        part = [texts[i] for i in idx]
        prompt = f"{style}\nLanguage: {ctl.get('language', 'Bangla')}.\n\n" + "\n\n".join(part)
        wav = d / f"voice{n}.wav"
        model = gemini_tts(prompt, voice, wav, ctl.get("gemini_tts_model"))
        for i, f in zip(idx, _split(wav, part, d, idx[0])):
            files[i] = f
        use("tts_chars", sum(len(t) for t in part))
        if n == 0:
            log("voice", f"Natural AI voice '{voice}', {mood or 'wonder'} style ({model})")
    return files, voice


# ---------- Edge TTS (fallback) ----------
async def _edge(text, voice, mp3):
    try:
        com = edge_tts.Communicate(text, voice, rate="+12%", boundary="WordBoundary")
    except TypeError:
        com = edge_tts.Communicate(text, voice, rate="+12%")
    words = []
    with open(mp3, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] in ("WordBoundary", "SentenceBoundary"):
                words.append({"start": ch["offset"] / 1e7, "end": (ch["offset"] + ch["duration"]) / 1e7,
                              "text": ch["text"], "kind": ch["type"]})
    return words


def edge_voice(texts, ctl, d, seed=""):
    voice = random.Random(str(seed)).choice(["bn-BD-PradeepNeural", "bn-BD-NabanitaNeural"]) \
        if str(ctl.get("language", "")).lower().startswith("bang") else (ctl.get("voice") or "en-US-AndrewNeural")
    out = []
    for i, t in enumerate(texts):
        mp3 = d / f"a{i:02d}_raw.mp3"
        use("tts_chars", len(t))
        for attempt in range(3):
            try:
                asyncio.run(_edge(t, voice, mp3))
                break
            except Exception as e:
                log("voice", f"Voice attempt {attempt + 1} failed: {e}", "warn")
                time.sleep(5 * (attempt + 1))
        else:
            raise RuntimeError("Voice generation failed 3 times")
        out.append(mp3)
    log("voice", f"Microsoft voice '{voice}'")
    return out, voice


def make_voice(texts, ctl, d, mood="", seed="", story=False):
    """-> ([one sound file per text], name of the voice)"""
    files = None
    if ctl.get("voice_engine", "gemini") == "gemini":
        try:
            files, voice = gemini_voice(texts, ctl, d, mood, seed)
        except Exception as e:
            log("voice", f"Natural AI voice not available ({str(e)[:120]}). Using the Microsoft voice instead.", "warn")
    if not files:
        files, voice = edge_voice(texts, ctl, d, seed)
    if story:                              # a story needs its silences: only the edges are trimmed
        out = []
        for i, f in enumerate(files):
            t = d / f"a{i:03d}.wav"
            _run(["ffmpeg", "-y", "-i", str(f), "-af", "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,"
                  "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,apad=pad_dur=0.42", "-ar", "44100", "-ac", "1", str(t)])
            out.append(t)
        return out, voice
    files, speed = tighten(files, texts, d)
    log("voice", f"Voice tightened: {sum(duration(f) for f in files):.1f} seconds, speed x{speed:.2f}")
    return files, voice
