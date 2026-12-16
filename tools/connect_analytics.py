"""Run once on your computer to give the engine YouTube Analytics access (watch time, retention, subscribers gained).

    python tools/connect_analytics.py path/to/client_secret.json path/to/output.txt

It prints a Google login link. Open it in an Incognito window where ONLY the channel's Gmail is logged in, and allow
access. The new YT_REFRESH_TOKEN is written to the output file (never printed). Copy it into the GitHub secret
YT_REFRESH_TOKEN, then delete the file. Upload, comments, playlists and replies keep working with the same login.
"""
import datetime as dt
import sys

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl",
          "https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]

secret, out = sys.argv[1], sys.argv[2]
log = lambda *a: print(*a, file=sys.stderr, flush=True)
flow = InstalledAppFlow.from_client_secrets_file(secret, SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline", open_browser=False,
                              authorization_prompt_message="LOGIN LINK: {url}",
                              success_message="Done. You can close this window and go back to Claude.")
me = build("youtube", "v3", credentials=creds, cache_discovery=False).channels().list(part="snippet", mine=True).execute()
names = [c["snippet"]["title"] for c in me.get("items", [])]
log("CHANNEL:", names or "NONE (wrong Google account)")
try:
    end = dt.date.today()
    rep = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False).reports().query(
        ids="channel==MINE", startDate=(end - dt.timedelta(days=30)).isoformat(), endDate=end.isoformat(),
        metrics="views,estimatedMinutesWatched,averageViewPercentage,subscribersGained").execute()
    log("ANALYTICS OK:", rep.get("rows"))
except Exception as e:
    log("ANALYTICS FAILED:", str(e)[:300])
with open(out, "w") as f:
    f.write(creds.refresh_token)
log("SAVED the new YT_REFRESH_TOKEN to", out)
