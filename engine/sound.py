"""Original music and sound effects, made from scratch with numpy for every video.

Nothing is downloaded, so there is no copyright claim to worry about, and every video gets its own track: the key,
speed, chords, drum pattern and melody are drawn from the video's id.
"""
import random
import wave

import numpy as np

SR = 44100
MINOR = [0, 2, 3, 5, 7, 8, 10]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
MOODS = {
    #           speeds       scale   chord progressions (scale degrees)            drums     bass  lead   pad
    "tense":   ((84, 96),    MINOR, [(0, 5, 3, 4), (0, 0, 5, 4), (0, 3, 0, 5)],   "pulse",  .55, .20, .60),
    "hype":    ((136, 150),  MINOR, [(0, 5, 2, 6), (0, 3, 5, 6), (0, 6, 5, 6)],   "trap",   .75, .34, .30),
    "wonder":  ((92, 106),   MAJOR, [(0, 4, 5, 3), (3, 0, 4, 5), (0, 2, 3, 4)],   "soft",   .45, .36, .55),
    "fun":     ((112, 124),  MAJOR, [(0, 5, 3, 4), (0, 3, 0, 4), (0, 1, 4, 0)],   "bounce", .60, .42, .22),
    "emotion": ((72, 82),    MINOR, [(0, 5, 2, 6), (5, 6, 0, 0), (0, 3, 5, 4)],   "none",   .35, .34, .65),
}


def _t(sec):
    return np.arange(int(sec * SR)) / SR


def _env(n, attack, release):
    e = np.ones(n)
    a, r = min(n, int(attack * SR)), min(n, int(release * SR))
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def _lowpass(x, cutoff):
    """A gentle low-pass filter, done in the frequency domain."""
    f = np.fft.rfft(x)
    hz = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(f / (1 + (hz / cutoff) ** 4), len(x))


def _highpass(x, cutoff):
    return x - _lowpass(x, cutoff)


def _add(buf, at, x, gain=1.0):
    i = int(at * SR)
    if i < 0 or i >= len(buf):
        return
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n] * gain


def _hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


# ---------- instruments ----------
def kick(power=1.0):
    t = _t(.38)
    return np.sin(2 * np.pi * (46 * t + 14 * (1 - np.exp(-t * 28)))) * np.exp(-t * 9) * power


def snare(rng):
    t = _t(.2)
    return (_highpass(rng.standard_normal(len(t)), 1400) * np.exp(-t * 24) * .5 + np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30) * .5)


def hat(rng, length=.05):
    t = _t(length)
    return _highpass(rng.standard_normal(len(t)), 7000) * np.exp(-t * 70) * .35


def pluck(f, sec=.5):
    t = _t(sec)
    x = sum(np.sin(2 * np.pi * f * k * t) * np.exp(-t * (5 + 3 * k)) / k for k in (1, 2, 3, 4))
    return x * _env(len(t), .003, .05)


def pad(freqs, sec):
    t = _t(sec)
    x = np.zeros(len(t))
    for f in freqs:
        for detune in (-.35, 0, .4):          # three slightly different copies sound wide and warm, not like a beep
            for k in (1, 2, 3, 5):
                x += np.sin(2 * np.pi * (f * k + detune * k) * t + k) / (k ** 1.7)
    return x / (3 * len(freqs)) * _env(len(t), min(.5, sec / 4), min(.6, sec / 4))


def bass(f, sec):
    t = _t(sec)
    return np.tanh(1.6 * (np.sin(2 * np.pi * f * t) + .3 * np.sin(4 * np.pi * f * t))) * np.exp(-t * 1.6) * _env(len(t), .005, .04)


# ---------- music ----------
def music(seconds, mood="wonder", seed="x"):
    speeds, scale, progs, drums, g_bass, g_lead, g_pad = MOODS.get(mood) or MOODS["wonder"]
    pick = random.Random(str(seed))
    rng = np.random.default_rng(pick.getrandbits(32))
    beat = 60 / pick.uniform(*speeds)
    root = pick.randint(45, 52)
    prog = pick.choice(progs)
    note = lambda deg, octave=0: _hz(root + 12 * octave + 12 * (deg // 7) + scale[deg % 7])
    motif = [pick.choice([0, 2, 4, 4, 6, 7, 9, None]) for _ in range(8)]
    out = np.zeros(int((seconds + 2) * SR))
    bar, t, n = beat * 4, 0.0, 0
    while t < seconds:
        deg = prog[n % len(prog)]
        full = n >= 1                       # the beat drops after the first bar, right behind the hook
        _add(out, t, pad([note(deg), note(deg + 2), note(deg + 4)], bar * 1.08), g_pad)
        for b in range(4):
            if drums != "none" or b == 0:
                _add(out, t + b * beat, bass(note(deg, -1), beat * .9), g_bass * (1 if b in (0, 2) or full else .4))
        for s in range(8):
            m = motif[(s + (n % 2) * 3) % 8]
            if m is not None and (full or s % 2 == 0):
                _add(out, t + s * beat / 2, pluck(note(deg + m, 1), .45), g_lead * (.9 if s % 4 == 0 else .6))
        for b in range(4):
            at = t + b * beat
            if drums == "pulse":
                _add(out, at, kick(.55), .8)
                _add(out, at + beat * .28, kick(.35), .6)                         # a heartbeat
                for q in range(2):
                    _add(out, at + q * beat / 2, hat(rng), .45)
            elif drums == "trap" and full:
                if b in (0, 2) or (b == 3 and n % 2):
                    _add(out, at + (beat / 2 if b == 2 else 0), kick(), 1)
                if b == 2:
                    _add(out, at, snare(rng), .75)
                steps = pick.choice([4, 4, 6, 8]) if b == 3 else 4
                for q in range(steps):
                    _add(out, at + q * beat / steps, hat(rng), .5)
            elif drums == "bounce" and full:
                _add(out, at, kick(.8), .8)
                if b % 2:
                    _add(out, at, snare(rng), .45)
                _add(out, at + beat / 2, hat(rng), .8)
            elif drums == "soft" and full:
                if b % 2 == 0:
                    _add(out, at, kick(.6), .7)
                _add(out, at + beat / 2, hat(rng), .45)
        t += bar
        n += 1
    out = out[:int(seconds * SR)]
    out = _lowpass(out, 9000) / (np.max(np.abs(out)) + 1e-9)
    fade = min(len(out), int(.35 * SR))
    out[-fade:] *= np.linspace(1, .25, fade)    # stays alive at the end, so the Short loops without a hole
    return np.tanh(out * 1.3)


# ---------- sound effects ----------
def whoosh(rng, sec=.42):
    t = _t(sec)
    x = rng.standard_normal(len(t))
    lo, hi = _lowpass(x, 900), _highpass(_lowpass(x, 6500), 1500)
    mix = np.sin(np.pi * t / sec)
    return (lo * (1 - mix) * .6 + hi * mix) * mix ** 2


def impact(rng, sec=1.1):
    t = _t(sec)
    boom = np.sin(2 * np.pi * (34 * t + 9 * (1 - np.exp(-t * 16)))) * np.exp(-t * 3.6)
    crack = _lowpass(rng.standard_normal(len(t)), 3200) * np.exp(-t * 22)
    return boom + crack * .5


def pop(sec=.11):
    t = _t(sec)
    return np.sin(2 * np.pi * (520 * t + 2600 * t * t)) * np.exp(-t * 34)


def ding(sec=.7):
    t = _t(sec)
    return sum(np.sin(2 * np.pi * f * t) * np.exp(-t * d) for f, d in ((1318, 6), (1976, 8), (2637, 11))) / 3


def riser(rng, sec=1.4):
    t = _t(sec)
    k = t / sec
    return (np.sin(2 * np.pi * (180 * t + 260 * t * k)) * .35 + _highpass(rng.standard_normal(len(t)), 2500) * .4) * k ** 2.4


def effects(seconds, events, seed="x"):
    """events: [(time, name, volume)] -> one track"""
    rng = np.random.default_rng(random.Random(f"fx{seed}").getrandbits(32))
    make = {"whoosh": lambda: whoosh(rng), "impact": lambda: impact(rng), "pop": pop, "ding": ding, "riser": lambda: riser(rng)}
    out = np.zeros(int(seconds * SR))
    for at, name, vol in events:
        x = make[name]()
        x = x / (np.max(np.abs(x)) + 1e-9)
        lead = {"whoosh": .2, "riser": 1.4}.get(name, 0)      # these peak at the cut, so they start before it
        if at - lead < 0:
            x = x[int((lead - at) * SR):]
            lead = at
        _add(out, at - lead, x, vol)
    return np.tanh(out)


def save_wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())
    return path
