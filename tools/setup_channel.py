"""One-time: log in with full YouTube permission, set up the channel, create playlists.

    python tools/setup_channel.py client_secret.json > youtube.txt

Prints YT_REFRESH_TOKEN (to stdout, save it as the GitHub secret) and the playlist ids (to stderr).
"""
import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl",
          "https://www.googleapis.com/auth/youtube.upload"]

DESCRIPTION = """প্রতিদিন বাংলাদেশ ও বিশ্বের সবচেয়ে আলোচিত ট্রেন্ড — খেলা, সিনেমা, প্রযুক্তি, গেমিং আর ভাইরাল খবর — সহজ বাংলায়, এক মিনিটে।
Daily trending stories from Bangladesh and the world, explained simply in Bangla: sports, movies, tech, gaming and viral news.

🔔 নতুন ভিডিও প্রতিদিন। সাবস্ক্রাইব করে বেল আইকন চালু রাখুন, যাতে কোনো ট্রেন্ড মিস না হয়।
💬 কোন ট্রেন্ড নিয়ে ভিডিও চান? কমেন্টে জানান!

ভিডিওর ছবিগুলো AI দিয়ে তৈরি ইলাস্ট্রেশন। Visuals are AI-generated illustrations."""

KEYWORDS = ['বাংলা ট্রেন্ড', 'ভাইরাল খবর', 'আজকের খবর', 'Bangla news', 'trending Bangladesh', 'viral news Bangla',
            'Bangla facts', 'Bangla shorts', 'cricket Bangla', 'football Bangla', 'movie news Bangla',
            'tech news Bangla', 'gaming Bangla', 'Trend Bangla']

PLAYLISTS = {
    "sports": ("খেলা | Sports Trends", "ক্রিকেট, ফুটবল আর খেলার দুনিয়ার সব ট্রেন্ডিং খবর ও গল্প।"),
    "entertainment": ("সিনেমা ও বিনোদন | Movies & Entertainment", "নতুন সিনেমা, ট্রেলার, গান আর তারকাদের ট্রেন্ডিং খবর।"),
    "tech": ("প্রযুক্তি ও গেমিং | Tech & Gaming", "নতুন প্রযুক্তি, গ্যাজেট, AI আর গেমিংয়ের ট্রেন্ড।"),
    "news": ("ভাইরাল ও খবর | Viral & News", "আজকের ভাইরাল ঘটনা ও আলোচিত খবর, সহজ ভাষায়।"),
}

path = sys.argv[1]
flow = InstalledAppFlow.from_client_secrets_file(path, SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline", open_browser=False)
yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

ch = yt.channels().list(part="snippet,brandingSettings", mine=True).execute()["items"][0]
log = lambda *a: print(*a, file=sys.stderr, flush=True)
log(f"Connected channel: {ch['snippet']['title']} ({ch['snippet'].get('customUrl', '')})")

bs = ch.get("brandingSettings", {})
c = bs.setdefault("channel", {})
c["description"] = DESCRIPTION
c["keywords"] = " ".join(f'"{k}"' if " " in k else k for k in KEYWORDS)
c["defaultLanguage"] = "bn"
c["country"] = "BD"
yt.channels().update(part="brandingSettings", body={"id": ch["id"], "brandingSettings": bs}).execute()
log("Channel description, keywords, language and country updated.")

existing = {}
req = yt.playlists().list(part="snippet", mine=True, maxResults=50)
while req:
    res = req.execute()
    for p in res.get("items", []):
        existing[p["snippet"]["title"]] = p["id"]
    req = yt.playlists().list_next(req, res)
ids = {}
for key, (title, desc) in PLAYLISTS.items():
    if title in existing:
        ids[key] = existing[title]
        continue
    p = yt.playlists().insert(part="snippet,status", body={
        "snippet": {"title": title, "description": desc, "defaultLanguage": "bn"},
        "status": {"privacyStatus": "public"}}).execute()
    ids[key] = p["id"]
log("PLAYLISTS=" + json.dumps(ids))
log("HANDLE=" + ch["snippet"].get("customUrl", ""))

info = json.load(open(path))
info = info.get("installed") or info.get("web")
print("YT_REFRESH_TOKEN =", creds.refresh_token)
