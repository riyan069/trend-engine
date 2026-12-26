"""Shared helpers: state files, control settings, logging and usage (credits) tracking."""
import json
import os
import re
import time
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
# settings and data live in a private repository when DATA_DIR points at its checkout, else in this one
DATA_ROOT = Path(os.environ["DATA_DIR"]).resolve() if os.environ.get("DATA_DIR") else ROOT
DATA = DATA_ROOT / "data"
WORK = ROOT / "work"
DATA.mkdir(exist_ok=True)
(DATA / "thumbs").mkdir(exist_ok=True)
WORK.mkdir(exist_ok=True)

RUN_ID = os.environ.get("GITHUB_RUN_ID", "local")
STARTED = time.time()

DEFAULT_CONTROL = {
    "running": False,
    "mode": "approval",
    "region": "BD",
    "language": "Bangla",
    "voice": "bn-BD-NabanitaNeural",
    "voice_engine": "gemini",
    "gemini_voice": "Puck",
    "visual_style": "ai",
    "shorts_per_day": 3,
    "long_per_day": 0,
    "long_minutes": 6,
    "post_hours": [9, 13, 18, 21],
    "timezone": "Asia/Dhaka",
    "platforms": {"youtube": True, "facebook": True},
    "youtube_privacy": "public",
    "avoid": "",
    "max_waiting": 6,
    "gemini_model": "gemini-flash-latest",
    "facebook_api_version": "v23.0",
    "decisions": {},
}


def load(name, default):
    p = DATA / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save(name, obj):
    p = DATA / name
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def control():
    try:
        c = json.loads((DATA_ROOT / "control.json").read_text(encoding="utf-8"))
    except Exception:
        c = {}
    out = dict(DEFAULT_CONTROL)
    out.update(c)
    return out


def tz(ctl):
    try:
        return ZoneInfo(ctl.get("timezone") or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def iso(d=None):
    return (d or now_utc()).isoformat(timespec="seconds")


def parse_iso(s):
    try:
        return dt.datetime.fromisoformat(s)
    except Exception:
        return None


# ---------- live log ----------
_events = []


def scrub(text):
    """The log is public: remove any API key that an error message (for example a failed web address) may contain."""
    for k, v in os.environ.items():
        if len(v) >= 12 and re.search(r"KEY|TOKEN|SECRET", k):
            text = text.replace(v, "***")
    return text


def log(step, msg, level="info", **detail):
    ev = {"t": iso(), "run": RUN_ID, "step": step, "level": level, "msg": scrub(str(msg))}
    if detail:
        ev["detail"] = json.loads(scrub(json.dumps(detail, ensure_ascii=False, default=str)))
    _events.append(ev)
    line = f"[{level.upper():5}] {step}: {ev['msg']}" + (f" {ev['detail']}" if detail else "")
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode(), flush=True)


def flush_log():
    old = load("log.json", [])
    save("log.json", (old + _events)[-1000:])


# ---------- usage / credits ----------
FREE_LIMITS = {
    "gemini_calls": 250,      # typical free-tier requests per day for Flash models
    "yt_units": 10000,        # YouTube Data API daily quota
    "pexels_calls": 4800,     # 200 per hour
    "pixabay_calls": 2400,    # 100 per minute; kept conservative
    "cf_images": 100,         # Cloudflare Workers AI: 10,000 free neurons/day, about 100 pictures
    "tts_chars": None,        # Edge voices: no published limit
    "fb_calls": 4800,         # Graph API: ~200 per user per hour
}
_usage = {}


def use(key, n=1):
    _usage[key] = _usage.get(key, 0) + n


def yt_quota_day():
    """YouTube resets the daily API allowance at midnight Pacific time (2 PM in Dhaka)."""
    return now_utc().astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()


def yt_units_left():
    """YouTube API units still free until the next reset, counting this cycle's use so far."""
    q = load("usage.json", {}).get("yt_quota") or {}
    used = (q.get("units", 0) if q.get("day") == yt_quota_day() else 0) + _usage.get("yt_units", 0)
    return FREE_LIMITS["yt_units"] - used


def flush_usage(ctl):
    u = load("usage.json", {"days": {}, "totals": {}})
    day = now_utc().astimezone(tz(ctl)).date().isoformat()
    d = u["days"].setdefault(day, {})
    _usage["runs"] = 1
    _usage["minutes"] = round((time.time() - STARTED) / 60, 2)
    for k, v in _usage.items():
        d[k] = round(d.get(k, 0) + v, 2)
        u["totals"][k] = round(u["totals"].get(k, 0) + v, 2)
    q = u.get("yt_quota") or {}
    if q.get("day") != yt_quota_day():
        q = {"day": yt_quota_day(), "units": 0}
    q["units"] = q.get("units", 0) + _usage.get("yt_units", 0)
    u["yt_quota"] = q
    u["days"] = dict(sorted(u["days"].items())[-60:])
    u["limits"] = FREE_LIMITS
    u["cost_usd"] = 0
    save("usage.json", u)
