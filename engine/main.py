"""One engine cycle. GitHub Actions runs this every hour, 24/7.

1. Apply your dashboard decisions (approve / reject / edits)
2. Upload videos that are approved (or due, in auto mode)
3. Learn: refresh views of posted videos
4. If more videos are due today: analyse trends -> research -> script -> render -> queue
"""
import datetime as dt
import os
import re
import shutil
import subprocess
import time
import traceback
import uuid
from zoneinfo import ZoneInfo

from . import ai, evergreen, memory, story, trends, upload, video
from .util import (DATA, ROOT, control, flush_log, flush_usage, iso, load, log, now_utc,
                   parse_iso, save, tz, yt_units_left)

REPO = os.environ.get("GITHUB_REPOSITORY", "")
POLITICAL_TOPIC = re.compile(r"politic|minister|election|parliament|government|president|prime minister|party|protest|"
                             r"boycott|diplomat|sanction|war\b|army|military|bnp\b|awami|jamaat|"
                             r"নির্বাচন|রাজনীতি|মন্ত্রী|সরকার|সংসদ|বিএনপি|আওয়ামী|জামায়াত", re.I)
RELEASE = "videos"


def gh(*args):
    p = subprocess.run(["gh", *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[-400:])
    return p.stdout


def asset_url(name):
    return f"https://github.com/{REPO}/releases/download/{RELEASE}/{name}"


def ensure_release():
    try:
        gh("release", "view", RELEASE)
    except RuntimeError:
        gh("release", "create", RELEASE, "--title", "Generated videos",
           "--notes", "Videos made by the engine. The dashboard plays them from here.")


def fetch_asset(name):
    dest = ROOT / "work" / "dl"
    dest.mkdir(parents=True, exist_ok=True)
    gh("release", "download", RELEASE, "-p", name, "-D", str(dest), "--clobber")
    return dest / name


def health(ctl):
    h = {
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
        "footage": bool(os.environ.get("PIXABAY_API_KEY") or os.environ.get("PEXELS_API_KEY")),
        "images": bool(os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN")),
        "youtube": all(os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")),
        "facebook": all(os.environ.get(k) for k in ("FB_PAGE_ID", "FB_PAGE_TOKEN")),
        "checked": iso(),
    }
    save("health.json", h)
    missing = [k for k in ("gemini", "footage", "youtube", "facebook") if not h[k]]
    if missing:
        log("setup", "Missing secrets: " + ", ".join(missing), "warn")
    return h


# ---------- 1 + 2: decisions and uploads ----------
def apply_decisions(ctl, videos):
    for vid_id, d in (ctl.get("decisions") or {}).items():
        v = videos.get(vid_id)
        if not v or v["status"] != "waiting":
            continue
        for k in ("title_youtube", "title_facebook", "description", "facebook_caption", "comment"):
            if d.get(k):
                v[k] = d[k]
        if d.get("action") == "approve":
            if ctl.get("approved_post", "schedule") == "now":
                v["status"] = "approved"
                log("approve", f"You approved: {v['title_youtube']}")
            else:
                planned = v.pop("planned_at", None)
                v["status"] = "ready"
                v["post_at"] = planned if planned and (parse_iso(planned) or now_utc()) > now_utc() else post_time(ctl, videos)
                log("approve", f"You approved: {v['title_youtube']}. It will post at the next free posting time",
                    post_at=v["post_at"])
        elif d.get("action") == "reject":
            v["status"] = "rejected"
            log("approve", f"You rejected: {v['title_youtube']}")
            try:
                gh("release", "delete-asset", RELEASE, v["asset"], "-y")
            except Exception:
                pass


NET_ERRORS = re.compile(r"EOF|Broken pipe|Connection|timed out|Remote end closed|reset by peer", re.I)


def _retry_net(call, yt, tries=3):
    """Run a YouTube call; on a dropped or stale connection, reconnect and try again (up to 3 times)."""
    for attempt in range(tries):
        try:
            return call(yt)
        except Exception as e:
            if attempt + 1 == tries or not NET_ERRORS.search(str(e)):
                raise
            log("upload", f"Connection to YouTube dropped ({str(e)[:80]}), reconnecting and trying again", "warn")
            time.sleep(5 * (attempt + 1))
            yt = upload.youtube_client()


def do_uploads(ctl, videos, yt, h):
    now = now_utc()
    due = [v for v in videos.values()
           if (v["status"] == "approved"
               or (v["status"] == "ready" and (parse_iso(v.get("post_at", "")) or now) <= now))
           and (parse_iso(v.get("retry_after", "")) or now) <= now]
    existing = {}
    if due and yt and h["youtube"] and ctl["platforms"].get("youtube"):
        try:
            existing = _retry_net(lambda c: upload.youtube_recent_titles(c), yt)
        except Exception as e:
            log("upload", f"Could not check existing uploads: {e}", "warn")
    scheduled_done = 0
    due.sort(key=lambda v: v.get("post_at") or "")
    for v in due:
        if v["status"] == "ready" and scheduled_done >= 1:
            log("upload", "Another scheduled video is due too: it will post in the next cycle, so they are not all at once")
            break
        same = existing.get(upload.youtube_title(v)) if not v.get("yt_id") else None
        if same:
            v["yt_id"] = same
            log("upload", f"Already on the channel (https://youtu.be/{same}), not uploading again")
            if not (ctl["platforms"].get("facebook") and h["facebook"] and not v.get("fb_id")):
                v["status"] = "posted"
                v["posted"] = iso()
                continue
        try:
            file = fetch_asset(v["asset"])
        except Exception as e:
            log("upload", f"Could not fetch video file for {v['id']}: {e}", "error")
            continue
        thumb = None
        try:
            thumb = fetch_asset(v["asset"].replace(".mp4", "_thumb.jpg"))
        except Exception:
            pass
        ok = False
        if ctl["platforms"].get("youtube") and h["youtube"] and not v.get("yt_id"):
            try:
                v["yt_id"] = _retry_net(lambda c: upload.youtube_upload(c, v, file, thumb,
                                                                       ctl.get("youtube_privacy", "public")), yt)
                v["related"] = related_video(v, videos)
                others = sum(1 for o in videos.values() if o is not v and o["status"] in ("ready", "approved"))
                if yt_units_left() - 1600 * others >= 120:
                    upload.youtube_extras(yt, v, ctl)
                else:
                    log("upload", "Skipped playlist and first comment to keep YouTube units for the next uploads")
                ok = True
            except Exception as e:
                msg = str(e)
                if "uploadLimitExceeded" in msg or "quotaExceeded" in msg:
                    # a daily limit, not a broken video: wait and try again later, never give up on it
                    v["retry_after"] = iso(now + dt.timedelta(hours=3))
                    why = ("YouTube's daily upload limit for this channel" if "uploadLimit" in msg
                           else "YouTube's daily API allowance")
                    log("upload", f"Reached {why}. The video waits and is tried again after {v['retry_after'][11:16]} UTC. "
                                  "Verifying the channel by phone (youtube.com/verify) raises the upload limit.", "warn")
                    break
                v.setdefault("errors", []).append(f"YouTube: {e}")
                log("upload", f"YouTube upload failed: {e}", "error")
        if ctl["platforms"].get("facebook") and h["facebook"] and not v.get("fb_id"):
            try:
                v["fb_id"] = upload.facebook_upload(v, file, ctl.get("facebook_api_version", "v23.0"))
                ok = True
            except Exception as e:
                v.setdefault("errors", []).append(f"Facebook: {e}")
                log("upload", f"Facebook upload failed: {e}", "error")
        if ok or v.get("yt_id") or v.get("fb_id"):
            if ok and v["status"] == "ready":
                scheduled_done += 1
            v["status"] = "posted"
            v["posted"] = iso()
        else:
            v["upload_attempts"] = v.get("upload_attempts", 0) + 1
            if v["upload_attempts"] >= 3:
                v["status"] = "failed"
                log("upload", f"Gave up uploading {v['id']} after 3 tries", "error")


# ---------- 3: learn ----------
def refresh_stats(ctl, videos, yt, h):
    now = now_utc()
    posted = [v for v in videos.values() if v["status"] == "posted"
              and now - (parse_iso(v.get("posted", "")) or now) < dt.timedelta(days=14)
              and now - (parse_iso((v.get("stats") or {}).get("checked", "")) or now - dt.timedelta(days=1)) > dt.timedelta(hours=3)]
    if not posted:
        return
    yts = {}
    if yt and h["youtube"]:
        try:
            yts = upload.youtube_stats(yt, [v["yt_id"] for v in posted if v.get("yt_id")])
        except Exception as e:
            log("learn", f"YouTube stats failed: {e}", "warn")
    for v in posted:
        s = v.setdefault("stats", {})
        if v.get("yt_id") in yts:
            s.update({f"yt_{k}": n for k, n in yts[v["yt_id"]].items()})
        if v.get("fb_id") and h["facebook"]:
            fv = upload.facebook_views(v["fb_id"], ctl.get("facebook_api_version", "v23.0"))
            if fv is not None:
                s["fb_views"] = fv
        s["total_views"] = s.get("yt_views", 0) + s.get("fb_views", 0)
        s["checked"] = iso()
        hist = s.setdefault("history", [])
        hist.append([iso(), s["total_views"]])
        s["history"] = hist[-60:]
    total = sum(v.get("stats", {}).get("total_views", 0) for v in posted)
    log("learn", f"Updated views for {len(posted)} recent videos: {total:,} views in total")


def related_video(v, videos):
    """Our best earlier video on the same kind of topic, linked in the first comment so viewers keep watching."""
    same = [o for o in videos.values() if o.get("yt_id") and o["status"] == "posted" and o["id"] != v["id"]]
    pick = sorted(same, key=lambda o: (o.get("playlist") == v.get("playlist"), ai.score(o), o.get("posted", "")),
                  reverse=True)
    return {"title": pick[0]["title_youtube"], "yt_id": pick[0]["yt_id"]} if pick else None


def learn_notes(videos, ytpop, feedback):
    """What the script writer should learn from: our winners, what viewers say, and high-engagement trending titles."""
    ours = sorted([v for v in videos.values() if v.get("stats")], key=ai.score, reverse=True)[:3]
    hot = sorted(ytpop, key=lambda x: x.get("likes_per_1000_views", 0) + 3 * x.get("comments_per_1000_views", 0),
                 reverse=True)[:6]
    lines = ["LEARN FROM WHAT WORKS (use the style, never copy titles or content):"]
    if ours:
        lines.append("- Our best videos (title -> views): " + "; ".join(
            f'"{v["title_youtube"]}" -> {v["stats"].get("total_views", 0)}' for v in ours))
    if hot:
        lines.append("- Trending titles with the most engaged audiences: " + "; ".join(f'"{x["title"][:80]}"' for x in hot))
    if feedback.get("summary"):
        lines.append(f"- What our viewers say: {feedback['summary']}")
    watched = [v for v in videos.values() if (v.get("stats") or {}).get("yt_avg_pct") is not None]
    if len(watched) >= 3:
        watched.sort(key=lambda v: v["stats"]["yt_avg_pct"], reverse=True)
        lines.append("- Videos people watched longest (% of the video watched): " + "; ".join(
            f'"{v["title_youtube"][:60]}" {v["stats"]["yt_avg_pct"]:.0f}%' for v in watched[:3])
            + ". Watched least: " + "; ".join(f'"{v["title_youtube"][:60]}" {v["stats"]["yt_avg_pct"]:.0f}%'
                                               for v in watched[-2:])
            + ". Copy the hook and pacing of the long-watched ones.")
    for key, label in (("format", "story format"), ("mood", "mood"), ("playlist", "subject")):
        seen = {}
        for v in videos.values():
            if v.get("engine") == 3 and v.get(key) and (v.get("stats") or {}).get("total_views") is not None:
                seen.setdefault(v[key], []).append(v["stats"]["total_views"])
        seen = {k: sorted(x)[len(x) // 2] for k, x in seen.items() if len(x) >= 3}
        if len(seen) >= 2:
            lines.append(f"- Typical views of our new videos by {label}: "
                         + ", ".join(f"{k} {n}" for k, n in sorted(seen.items(), key=lambda t: -t[1])))
    pb = load("playbook.json", {}).get("playbook") or {}
    if pb:
        lines.append("- VIRAL PLAYBOOK (from today's most-viewed Bangla videos; follow it closely):")
        for k, label in (("title_formulas", "Title formulas that go viral"), ("hook_patterns", "Hooks that stop the scroll"),
                         ("do", "Do"), ("avoid", "Avoid"), ("comment_triggers", "Make people comment by")):
            if pb.get(k):
                lines.append(f"  - {label}: " + " | ".join(str(x) for x in pb[k][:8]))
        if pb.get("our_gap"):
            lines.append(f"  - Our biggest gap vs viral videos: {pb['our_gap']}")
    traffic = load("analytics.json", {}).get("traffic")
    if traffic:
        lines.append(f"- Where our views come from: {traffic}")
    return "\n".join(lines) if len(lines) > 1 else ""


def engage(ctl, videos, yt, h):
    """Read comments on our videos, learn from them, and reply to viewers (within a safe daily limit)."""
    if not (yt and h["youtube"] and h["gemini"]) or not ctl.get("reply_comments", True):
        return
    fb = load("feedback.json", {})
    now = now_utc()
    if now - (parse_iso(fb.get("checked", "")) or now - dt.timedelta(days=1)) < dt.timedelta(hours=2):
        return
    recent = sorted([v for v in videos.values() if v.get("yt_id") and v["status"] == "posted"
                     and now - (parse_iso(v.get("posted", "")) or now) < dt.timedelta(days=21)],
                    key=lambda v: v.get("posted", ""), reverse=True)[:8]
    if not recent:
        return
    try:
        if not fb.get("channel_id"):
            fb["channel_id"] = upload.youtube_channel_id(yt)
    except Exception as e:
        log("comments", f"Could not read the channel: {str(e)[:150]}", "warn")
        return
    found = []
    for v in recent:
        try:
            for c in upload.youtube_comments(yt, v["yt_id"], fb["channel_id"]):
                c["video_title"] = v["title_youtube"][:80]
                found.append(c)
        except Exception as e:
            msg = str(e)
            if "404" in msg or "videoNotFound" in msg:
                v["status"] = "removed"
                log("comments", f"\"{v['title_youtube'][:60]}\" is no longer on YouTube (deleted?), marked as removed", "warn")
            elif "403" in msg:
                log("comments", f"Comments are turned off on \"{v['title_youtube'][:60]}\"", "warn")
            else:
                log("comments", f"Could not read comments on one video: {msg[:120]}", "warn")
    fb["checked"] = iso()
    replied = fb.setdefault("replied", {})
    new = [c for c in found if not c["ours"] and not c["answered"] and c["id"] not in replied]
    fb["total_comments"] = sum(1 for c in found if not c["ours"])
    if not new:
        save("feedback.json", fb)
        log("comments", f"No new viewer comments ({fb['total_comments']} on recent videos)")
        return
    new.sort(key=lambda c: c["likes"], reverse=True)
    try:
        res = ai.read_comments(ctl, new[:40], [v["title_youtube"] for v in recent])
    except Exception as e:
        log("comments", f"Could not understand comments: {str(e)[:150]}", "warn")
        save("feedback.json", fb)
        return
    fb["summary"] = res.get("summary") or fb.get("summary", "")
    fb["requests"] = (res.get("requests") or [])[:10]
    log("comments", f"Read {len(new)} new viewer comments", summary=fb["summary"], requests=fb["requests"])
    # replies: daily cap, per-cycle cap, and never eat into the units needed for today's uploads
    today = now.date().isoformat()
    done_today = sum(1 for d in replied.values() if d.startswith(today))
    cap = int(ctl.get("replies_per_day", 15))
    waiting = sum(1 for v in videos.values() if v["status"] in ("ready", "approved", "waiting"))
    budget = yt_units_left() - 1750 * max(1, waiting) - 200
    texts = {r.get("id"): (r.get("reply") or "").strip() for r in res.get("replies", [])}
    sent = 0
    for c in new:
        reply = texts.get(c["id"], "")
        if not reply:
            replied[c["id"]] = "skip " + today
            continue
        if done_today + sent >= cap or sent >= 6 or budget < 50:
            break
        try:
            upload.youtube_reply(yt, c["id"], reply)
            replied[c["id"]] = iso()
            sent += 1
            budget -= 50
            log("comments", f"Replied to {c['author']}", comment=c["text"][:150], reply=reply)
        except Exception as e:
            log("comments", f"Reply failed: {str(e)[:150]}", "warn")
            break
    fb["replied"] = dict(sorted(replied.items(), key=lambda kv: kv[1])[-2000:])
    fb["replies_total"] = fb.get("replies_total", 0) + sent
    save("feedback.json", fb)
    if sent:
        log("comments", f"Replied to {sent} viewers ({done_today + sent}/{cap} today)")


def update_playbook(ctl, videos, yt, h):
    """Once a day: study the most-viewed recent Bangla videos (about 110 API units, only if uploads stay covered)."""
    if not (yt and h["youtube"]):
        return
    pb = load("playbook.json", {})
    now = now_utc()
    if now - (parse_iso(pb.get("checked", "")) or now - dt.timedelta(days=2)) < dt.timedelta(hours=20):
        return
    pac = ZoneInfo("America/Los_Angeles")
    day = now.astimezone(pac).date()
    posted = sum(1 for v in videos.values() if v.get("posted") and parse_iso(v["posted"]).astimezone(pac).date() == day)
    total = int(ctl.get("shorts_per_day", 3)) + int(ctl.get("long_per_day", 1))
    if yt_units_left() - 1600 * max(0, total - posted) < 230:
        return                          # keep the units for today's uploads; try after the next reset
    pb["checked"] = iso()
    try:
        vids = trends.viral_videos(yt, ctl["region"], "bn")
        ours = [{"title": v["title_youtube"], "type": v["type"], "views": (v.get("stats") or {}).get("total_views", 0),
                 "watched_pct": (v.get("stats") or {}).get("yt_avg_pct"), "subs": (v.get("stats") or {}).get("yt_subs")}
                for v in sorted(videos.values(), key=lambda v: v.get("posted") or "", reverse=True)
                if v["status"] == "posted"][:15]
        pb["playbook"] = ai.viral_playbook(ctl, vids, ours)
        pb["top"] = [{k: x[k] for k in ("title", "channel", "format", "seconds", "views", "views_per_hour")}
                     for x in vids[:15]]
        log("learn", f"Studied {len(vids)} viral videos: {(pb['playbook'] or {}).get('summary', '')[:200]}",
            gap=(pb["playbook"] or {}).get("our_gap"))
    except Exception as e:
        log("learn", f"Viral video study failed: {str(e)[:200]}", "warn")
    save("playbook.json", pb)


TRAFFIC_NAMES = {"SHORTS": "Shorts feed", "YT_SEARCH": "YouTube search", "RELATED_VIDEO": "suggested videos",
                 "SUBSCRIBER": "subscribers", "EXT_URL": "links outside YouTube", "YT_CHANNEL": "channel page",
                 "BROWSE": "home page", "PLAYLIST": "playlists", "NOTIFICATION": "notifications",
                 "NO_LINK_OTHER": "direct or unknown", "YT_OTHER_PAGE": "other YouTube pages", "HASHTAGS": "hashtag pages",
                 "END_SCREEN": "end screens", "SOUND_PAGE": "sound pages"}


def learn_analytics(ctl, videos, h):
    """Every 6 hours: watch time, % watched, subscribers gained per video and where views come from."""
    if not h["youtube"]:
        return
    an = load("analytics.json", {})
    now = now_utc()
    wait = 12 if an.get("error") else 6
    if now - (parse_iso(an.get("checked", "")) or now - dt.timedelta(days=1)) < dt.timedelta(hours=wait):
        return
    an["checked"] = iso()
    posted = {v["yt_id"]: v for v in videos.values() if v.get("yt_id") and v["status"] == "posted"}
    if not posted:
        save("analytics.json", an)
        return
    start = min(parse_iso(v["posted"]) for v in posted.values() if v.get("posted")).date().isoformat()
    end = now.date().isoformat()
    try:
        ya = upload.analytics_client()
        rows = upload.video_analytics(ya, list(posted), start, end)
        an["traffic"] = {TRAFFIC_NAMES.get(k, k): n for k, n in upload.channel_traffic(ya, start, end).items()}
        an["totals"] = upload.channel_totals(ya, start, end)
        an.pop("error", None)
    except Exception as e:
        msg = str(e)
        an["error"] = ("not connected yet: run tools/connect_analytics.py" if "insufficient" in msg.lower()
                       or "403" in msg or "scope" in msg.lower() else msg[:200])
        log("learn", f"YouTube Analytics unavailable ({an['error'][:120]})", "warn")
        save("analytics.json", an)
        return
    for vid, r in rows.items():
        s = posted[vid].setdefault("stats", {})
        s.update({"yt_avg_pct": round(float(r.get("averageViewPercentage", 0)), 1),
                  "yt_avg_sec": round(float(r.get("averageViewDuration", 0)), 1),
                  "yt_minutes": round(float(r.get("estimatedMinutesWatched", 0)), 1),
                  "yt_subs": int(r.get("subscribersGained", 0)) - int(r.get("subscribersLost", 0)),
                  "yt_shares": int(r.get("shares", 0))})
    an["videos"] = len(rows)
    save("analytics.json", an)
    log("learn", f"YouTube Analytics: {len(rows)} videos, {an['totals'].get('views', 0)} views, "
                 f"{an['totals'].get('subscribersGained', 0)} subscribers gained since {start}",
        traffic=an["traffic"])


# ---------- 4: generate ----------
def next_job(ctl, videos):
    zone = tz(ctl)
    local = now_utc().astimezone(zone)
    # the engine's "day" is YouTube's upload-allowance day (it resets at midnight Pacific = 2 PM in Dhaka),
    # so every reset's full allowance gets used
    pac = ZoneInfo("America/Los_Angeles")
    yday = now_utc().astimezone(pac).date()
    in_day = lambda v: parse_iso(v["created"]).astimezone(pac).date() == yday
    today = [v for v in videos.values() if in_day(v) and v["status"] not in ("rejected", "failed", "removed")]
    waiting = [v for v in videos.values() if v["status"] in ("waiting", "ready", "approved")]
    if len(waiting) >= int(ctl.get("max_waiting", 6)):
        log("plan", f"{len(waiting)} videos are already waiting to be posted, not making more yet")
        return None
    shorts = sum(1 for v in today if v["type"] == "short")
    longs = sum(1 for v in today if v["type"] == "long")
    want_s, want_l = int(ctl.get("shorts_per_day", 3)), int(ctl.get("long_per_day", 1))
    total = want_s + want_l
    if shorts + longs >= total:
        rej = sum(1 for v in videos.values() if v["status"] == "rejected" and in_day(v))
        log("plan", f"Today's target reached ({shorts} shorts, {longs} long"
                    + (f"; {rej} rejected ones were already replaced" if rej else "") + "). Next videos after YouTube's daily reset.")
        return None
    if any((parse_iso(v.get("retry_after", "")) or now_utc()) > now_utc() for v in videos.values()
           if v["status"] in ("ready", "approved")):
        log("plan", "A finished video is waiting for YouTube's upload limit to reset, not making more yet")
        return None
    kind = "long" if longs < want_l and (local.hour >= 8 or shorts >= want_s) else ("short" if shorts < want_s else "long")
    force = os.environ.get("FORCE") == "true"
    if asap(ctl):
        # fast mode: no fixed posting times. Make a video as soon as the spacing allows, and post it the moment it is
        # ready, so we are early on fresh trends. Night hours are skipped (few viewers), and the day's videos are
        # spread over the hours left until YouTube's daily reset.
        q0, q1 = (ctl.get("quiet_hours") or [1, 7])[:2]
        quiet = lambda t: q0 <= t.astimezone(zone).hour < q1
        if quiet(now_utc()) and not force:
            log("plan", f"Night hours ({q0}:00-{q1}:00), few viewers: next video after {q1}:00")
            return None
        reset = dt.datetime.combine(yday + dt.timedelta(days=1), dt.time(0), tzinfo=pac)
        step, t, awake = dt.timedelta(minutes=10), now_utc(), 0
        while t < reset:
            awake += 0 if quiet(t) else 1
            t += step
        left = total - shorts - longs
        gap = min(float(ctl.get("max_gap_hours", 1.5)), max(float(ctl.get("min_gap_hours", 0.75)), awake / 6 / left))
        last = max((parse_iso(v["created"]) for v in videos.values()
                    if v["status"] not in ("rejected", "failed", "removed")), default=None)
        if last and now_utc() - last < dt.timedelta(hours=gap) and not force:
            if now_utc() - last >= dt.timedelta(minutes=30) and trend_radar(ctl):
                return kind
            nxt = (last + dt.timedelta(hours=gap)).astimezone(zone)
            log("plan", f"Fast mode: next {kind} video from {nxt:%H:%M} ({left} still to make before the 2 PM reset, "
                        f"one every {gap:.1f} h)")
            return None
        return kind
    # just in time: make each video shortly before its posting time, so the trend is still fresh when it goes live
    slot = parse_iso(post_time(ctl, videos))
    lead = dt.timedelta(minutes=int(ctl.get("lead_minutes", 100 if kind == "long" else 70)))
    if slot - now_utc() > lead and os.environ.get("FORCE") != "true":
        log("plan", f"Next posting time is {slot.astimezone(zone):%H:%M}. The {kind} video for it will be made from "
                    f"{(slot - lead).astimezone(zone):%H:%M}, so its topic is fresh ({total - shorts - longs} still to make today)")
        return None
    last = max((parse_iso(v["created"]) for v in videos.values()), default=None)
    if last and now_utc() - last < dt.timedelta(minutes=35) and os.environ.get("FORCE") != "true":
        log("plan", "A video was made in the last 35 minutes, waiting a little")
        return None
    return kind


def trend_radar(ctl):
    """Between videos, watch Google Trends every cycle: a brand-new trend (started in the last 3 hours, not seen
    before, among the biggest right now) is made at once instead of waiting for the normal gap."""
    gt = trends.google_trends(ctl["region"])
    if not gt:
        return False
    radar = load("radar.json", {})
    seen = set(radar.get("seen", []))
    first = not seen
    now = now_utc()
    top = sorted(x["searches"] for x in gt)[len(gt) // 2]          # median size of today's trends
    fresh = [x for x in gt if x["title"].lower() not in seen and x["searches"] >= max(200, top)
             and (parse_iso(x.get("started", "")) or now - dt.timedelta(days=1)) > now - dt.timedelta(hours=3)
             and not POLITICAL_TOPIC.search(x["title"] + " " + " ".join(x.get("news", [])))]
    radar["seen"] = sorted(seen | {x["title"].lower() for x in gt})[-300:]
    if fresh and not first:
        radar["breakout"] = {"title": fresh[0]["title"], "at": iso()}
    radar["checked"] = iso()
    save("radar.json", radar)
    if fresh and not first:
        log("plan", f"Breakout trend just appeared: \"{fresh[0]['title']}\" ({fresh[0]['searches']:,}+ searches). "
                    "Making a video now to be first", new=[x["title"] for x in fresh[:3]])
        return True
    return False


def asap(ctl):
    """Auto mode posts each video the moment it is ready (default), unless "auto_posting" is "slots"."""
    return ctl.get("mode") == "auto" and ctl.get("auto_posting", "asap") == "asap"


def boost_today(ctl):
    """A one-day boost from control.json: {"date": "YYYY-MM-DD", "post_hours": [...], "gap_hours": 0.75}."""
    b = ctl.get("boost") or {}
    return b.get("date") == now_utc().astimezone(tz(ctl)).date().isoformat()


def post_time(ctl, videos):
    zone = tz(ctl)
    local = now_utc().astimezone(zone)
    grace = dt.timedelta(minutes=int(ctl.get("catchup_minutes", 90)))
    taken = {v.get("post_at") or v.get("planned_at") for v in videos.values()
             if (v.get("post_at") or v.get("planned_at")) and v["status"] not in ("rejected", "failed", "removed")}
    for add in range(0, 3):
        day = local.date() + dt.timedelta(days=add)
        b = ctl.get("boost") or {}
        hours = b.get("post_hours") if b.get("date") == day.isoformat() and b.get("post_hours") else ctl.get("post_hours")
        for hr in sorted(hours or [18]):
            h = float(hr)   # hours may be fractional: 14.5 = 14:30
            t = dt.datetime(day.year, day.month, day.day, int(h), int(round((h % 1) * 60)), tzinfo=zone)
            # a slot missed by up to 90 minutes (e.g. a video was removed or Gemini was busy) is still used: post ASAP
            if t > local - grace and iso(t.astimezone(dt.timezone.utc)) not in taken:
                return iso(t.astimezone(dt.timezone.utc))
    return iso()


_STOP = {"the", "and", "of", "in", "a", "to", "for", "vs", "s", "his", "her", "its", "is", "on", "with", "how", "why"}


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+|[\u0980-\u09ff]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


_GENERIC = {"bangladesh", "india", "pakistan", "england", "australia", "cricket", "football", "premier", "league", "world", "series",
            "test", "team", "bollywood", "hollywood", "marvel", "khan", "match", "final", "india's", "tigers", "ipl", "fifa", "asia"}


def _names(text):
    return {w.lower() for w in re.findall(r"\b[A-Z][a-z]{3,}\b", text or "")} - _GENERIC


def is_repeat(cand, past):
    """Same subject as a recent video? Gemini rewords topics, so compare the trend name and shared key words."""
    ct, cw = (cand.get("trend") or "").lower().strip(), _words(cand.get("topic", "") + " " + (cand.get("trend") or ""))
    for p in past:
        pt = (p.get("trend") or "").lower().strip()
        if ct and pt and (ct == pt or ct in pt or pt in ct):
            return True
        if _names(cand.get("topic", "")) & _names(p.get("topic", "")):   # same person/club/film in the last 3 days
            return True
        pw = _words(p.get("topic", "") + " " + (p.get("trend") or ""))
        if cw and pw and len(cw & pw) >= 2 and len(cw & pw) / min(len(cw), len(pw)) >= 0.4:
            return True
    return False


CREATOR_QUERIES = ["বাংলাদেশি ইউটিউবার", "Bangladeshi YouTuber", "বাংলাদেশি কনটেন্ট ক্রিয়েটর", "টিকটকার বাংলাদেশ",
                   "ইউটিউবার বিতর্ক", "ইউটিউবার সাফল্য সিলভার প্লে বাটন", "Bangladeshi content creator award"]


def creator_slot(ctl, videos):
    """Every 3rd video of the day (up to creator_per_day, default 3) is about a Bangladeshi creator."""
    want = int(ctl.get("creator_per_day", 3))
    if want <= 0:
        return False
    pac = ZoneInfo("America/Los_Angeles")
    day = now_utc().astimezone(pac).date()
    today = [v for v in videos.values() if parse_iso(v["created"]).astimezone(pac).date() == day
             and v["status"] not in ("rejected", "failed", "removed")]
    done = sum(1 for v in today if v.get("creator"))
    return done < want and len(today) % 3 == 1


def creator_candidates(ctl, past, recent):
    seen, news = set(), []
    for q in CREATOR_QUERIES:
        for n in trends.google_news(q, ctl["region"], limit=6, days=7, quiet=True):
            if n["title"] not in seen:
                seen.add(n["title"])
                news.append(n)
    log("analyse", f"Creator slot: {len(news)} recent headlines about Bangladeshi creators",
        headlines=[n["title"] for n in news[:6]])
    if len(news) < 3:
        return None
    return ai.rank_creators(ctl, news[:60], recent)


def evergreen_slot(ctl, videos):
    """About half of the day's Shorts are timeless amazing true stories instead of today's trends."""
    want = int(ctl.get("evergreen_per_day", 3))
    day = now_utc().astimezone(ZoneInfo("America/Los_Angeles")).date()
    today = [v for v in videos.values() if parse_iso(v["created"]).astimezone(ZoneInfo("America/Los_Angeles")).date() == day
             and v["status"] not in ("rejected", "failed", "removed")]
    return sum(1 for v in today if v.get("evergreen")) < want and len(today) % 2 == 0


def evergreen_story(ctl, videos):
    """-> (idea, script) for an unusual true story, or (None, None)"""
    done = evergreen.done_titles()
    ideas = evergreen.ideas(done)
    if not ideas:
        return None, None
    for c in story.rank_evergreen(ctl, ideas, videos)[:4]:
        if POLITICAL_TOPIC.search(c["title"] + " " + c["topic"]):
            continue
        facts = evergreen.article(c["title"])
        if len(facts) < 700:
            continue                       # too little is known to tell a real story
        log("evergreen", f"Trying \"{c['title']}\" (score {c.get('score')}): {c['topic']}")
        script = story.write_short(ctl, c, facts, videos, learn_notes(videos, [], load("feedback.json", {})),
                                   trends.yt_suggest(c["title"], ctl["region"], "en")[:6])
        evergreen.mark_done(c["title"])
        if script:
            script["article"] = c["title"]
            return {**c, "trend": c["title"], "evergreen": True}, script
    return None, None


def background(pick):
    """Known facts about the subject of a trend: headlines alone gave the writer nothing to tell."""
    name = pick.get("query") or pick.get("trend") or pick["topic"]
    for title in trends.wiki_find(name) or trends.wiki_find(pick["topic"]):
        text = evergreen.article(title, 3500)
        if len(text) > 400:
            return f"\n\nBackground from Wikipedia, article \"{title}\" (use only if it is really about this subject):\n{text}"
    return ""


def generate(ctl, videos, yt, kind):
    if kind == "short" and evergreen_slot(ctl, videos):
        try:
            pick, script = evergreen_story(ctl, videos)
            if pick:
                return publish(ctl, videos, kind, pick, script)
            log("evergreen", "No evergreen story worked out, using a trend", "warn")
        except Exception as e:
            log("evergreen", f"Evergreen story failed ({type(e).__name__}: {str(e)[:150]}), using a trend", "warn")
    pick, script = trend_story(ctl, videos, yt, kind)
    if pick:
        publish(ctl, videos, kind, pick, script)


def trend_story(ctl, videos, yt, kind):
    """-> (idea, script) about something people talk about right now, or (None, None)"""
    recent = [v["topic"] for v in sorted(videos.values(), key=lambda v: v["created"])[-40:]]
    past = [v for v in videos.values() if v.get("status") != "failed"
            and (parse_iso(v.get("created", "")) or now_utc()) > now_utc() - dt.timedelta(days=3)]
    log("analyse", "Scanning trends", region=ctl["region"])
    gt = trends.google_trends(ctl["region"])
    yp = trends.youtube_popular(yt, ctl["region"])
    if not gt and not yp:
        raise RuntimeError("No trend data available this hour")
    feedback = load("feedback.json", {})
    wiki = trends.wiki_top("bn") if ctl.get("language", "Bangla").lower().startswith("bang") else []
    demand = trends.search_demand([t["title"] for t in gt[:12]], ctl["region"])
    pbk = load("playbook.json", {}).get("playbook") or {}
    ranked = None
    if creator_slot(ctl, videos):
        try:
            ranked = creator_candidates(ctl, past, recent)
        except Exception as e:
            log("analyse", f"Creator slot failed ({str(e)[:120]}), using normal trends", "warn")
    if not (ranked or {}).get("candidates"):
        ranked = ai.rank_trends(ctl, gt, yp, list(videos.values()), recent, feedback, demand,
                                {k: pbk.get(k) for k in ("summary", "hot_topic_types", "our_gap")} if pbk else None, wiki)
    cands = [c for c in ranked.get("candidates", []) if isinstance(c, dict) and c.get("topic")]   # one idea without a topic stopped a whole cycle (26 Dec)
    analysis = {"time": iso(), "run": os.environ.get("GITHUB_RUN_ID", "local"), "summary": ranked.get("summary", ""),
                "google_trends": gt[:20], "youtube_trending": yp[:20], "candidates": cands, "made": kind}
    titles = [t["title"].lower().strip() for t in gt + yp + wiki]

    def grounded(c):
        tr = (c.get("trend") or "").lower().strip()
        return c.get("creator") or bool(tr) and any(tr == t or tr in t or t in tr for t in titles)

    for c in cands:
        c["from_trends"] = grounded(c)
    dropped = [c["topic"] for c in cands if not c["from_trends"]]
    if dropped:
        log("analyse", f"Dropped {len(dropped)} ideas that were not in the trend data", "warn", ideas=dropped)
    for c in cands:
        if POLITICAL_TOPIC.search(" ".join(str(c.get(k, "")) for k in ("trend", "topic", "angle", "why"))):
            c["risk"] = "high"
            c["skipped"] = "political"
    valid = [ai.adjust_score(c) for c in cands if c["from_trends"] and c.get("risk") != "high" and c["topic"] not in recent
             and not is_repeat(c, past)]
    valid.sort(key=lambda c: -(c.get("score") or 0))   # stable: gaming sinks, sports/Bollywood rise
    bo = load("radar.json", {}).get("breakout") or {}
    first = []
    if bo and now_utc() - (parse_iso(bo.get("at", "")) or now_utc() - dt.timedelta(days=1)) < dt.timedelta(minutes=40):
        first = [c for c in valid if bo["title"].lower() in (c.get("trend") or "").lower()
                 or (c.get("trend") or "").lower() in bo["title"].lower()]
        if first:   # the radar woke us for this trend: make it first
            valid = first + [c for c in valid if c not in first]
            log("analyse", f"Breakout trend first: {first[0]['topic']}")
    order = [c for c in valid if c.get("best_format") == kind] + [c for c in valid if c.get("best_format") != kind]
    order = first + [c for c in order if c not in first]
    script = pick = None
    for c in order[:5]:
        log("analyse", f"Checking \"{c['topic']}\" (score {c.get('score')}, trend: {c.get('trend')})")
        facts = ai.research(ctl, c["topic"], c.get("angle", ""), trends.google_news, query=c.get("query") or c.get("trend"))
        if not facts:
            log("research", f"No recent news found for \"{c.get('trend')}\", trying the next idea", "warn")
            continue
        facts += background(c)
        log("research", "Fact sheet ready for the script", facts=facts[:800])
        searches = list(dict.fromkeys(trends.yt_suggest(c.get("trend") or c["topic"], ctl["region"], "bn")
                                      + trends.yt_suggest(c["topic"][:50], ctl["region"], "en")))[:15]
        if searches:
            log("research", "What people search on YouTube about it", searches=searches)
        if c.get("creator"):
            c["angle"] = (c.get("angle", "") + " | SAFETY: a Bangladeshi creator story (" + str(c.get("kind")) +
                          "). Use only facts in the fact sheet; neutral and fair tone, no accusations, no private life, "
                          "no insults; for a controversy give both sides' public statements; end with a question to viewers.")
        notes = learn_notes(videos, yp, feedback)
        script = (story.write_short(ctl, c, facts, videos, notes, searches) if kind == "short"
                  else ai.write_script(ctl, c, kind, facts, notes, searches))
        if script:                         # None: only headlines, no story. Better the next idea than an empty video.
            pick = c
            break
    analysis["chosen"] = pick["topic"] if pick else None
    save("trends.json", analysis)
    if not pick:
        log("analyse", "No trend with a real story this hour. Will try again next cycle.", "warn")
        return None, None
    log("analyse", f"Chose \"{pick['topic']}\" for a {kind} video (score {pick.get('score')})",
        why=pick.get("why"), audience=pick.get("audience"))
    return pick, script


def publish(ctl, videos, kind, pick, script):
    """Render the script, store the file and queue it for posting."""
    log("script", f"Script ready: {len(script.get('scenes', []))} scenes, {script.get('format', kind)}", title=script.get("title_youtube"))
    vid_id = now_utc().strftime("%Y%m%d-%H%M") + "-" + uuid.uuid4().hex[:4]
    out = video.make_video(vid_id, kind, script, ctl)
    memory.remember(out["shown"])
    if os.environ.get("PREVIEW"):
        return out                         # a test video: nothing is stored or posted
    ensure_release()
    name = f"{vid_id}.mp4"
    tname = f"{vid_id}_thumb.jpg"
    shutil.copy(out["thumb"], out["file"].parent / tname)
    gh("release", "upload", RELEASE, str(out["file"]), str(out["file"].parent / tname), "--clobber")
    shutil.copy(out["thumb_small"], DATA / "thumbs" / f"{vid_id}.jpg")

    v = {
        "id": vid_id, "type": kind, "created": iso(), "topic": pick["topic"], "trend": pick.get("trend"), "angle": pick.get("angle"),
        "score": pick.get("score"), "creator": bool(pick.get("creator")), "evergreen": bool(pick.get("evergreen")),
        "format": script.get("format", ""), "mood": out["mood"], "voice": out["voice"], "shots": out["shots"], "engine": 3, "why": pick.get("why"), "audience": pick.get("audience"),
        "title_youtube": script.get("title_youtube", pick["topic"]),
        "title_facebook": script.get("title_facebook") or script.get("title_youtube", pick["topic"]),
        "description": build_description(ctl, script, kind, out.get("chapters", []), videos),
        "facebook_caption": script.get("facebook_caption", ""),
        "title_options": script.get("title_options", []), "hook_text": script.get("hook_text", ""),
        "title_english": script.get("title_english", ""), "description_english": script.get("description_english", ""),
        "comment": script.get("comment", ""), "playlist": script.get("playlist", ""),
        "tags": script.get("tags", []), "hashtags": script.get("hashtags", []),
        "thumbnail_text": script.get("thumbnail_text", ""), "category_id": script.get("category_id", "24"),
        "narration": " ".join(s.get("narration", "") for s in script.get("scenes", [])),
        "seconds": out["seconds"], "credits": out["credits"], "ai_images": out.get("ai_images", 0), "real_photos": out.get("real_photos", 0), "video_clips": out.get("video_clips", 0), "asset": name,
        "url": asset_url(name), "thumb": asset_url(tname),
    }
    if ctl.get("mode") == "auto":
        v["status"] = "ready"
        v["post_at"] = iso() if asap(ctl) else post_time(ctl, videos)
        log("plan", "Auto mode: posting right now, while the trend is fresh" if asap(ctl)
            else f"Auto mode: will post at {v['post_at']}")
    else:
        v["status"] = "waiting"
        v["planned_at"] = post_time(ctl, videos)
        log("plan", f"Waiting for your approval in the dashboard (planned for {v['planned_at'][11:16]} UTC)")
    videos[vid_id] = v


def build_description(ctl, script, kind, chapters, videos):
    bangla = str(ctl.get("language", "")).lower().startswith("bang")
    parts = [(script.get("description_body") or script.get("description") or "").strip()]
    if kind == "long":
        ch = []
        for sec, title in chapters:
            if not ch:
                ch.append((0, title))
            elif sec - ch[-1][0] >= 10:
                ch.append((sec, title))
        if len(ch) >= 3:
            parts.append(("অধ্যায়" if bangla else "Chapters") + "\n" +
                         "\n".join(f"{s // 60}:{s % 60:02d} {t}" for s, t in ch))
    handle = (ctl.get("channel_handle") or "").strip()
    if handle:
        parts.append(("🔔 প্রতিদিনের ট্রেন্ড আপডেট পেতে সাবস্ক্রাইব করুন: " if bangla else "🔔 Subscribe for daily trends: ")
                     + f"https://www.youtube.com/{handle}?sub_confirmation=1")
    recent = [v for v in sorted(videos.values(), key=lambda v: v.get("posted", ""), reverse=True)
              if v.get("yt_id") and v.get("status") == "posted"][:2]
    if recent:
        parts.append(("▶️ আরও দেখুন:" if bangla else "▶️ Watch next:") + "\n" +
                     "\n".join(f"{v['title_youtube']}: https://youtu.be/{v['yt_id']}" for v in recent))
    return "\n\n".join(p for p in parts if p)


def prune(videos):
    keep = dict(sorted(videos.items())[-300:])
    names = {f"{k}.jpg" for k in keep}
    for p in (DATA / "thumbs").glob("*.jpg"):
        if p.name not in names:
            p.unlink()
    return keep


def main():
    ctl = control()
    log("start", f"Engine cycle started ({'running' if ctl['running'] else 'manual run'}, {ctl['mode']} mode)")
    h = health(ctl)
    videos = load("videos.json", {})
    yt = None
    try:
        yt = upload.youtube_client() if h["youtube"] else None
    except Exception as e:
        log("setup", f"YouTube login failed: {e}", "error")
    try:
        apply_decisions(ctl, videos)
        do_uploads(ctl, videos, yt, h)
        refresh_stats(ctl, videos, yt, h)
        learn_analytics(ctl, videos, h)
        update_playbook(ctl, videos, yt, h)
        engage(ctl, videos, yt, h)
        if not (h["gemini"] and h["footage"]):
            log("plan", "Add the Gemini key and a Pixabay (or Pexels) key to start making videos", "warn")
        else:
            kind = next_job(ctl, videos)
            if kind:
                generate(ctl, videos, yt, kind)
                if ctl.get("mode") == "auto":
                    # making the video takes 10-30 minutes: open a fresh YouTube connection for the upload
                    yt = upload.youtube_client() if h["youtube"] else None
                    do_uploads(ctl, videos, yt, h)
    except Exception as e:
        log("error", f"{type(e).__name__}: {e}", "error", trace=traceback.format_exc()[-1500:])
    finally:
        save("videos.json", prune(videos))
        log("end", "Cycle finished")
        flush_log()
        flush_usage(ctl)
        save("status.json", {"last_run": iso(), "run": os.environ.get("GITHUB_RUN_ID", "local")})


if __name__ == "__main__":
    main()
