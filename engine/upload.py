"""Uploads and stats: YouTube Data API and Facebook Graph API (Page videos and Reels)."""
import os
import requests

from .util import log, use

YT_SCOPES = None  # use whatever scopes the saved login was granted


def _creds():
    cid, sec, tok = (os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
    if not (cid and sec and tok):
        return None
    from google.oauth2.credentials import Credentials
    return Credentials(None, refresh_token=tok, token_uri="https://oauth2.googleapis.com/token",
                       client_id=cid, client_secret=sec, scopes=YT_SCOPES)


def youtube_client():
    creds = _creds()
    if not creds:
        return None
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def analytics_client():
    """YouTube Analytics (needs the login from tools/connect_analytics.py). Has its own free quota."""
    creds = _creds()
    if not creds:
        return None
    from googleapiclient.discovery import build
    return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)


VIDEO_METRICS = ("views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                 "subscribersGained,subscribersLost,likes,shares,comments")


def video_analytics(ya, ids, start, end):
    """Per-video watch time, % watched, subscribers gained and shares (data is 1-3 days behind)."""
    out = {}
    for i in range(0, len(ids), 50):
        res = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, metrics=VIDEO_METRICS,
                                 dimensions="video", filters="video==" + ",".join(ids[i:i + 50]),
                                 maxResults=200, sort="-views").execute()
        cols = [h["name"] for h in res.get("columnHeaders", [])]
        for row in res.get("rows", []):
            r = dict(zip(cols, row))
            out[r["video"]] = r
    return out


def channel_traffic(ya, start, end):
    """Where views come from: Shorts feed, YouTube search, suggested videos, external, ..."""
    res = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, metrics="views",
                             dimensions="insightTrafficSourceType", sort="-views").execute()
    return {row[0]: row[1] for row in res.get("rows", [])}


def channel_totals(ya, start, end):
    res = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end,
                             metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost").execute()
    cols = [h["name"] for h in res.get("columnHeaders", [])]
    return dict(zip(cols, (res.get("rows") or [[0] * len(cols)])[0]))


def youtube_upload(yt, v, file, thumb, privacy):
    from googleapiclient.http import MediaFileUpload
    title = youtube_title(v)
    desc = v["description"] + "\n\n" + " ".join(v.get("hashtags", []))
    if v.get("ai_images"):
        desc += "\n\nSome visuals are AI-generated illustrations."
    if v.get("credits"):
        desc += "\n\nCredits for photos and video clips (free licences): " + "; ".join(v["credits"][:15])
    body = {
        "snippet": {"title": title[:100], "description": desc[:4900], "tags": fit_tags(v.get("tags", [])),
                    "categoryId": str(v.get("category_id") or "24")},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    if v.get("ai_images"):
        body["status"]["containsSyntheticMedia"] = True   # YouTube's "altered or synthetic content" label
    if v.get("title_english"):
        # an English title and description too, so people searching in English can also find the video
        body["snippet"]["defaultLanguage"] = "bn"
        body["snippet"]["defaultAudioLanguage"] = "bn"
        en_title = v["title_english"][:100 - (8 if v["type"] == "short" else 0)] + (" #Shorts" if v["type"] == "short" else "")
        body["localizations"] = {"en": {"title": en_title[:100],
                                        "description": ((v.get("description_english") or "") + "\n\n" + desc)[:4900]}}
    try:
        res = _insert(yt, body, file)
    except Exception as e:
        msg = str(e)
        if "uploadLimitExceeded" in msg or "quotaExceeded" in msg:
            raise
        if "containsSyntheticMedia" not in msg and "ocaliz" not in msg and "anguage" not in msg:
            raise
        body["status"].pop("containsSyntheticMedia", None)
        body.pop("localizations", None)
        body["snippet"].pop("defaultLanguage", None)
        res = _insert(yt, body, file)
    use("yt_units", 1600)
    vid = res["id"]
    log("upload", f"YouTube upload done: https://youtu.be/{vid} ({res['status']['privacyStatus']})")
    if v["type"] == "long" and thumb:
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb))).execute()
            use("yt_units", 50)
        except Exception as e:
            log("upload", f"Custom thumbnail not set (verify your channel by phone to allow it): {e}", "warn")
    return vid


def fit_tags(tags, limit=480):
    out, size = [], 0
    for t in tags:
        t = str(t).replace("#", "").replace("<", "").replace(">", "").strip()
        if not t or t.lower() in (x.lower() for x in out):
            continue
        cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)
        if size + cost > limit:
            break
        out.append(t)
        size += cost
    return out


def youtube_extras(yt, v, ctl):
    """After upload: add to the matching playlist and post the first comment (needs the wider YouTube login)."""
    pl = (ctl.get("playlists") or {}).get(v.get("playlist", ""))
    if pl:
        try:
            yt.playlistItems().insert(part="snippet", body={"snippet": {
                "playlistId": pl, "resourceId": {"kind": "youtube#video", "videoId": v["yt_id"]}}}).execute()
            use("yt_units", 50)
            log("upload", f"Added to playlist '{v['playlist']}'")
        except Exception as e:
            log("upload", f"Playlist add skipped: {str(e)[:140]}", "warn")
    if v.get("comment") and ctl.get("post_comment", True):
        try:
            text = v["comment"][:350]
            if v.get("related"):
                text += f"\n\n▶️ {v['related']['title'][:90]}: https://youtu.be/{v['related']['yt_id']}"
            yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": v["yt_id"], "topLevelComment": {
                "snippet": {"textOriginal": text}}}}).execute()
            use("yt_units", 50)
            log("upload", "Posted the first comment. Pin it in YouTube Studio for more replies.")
        except Exception as e:
            log("upload", f"First comment skipped: {str(e)[:140]}", "warn")


def youtube_channel_id(yt):
    res = yt.channels().list(part="id", mine=True).execute()
    use("yt_units", 1)
    return (res.get("items") or [{}])[0].get("id", "")


def youtube_comments(yt, video_id, own_channel):
    """Newest viewer comments on one of our videos (1 unit). Marks the ones we already answered."""
    res = yt.commentThreads().list(part="snippet,replies", videoId=video_id, maxResults=50,
                                   order="time", textFormat="plainText").execute()
    use("yt_units", 1)
    out = []
    for it in res.get("items", []):
        top = it["snippet"]["topLevelComment"]["snippet"]
        author = (top.get("authorChannelId") or {}).get("value", "")
        replies = (it.get("replies") or {}).get("comments", [])
        answered = any((r["snippet"].get("authorChannelId") or {}).get("value") == own_channel for r in replies)
        out.append({"id": it["snippet"]["topLevelComment"]["id"], "video": video_id, "text": top.get("textDisplay", "")[:400],
                    "author": top.get("authorDisplayName", ""), "likes": top.get("likeCount", 0),
                    "published": top.get("publishedAt", ""), "ours": author == own_channel, "answered": answered})
    return out


def youtube_reply(yt, parent_id, text):
    yt.comments().insert(part="snippet", body={"snippet": {"parentId": parent_id, "textOriginal": text[:500]}}).execute()
    use("yt_units", 50)


def _insert(yt, body, file):
    from googleapiclient.http import MediaFileUpload
    req = yt.videos().insert(part=",".join(k for k in ("snippet", "status", "localizations") if k in body), body=body,
                             media_body=MediaFileUpload(str(file), chunksize=8 << 20, resumable=True))
    res = None
    while res is None:
        _, res = req.next_chunk()
    return res


def youtube_recent_titles(yt):
    """Titles of the channel's latest 50 uploads -> video id. Used to never upload the same video twice."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    use("yt_units", 1)
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    res = yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=50).execute()
    use("yt_units", 1)
    return {it["snippet"]["title"].strip(): it["snippet"]["resourceId"]["videoId"] for it in res.get("items", [])}


def youtube_title(v):
    title = v["title_youtube"]
    if v["type"] == "short" and "#short" not in title.lower():
        title = title[:90] + " #Shorts"
    return title[:100].strip()


def youtube_stats(yt, ids):
    out = {}
    for i in range(0, len(ids), 50):
        res = yt.videos().list(part="statistics", id=",".join(ids[i:i + 50])).execute()
        use("yt_units", 1)
        for it in res.get("items", []):
            s = it.get("statistics", {})
            out[it["id"]] = {"views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                             "comments": int(s.get("commentCount", 0))}
    return out


# ---------- Facebook ----------
def fb_creds():
    pid, tok = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
    return (pid, tok) if pid and tok else (None, None)


def facebook_upload(v, file, ver):
    pid, tok = fb_creds()
    caption = v["facebook_caption"] + "\n\n" + " ".join(v.get("hashtags", []))
    if v["type"] == "short":
        r = requests.post(f"https://graph.facebook.com/{ver}/{pid}/video_reels",
                          data={"upload_phase": "start", "access_token": tok}, timeout=60).json()
        use("fb_calls")
        if "video_id" not in r:
            raise RuntimeError(f"Reel start failed: {r}")
        vid = r["video_id"]
        size = os.path.getsize(file)
        with open(file, "rb") as f:
            up = requests.post(f"https://rupload.facebook.com/video-upload/{ver}/{vid}",
                               headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)},
                               data=f, timeout=600).json()
        use("fb_calls")
        if not up.get("success"):
            raise RuntimeError(f"Reel upload failed: {up}")
        fin = requests.post(f"https://graph.facebook.com/{ver}/{pid}/video_reels",
                            data={"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
                                  "description": caption[:2000], "access_token": tok}, timeout=60).json()
        use("fb_calls")
        if not fin.get("success"):
            raise RuntimeError(f"Reel publish failed: {fin}")
    else:
        with open(file, "rb") as f:
            r = requests.post(f"https://graph-video.facebook.com/{ver}/{pid}/videos",
                              data={"title": v["title_facebook"][:250], "description": caption[:5000],
                                    "access_token": tok},
                              files={"source": (os.path.basename(file), f, "video/mp4")}, timeout=1800).json()
        use("fb_calls")
        if "id" not in r:
            raise RuntimeError(f"Facebook upload failed: {r}")
        vid = r["id"]
    log("upload", f"Facebook {'Reel' if v['type'] == 'short' else 'video'} posted: id {vid}")
    return vid


def facebook_views(vid, ver):
    _, tok = fb_creds()
    for metric in ("blue_reels_play_count", "total_video_views"):
        try:
            r = requests.get(f"https://graph.facebook.com/{ver}/{vid}/video_insights",
                             params={"metric": metric, "access_token": tok}, timeout=30).json()
            use("fb_calls")
            data = r.get("data") or []
            if data and data[0].get("values"):
                return int(data[0]["values"][0].get("value") or 0)
        except Exception:
            pass
    return None
