"""What we already showed viewers: every clip and photo used in a finished video, so the next videos look different.

Before this file existed, used clips were remembered only inside one video. Two cricket videos asked Pixabay the same
question, got the same top answers, and viewers saw the same clips again and again.
"""
import datetime as dt

from .util import iso, load, now_utc, parse_iso, save

FILE = "used_media.json"
KEEP_DAYS = 60


def _seed_from_log():
    """First run: read the clips approved for recent videos from the engine's own log."""
    out = {}
    for ev in load("log.json", []):
        for ids in ((ev.get("detail") or {}).get("approved") or {}).values():
            for x in ids:
                out[str(x)] = ev.get("t") or iso()
    return out


def _all():
    data = load(FILE, None)
    return data if isinstance(data, dict) else _seed_from_log()


def recent(days=KEEP_DAYS):
    """Ids of clips and photos shown in the last `days` days."""
    since = now_utc() - dt.timedelta(days=days)
    return {k for k, t in _all().items() if (parse_iso(t) or now_utc()) > since}


def remember(ids):
    """Call this only when a video is finished: a failed render has shown nobody anything."""
    data = _all()
    now = iso()
    data.update({str(x): now for x in ids if x})
    since = now_utc() - dt.timedelta(days=KEEP_DAYS)
    save(FILE, {k: t for k, t in data.items() if (parse_iso(t) or now_utc()) > since})
