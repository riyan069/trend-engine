"""Run once on your computer to connect your YouTube channel.

    pip install google-auth-oauthlib
    python tools/get_youtube_token.py path/to/client_secret.json

A browser opens; log in with the Google account that owns your channel and allow access.
It prints three values to save as GitHub secrets: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN.
"""
import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]

path = sys.argv[1] if len(sys.argv) > 1 else "client_secret.json"
flow = InstalledAppFlow.from_client_secrets_file(path, SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
info = json.load(open(path))
info = info.get("installed") or info.get("web")
try:
    from googleapiclient.discovery import build
    me = build("youtube", "v3", credentials=creds, cache_discovery=False).channels().list(part="snippet", mine=True).execute()
    for ch in me.get("items", []):
        print(f"Connected channel: {ch['snippet']['title']} (https://www.youtube.com/channel/{ch['id']})", file=sys.stderr)
    if not me.get("items"):
        print("Connected account has NO YouTube channel. Log in again and pick the channel.", file=sys.stderr)
except Exception as e:
    print(f"Could not read channel name: {e}", file=sys.stderr)
print("\nSave these as GitHub secrets (Settings > Secrets and variables > Actions):\n")
print("YT_CLIENT_ID     =", info["client_id"])
print("YT_CLIENT_SECRET =", info["client_secret"])
print("YT_REFRESH_TOKEN =", creds.refresh_token)
