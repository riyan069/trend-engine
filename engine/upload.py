"""Uploads and stats: YouTube Data API and Facebook Graph API (Page videos and Reels)."""
import os
import requests

from .util import log, use

YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
             "https://www.googleapis.com/auth/youtube.readonly"]


def youtube_client():
    cid, sec, tok = (os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
    if not (cid and sec and tok):
        return None
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = Credentials(None, refresh_token=tok, token_uri="https://oauth2.googleapis.com/token",
                        client_id=cid, client_secret=sec, scopes=YT_SCOPES)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def youtube_upload(yt, v, file, thumb, privacy):
    from googleapiclient.http import MediaFileUpload
    title = v["title_youtube"]
    if v["type"] == "short" and "#short" not in title.lower():
        title = (title[:90] + " #Shorts")
    desc = v["description"] + "\n\n" + " ".join(v.get("hashtags", []))
    if v.get("ai_images"):
        desc += "\n\nVisuals are AI-generated illustrations."
    if v.get("credits"):
        desc += "\n\nStock footage: " + ", ".join(v["credits"][:8])
    body = {
        "snippet": {"title": title[:100], "description": desc[:4900], "tags": v.get("tags", [])[:15],
                    "categoryId": str(v.get("category_id") or "24")},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    if v.get("ai_images"):
        body["status"]["containsSyntheticMedia"] = True   # YouTube's "altered or synthetic content" label
    try:
        res = _insert(yt, body, file)
    except Exception as e:
        if "containsSyntheticMedia" not in str(e):
            raise
        body["status"].pop("containsSyntheticMedia", None)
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


def _insert(yt, body, file):
    from googleapiclient.http import MediaFileUpload
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(file), chunksize=8 << 20, resumable=True))
    res = None
    while res is None:
        _, res = req.next_chunk()
    return res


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
