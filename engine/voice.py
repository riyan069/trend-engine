"""Voice-over. Gemini's natural AI voice first, Microsoft Edge neural voices as the fallback."""
import asyncio
import base64
import os
import re
import subprocess
import time

import edge_tts
import requests

from .util import log, use

TTS_API = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
TTS_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-2.5-flash-tts", "gemini-2.5-pro-preview-tts"]
GEMINI_VOICES = ["Puck", "Kore", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr", "Sadachbia", "Achird"]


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
        if r.status_code == 429:
            raise QuotaError("Gemini voice daily free limit reached")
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


def _silences(wav):
    p = subprocess.run(["ffmpeg", "-i", str(wav), "-af", "silencedetect=noise=-38dB:d=0.22", "-f", "null", "-"],
                       capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", p.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", p.stderr)]
    return [(a + b) / 2 for a, b in zip(st, en)]


def _split(wav, texts, d, start_index):
    """Cut one narration file into per-scene files at the pauses nearest each expected boundary."""
    total = duration(wav)
    weights = [max(1, len(t)) for t in texts]
    mids = _silences(wav)
    bounds, acc = [0.0], 0
    for k in range(len(texts) - 1):
        acc += weights[k]
        expect = total * acc / sum(weights)
        cands = [m for m in mids if m > bounds[-1] + 0.6 and abs(m - expect) < 2.5]
        bounds.append(min(cands, key=lambda m: abs(m - expect)) if cands else expect)
    bounds.append(total)
    out = []
    for k in range(len(texts)):
        mp3 = d / f"a{start_index + k:02d}.mp3"
        _run(["ffmpeg", "-y", "-i", str(wav), "-ss", f"{bounds[k]:.3f}", "-to", f"{bounds[k + 1]:.3f}",
              "-af", "afade=t=in:d=0.03", "-c:a", "libmp3lame", "-q:a", "3", str(mp3)])
        out.append(mp3)
    return out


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


def gemini_voice(texts, ctl, d):
    voice = ctl.get("gemini_voice") or "Puck"
    style = ctl.get("voice_style") or (
        "Read this aloud as a gripping, high-energy YouTube storyteller who is genuinely excited to share it. "
        "Grab attention on the first line. Build suspense just before each surprising fact, then reveal it with punch; "
        "stress the key names and numbers; lower your voice for mysteries and lift it for shocks. Vary pace and pitch, "
        "keep it natural and human, never robotic, never shouting, clear pronunciation, like telling a friend something "
        "amazing. Pause briefly at each blank line.")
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
            log("voice", f"Natural AI voice '{voice}' ({model})")
    return [{"audio": f, "words": []} for f in files]


# ---------- Edge TTS (fallback) ----------
async def _edge(text, voice, mp3):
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


def edge_voice(texts, ctl, d):
    voice = ctl.get("voice") or "bn-BD-NabanitaNeural"
    out = []
    for i, t in enumerate(texts):
        mp3 = d / f"a{i:02d}.mp3"
        use("tts_chars", len(t))
        for attempt in range(3):
            try:
                words = asyncio.run(_edge(t, voice, mp3))
                break
            except Exception as e:
                log("voice", f"Voice attempt {attempt + 1} failed: {e}", "warn")
                time.sleep(5 * (attempt + 1))
        else:
            raise RuntimeError("Voice generation failed 3 times")
        out.append({"audio": mp3, "words": words})
    log("voice", f"Microsoft voice '{voice}'")
    return out


def make_voice(texts, ctl, d):
    if ctl.get("voice_engine", "gemini") == "gemini":
        try:
            return gemini_voice(texts, ctl, d)
        except Exception as e:
            log("voice", f"Natural AI voice not available ({str(e)[:120]}). Using the Microsoft voice instead.", "warn")
    return edge_voice(texts, ctl, d)
