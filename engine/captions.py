"""Big word-by-word captions that follow the voice, and the pop-up texts, as ASS subtitles (libass shapes Bangla correctly)."""
import re
import subprocess
from pathlib import Path

SIZES = {"short": (1080, 1920), "long": (1920, 1080)}
PUNCT = re.compile(r"[।,;:?!.—]+[\"'”’]*$")
STRONG = re.compile(r"[।?!.]+[\"'”’]*$")
MARKS = re.compile(r"[\u0981-\u0983\u09bc\u09be-\u09cd\u09d7\u200c\u200d]")   # vowel signs: they add little speaking time


def silences(path, noise=-36, least=0.09):
    p = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=noise={noise}dB:d={least}", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", p.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", p.stderr)]
    return [(max(0.0, a), b) for a, b in zip(st, en)]


def _weight(word):
    digits = len(re.findall(r"[0-9০-৯]", word))
    return max(1.0, len(MARKS.sub("", word)) + 0.35 * len(MARKS.findall(word)) + 1.6 * digits) + 0.8


def align(text, dur, quiet):
    """When is each word spoken? The words are spread over the parts of the recording where somebody is really speaking,
    and every pause in the text (comma, danda...) is tied to the nearest pause in the sound."""
    words = text.split()
    if not words:
        return []
    head = quiet[0][1] if quiet and quiet[0][0] < 0.05 else 0.0
    tail = quiet[-1][0] if quiet and quiet[-1][1] > dur - 0.08 and quiet[-1][0] > head else dur
    gaps = [(a, b) for a, b in quiet if a > head + 0.15 and b < tail - 0.1]
    parts, cur = [], []
    for w in words:
        cur.append(w)
        if PUNCT.search(w):
            parts.append(cur)
            cur = []
    if cur:
        parts.append(cur)
    left = [sum(_weight(w) for w in p) for p in parts]
    spans, start = [], head
    for i, p in enumerate(parts):
        if i == len(parts) - 1:
            spans.append((start, tail))
            break
        rest = sum(b - a for a, b in gaps if a >= start)
        expect = start + max(0.2, (tail - start - rest)) * left[i] / sum(left[i:])
        near = [g for g in gaps if g[0] > start + 0.12 and abs(g[0] - expect) < max(0.45, 0.35 * (expect - start))]
        if near:
            g = min(near, key=lambda g: abs(g[0] - expect) - 0.9 * (g[1] - g[0]))
            spans.append((start, g[0]))
            start = g[1]
        else:
            end = min(expect, tail - 0.05 * (len(parts) - i))
            spans.append((start, end))
            start = end
    out = []
    for (a, b), p in zip(spans, parts):
        t, total = a, sum(_weight(w) for w in p)
        for w in p:
            step = max(0.02, b - a) * _weight(w) / total
            out.append({"text": w, "start": round(t, 3), "end": round(t + step, 3)})
            t += step
    return out


def groups(words, most=3, chars=17):
    """2-3 words at a time, never across the end of a sentence."""
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= most or len(" ".join(x["text"] for x in cur + [w])) > chars):
            out.append(cur)
            cur = []
        cur.append(w)
        if PUNCT.search(w["text"]):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


# ---------- ASS ----------
def ts(s):
    s = max(0, s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{sec:05.2f}"


def clean(t):
    return re.sub(r"\s+", " ", (t or "").replace("\\", "").replace("{", "(").replace("}", ")")).strip()


WHITE, YELLOW, BLACK, RED = "&H00FFFFFF", "&H0000E6FF", "&H00000000", "&H002222E6"


def header(kind, font):
    w, h = SIZES[kind]
    s = kind == "short"
    cap, hook, fact = (128, 170, 150) if s else (66, 92, 84)
    y_cap, y_fact = (560, 330) if s else (80, 90)

    def style(name, size, colour, edge, align, margin, back=BLACK, box=1, outline=8):
        return (f"Style: {name},{font},{size},{colour},&H000000FF,{edge},{back},-1,0,0,0,100,100,0,0,{box},{outline},"
                f"{4 if box == 1 else 0},{align},60,60,{margin},1")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
        "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style("Cap", cap, WHITE, BLACK, 2, y_cap, outline=9 if s else 5),
        style("Hook", hook, WHITE, BLACK, 8, y_fact, outline=12 if s else 7),
        style("Fact", fact, YELLOW, BLACK, 8, y_fact, outline=11 if s else 6),
        style("Sub", int(cap * .5), WHITE, RED, 8, 210 if s else 60, back=RED, box=3, outline=16 if s else 10),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""])


def line(layer, a, b, style, text):
    return f"Dialogue: {layer},{ts(a)},{ts(b)},{style},,0,0,0,,{text}"


POP = r"{\fscx60\fscy60\t(0,110,\fscx114\fscy114)\t(110,190,\fscx100\fscy100)}"
SLAM = r"{\fscx190\fscy190\alpha&H60&\t(0,120,\fscx96\fscy96\alpha&H00&)\t(120,190,\fscx100\fscy100)}"


def word_captions(words, end):
    """The group stays on screen, the word being spoken turns yellow and grows a little."""
    out = []
    gs = groups(words)
    for gi, g in enumerate(gs):
        stop = gs[gi + 1][0]["start"] if gi + 1 < len(gs) else end
        stop = min(stop, g[-1]["end"] + 0.45)
        for i, w in enumerate(g):
            a = w["start"]
            b = g[i + 1]["start"] if i + 1 < len(g) else stop
            if b - a < 0.02:
                continue
            text = " ".join((r"{\c" + YELLOW + r"&\fscx108\fscy108}" + clean(x["text"]) + r"{\c" + WHITE + r"&\fscx100\fscy100}")
                            if j == i else clean(x["text"]) for j, x in enumerate(g))
            out.append(line(0, a, b, "Cap", (r"{\fscx82\fscy82\t(0,80,\fscx100\fscy100)}" if i == 0 else "") + text))
    return out


def hook_lines(text, end, kind):
    """The hook slams in and its key half is yellow, so it is read in one glance."""
    words = clean(text).split()
    if not words:
        return []
    if len(words) > 2:
        cut = (len(words) + 1) // 2
        text = " ".join(words[:cut]) + r"\N{\c" + YELLOW + "&}" + " ".join(words[cut:])
    else:
        text = r"{\c" + YELLOW + "&}" + " ".join(words)
    return [line(3, 0, end, "Hook", SLAM + text)]


def write(path, kind, font, words, total, hook="", facts=(), sub=None):
    """words: absolute times. facts: [(start, end, text)]. sub: (start, end, text) for the small subscribe badge."""
    out = [header(kind, font)]
    hook_end = min(2.4, total)
    out += hook_lines(hook, hook_end, kind) if hook else []
    for a, b, t in facts:
        a = max(a, hook_end + 0.1) if hook else a
        if t and b - a >= 0.7:
            out.append(line(2, a, b, "Fact", POP + r"{\fad(0,90)}" + clean(t)))
    if sub:
        out.append(line(1, sub[0], sub[1], "Sub", POP + clean(sub[2])))
    out += word_captions(words, total)
    Path(path).write_text("\n".join(out), encoding="utf-8")
