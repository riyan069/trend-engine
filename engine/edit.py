"""The editor: fast cuts, full-screen pictures, movement in every shot.

The old videos held one shot for 5-6 seconds inside blurred bars. Here a new picture arrives about every 2 seconds, always
fills the screen, is cropped around the interesting part, and cuts land on the words of the voice.
"""
import json
import random
import subprocess

SIZES = {"short": (1080, 1920), "long": (1920, 1080)}
LOOK = "eq=contrast=1.07:saturation=1.20:gamma=1.02,unsharp=5:5:0.5"
# how the picture moves during a shot: zoom as a function of t (seconds) and L (length of the shot)
MOVES = {
    "in": "1+0.11*t/{L}",
    "out": "1.13-0.11*t/{L}",
    "punch": "1.02+0.20*exp(-9*t)+0.04*t/{L}",
    "slam": "1.03+0.42*exp(-10*t)+0.06*t/{L}",
    "close": "1.28+0.08*t/{L}",
    "drift_in": "1.01+0.07*t/{L}",
    "drift_out": "1.10-0.07*t/{L}",
    "near": "1.42+0.06*t/{L}",
}


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {p.stderr[-600:]}")
    return p.stdout


def probe(path):
    """(width, height, seconds) as shown on screen (phone clips are often stored sideways)"""
    j = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", str(path)]))
    st = j["streams"][0]
    w, h = int(st["width"]), int(st["height"])
    if any(abs(int(x.get("rotation", 0))) % 180 == 90 for x in st.get("side_data_list", [])):
        w, h = h, w
    return w, h, float((j.get("format") or {}).get("duration") or 0)


# ---------- which part of a clip is worth showing ----------
def study(path, limit=16.0, fps=4):
    """Look through a clip: for each moment its brightness, how much moves, and where (0 = left, 1 = right)."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    rate = cap.get(cv2.CAP_PROP_FPS) or 30
    step, i, prev, out = max(1, int(round(rate / fps))), 0, None, []
    while i / rate < limit and cap.grab():
        if i % step == 0:
            ok, f = cap.retrieve()
            if not ok:
                break
            g = cv2.cvtColor(cv2.resize(f, (160, max(2, int(160 * f.shape[0] / f.shape[1])))), cv2.COLOR_BGR2GRAY).astype("float32")
            edges = np.abs(cv2.Laplacian(g, cv2.CV_32F))
            moved = np.abs(g - prev) if prev is not None and prev.shape == g.shape else np.zeros_like(g)
            cols = (edges + 2.5 * moved).sum(axis=0) + 1e-3
            cols = cols ** 1.5
            out.append({"t": i / rate, "light": float(g.mean()), "move": float(moved.mean()),
                        "x": float((cols * np.arange(len(cols))).sum() / cols.sum() / max(1, len(cols) - 1)),
                        "cut": float(moved.mean()) > 45})
            prev = g
        i += 1
    cap.release()
    return out


def windows(frames, length, total, n=3):
    """The best `n` different moments of a clip: bright enough, lively, no cut inside. -> [(start, focus x)]"""
    if not frames:
        return []
    scored = []
    for f in frames:
        if f["t"] + length > total + 0.05:
            break
        part = [g for g in frames if f["t"] <= g["t"] <= f["t"] + length]
        light = sum(g["light"] for g in part) / len(part)
        if light < 30 or min(g["light"] for g in part) < 14:
            continue                        # a dark or black moment (one of our videos opened on a black screen)
        move = sum(min(g["move"], 25) for g in part[1:]) / max(1, len(part) - 1)
        score = move + min(light, 120) / 40 - 30 * sum(g["cut"] for g in part[1:])
        scored.append((score, f["t"], sum(g["x"] for g in part) / len(part)))
    out = []
    for score, t, x in sorted(scored, reverse=True):
        if all(abs(t - o[0]) >= length * 0.9 for o in out):
            out.append((t, min(0.8, max(0.2, x))))
        if len(out) == n:
            break
    return out


# ---------- cutting to the voice ----------
def cut_times(dur, words, first=False, kind="short"):
    """Where the picture changes inside one scene. Cuts are moved onto the start of a word."""
    target = 3.4 if kind == "long" else 1.9
    n = max(1, round(dur / target))
    if first and kind == "short":
        n = max(2, round(dur / 1.45))      # the opening moves fastest: this is where people decide to stay or swipe
    cuts = [0.0]
    starts = [w["start"] for w in words]
    for k in range(1, n):
        want = dur * k / n
        near = min(starts, key=lambda s: abs(s - want), default=want)
        t = near if abs(near - want) < 0.4 else want
        if t - cuts[-1] >= 0.7 and dur - t >= 0.7:
            cuts.append(round(t, 3))
    return list(zip(cuts, cuts[1:] + [round(dur, 3)]))


def frame_grid(spans, offset, fps=30):
    """Lengths in whole frames, so thousands of tiny rounding errors never push picture and sound apart."""
    return [max(2, round((offset + b) * fps) - round((offset + a) * fps)) for a, b in spans]


# ---------- one shot ----------
def render(src, still, start, frames, kind, move, out, focus=0.5, focus_y=0.42, flash=False, sweep=0):
    """Fill the whole frame with the interesting part of a clip or photo, moving all the time."""
    w, h = SIZES[kind]
    length = frames / 30
    ratio = f"{w}/{h}"
    x = f"(iw-ow)*{focus:.3f}"
    if sweep:                                # a wide photo in a tall frame: glide across it
        a, b = (0.12, 0.88) if sweep > 0 else (0.88, 0.12)
        x = f"(iw-ow)*({a}+({b - a:.2f})*t/{length:.3f})"
    z = MOVES[move].format(L=f"{length:.3f}")
    vf = (f"fps=30,crop=w='min(iw,ih*{ratio})':h='min(ih,iw/({ratio}))':x='{x}':y='(ih-oh)*{focus_y:.3f}',"
          f"scale=w='2*trunc({w}*({z})/2)':h='2*trunc({h}*({z})/2)':eval=frame:flags=bicubic,"
          f"crop={w}:{h}:(iw-ow)/2:(ih-oh)/2,{LOOK}")
    if flash:
        vf += ",fade=t=in:st=0:d=0.13:color=white"
    vf += ",setsar=1,format=yuv420p"
    source = ["-loop", "1", "-framerate", "30", "-i", str(src)] if still else ["-ss", f"{start:.2f}", "-i", str(src)]
    run(["ffmpeg", "-y", *source, "-vf", vf, "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-r", "30", "-video_track_timescale", "15360", str(out)])
    have = probe(out)[2]
    if abs(have - length) > 0.12:
        raise RuntimeError(f"shot is {have:.2f}s instead of {length:.2f}s")


def moves(seed):
    """An endless, never-repeating-twice order of moves for one video."""
    pick, last = random.Random(f"moves{seed}"), ""
    while True:
        last = pick.choice([m for m in ("in", "out", "punch", "in", "punch") if m != last])
        yield last


# ---------- sound mix ----------
def mix(voice, music, fx, out, music_volume=0.30, own=None):
    """Clear, close voice in front; music that steps back while somebody speaks; loudness as YouTube plays it (-14 LUFS).
    own: the real sound of the clips, quiet under the voice and loud when the voice stops."""
    chain = ("[0:a]highpass=f=80,equalizer=f=250:t=q:w=1:g=-2,equalizer=f=3300:t=q:w=1.1:g=3.5,"
             "acompressor=threshold=-21dB:ratio=3.5:attack=6:release=110:makeup=2.2,asplit=2[v][key];"
             f"[1:a]volume={music_volume}[m];[m][key]sidechaincompress=threshold=0.035:ratio=5:attack=15:release=260[duck];"
             "[2:a]volume=0.55[fx];[v][duck][fx]amix=inputs=3:duration=first:normalize=0,"
             "loudnorm=I=-14:TP=-1.5:LRA=9,aresample=44100[a]")
    if own:
        chain = (chain.replace("asplit=2[v][key]", "asplit=3[v][key][key2]").replace("[v][duck][fx]amix=inputs=3", "[v][duck][fx][real]amix=inputs=4")
                 .replace("[2:a]volume=0.55[fx];", "[2:a]volume=0.55[fx];[3:a]volume=0.85[o];"
                          "[o][key2]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=300[real];"))
    run(["ffmpeg", "-y", "-i", str(voice), "-i", str(music), "-i", str(fx), *(["-i", str(own)] if own else []), "-filter_complex", chain, "-map", "[a]",
         "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(out)])
