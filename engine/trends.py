"""Trend sources: Google Trends (RSS) and YouTube trending (Data API)."""
import datetime as dt
import email.utils
import re
import xml.etree.ElementTree as ET
import requests

from .util import log, use, now_utc, parse_iso

NS = {"ht": "https://trends.google.com/trending/rss"}


def _num(s):
    s = (s or "").replace(",", "").replace("+", "").strip().upper()
    m = re.match(r"([\d.]+)\s*([KM]?)", s)
    if not m:
        return 0
    n = float(m.group(1))
    return int(n * {"K": 1e3, "M": 1e6}.get(m.group(2), 1))


def google_trends(geo):
    url = f"https://trends.google.com/trending/rss?geo={geo}"
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:
        log("trends", f"Google Trends unavailable for {geo}: {e}", "warn")
        return []
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        traffic = it.findtext("ht:approx_traffic", namespaces=NS)
        news = [n.findtext("ht:news_item_title", namespaces=NS) for n in it.findall("ht:news_item", NS)]
        try:
            started = email.utils.parsedate_to_datetime(it.findtext("pubDate")).astimezone(dt.timezone.utc).isoformat()
        except Exception:
            started = ""
        out.append({"title": title, "searches": _num(traffic), "news": [x for x in news if x][:2], "started": started})
    out.sort(key=lambda x: x["searches"], reverse=True)
    log("trends", f"Google Trends {geo}: {len(out)} rising searches",
        top=[f'{x["title"]} ({x["searches"]:,}+)' for x in out[:5]])
    return out


def youtube_popular(yt, region):
    if not yt:
        return []
    try:
        res = yt.videos().list(part="snippet,statistics", chart="mostPopular",
                               regionCode=region, maxResults=50).execute()
        use("yt_units", 1)
    except Exception as e:
        log("trends", f"YouTube trending unavailable: {e}", "warn")
        return []
    out = []
    now = now_utc()
    for v in res.get("items", []):
        views = int(v.get("statistics", {}).get("viewCount", 0))
        pub = parse_iso(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
        hours = max(1, (now - pub).total_seconds() / 3600) if pub else 24
        st = v.get("statistics", {})
        likes, comments = int(st.get("likeCount", 0)), int(st.get("commentCount", 0))
        out.append({"title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"],
                    "views": views, "views_per_hour": int(views / hours),
                    "likes_per_1000_views": round(1000 * likes / max(views, 1), 1),
                    "comments_per_1000_views": round(1000 * comments / max(views, 1), 1)})
    out.sort(key=lambda x: x["views_per_hour"], reverse=True)
    log("trends", f"YouTube trending {region}: {len(out)} videos",
        top=[f'{x["title"][:60]} ({x["views_per_hour"]:,}/h)' for x in out[:5]])
    return out


UNSAFE = re.compile(r"যৌন|ধর্ষণ|নগ্ন|পর্ন|খলিফা|লিওন|sex|porn|nude|rape|xxx|adult", re.I)
WIKI_SKIP = re.compile(r"^(বিশেষ|প্রধান_পাতা|উইকিপিডিয়া|Special|Main_Page|Wikipedia|পাতা|সাহায্য|চিত্র|ফাইল)[:_]?")


def wiki_top(lang="bn", n=25):
    """What people in Bangladesh read most on Bangla Wikipedia yesterday (free Wikimedia API)."""
    day = (now_utc() - dt.timedelta(days=1)).strftime("%Y/%m/%d")
    try:
        r = requests.get(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/{lang}.wikipedia/all-access/{day}",
                         headers={"User-Agent": "trend-engine/1.0 (automated)"}, timeout=30)
        arts = r.json()["items"][0]["articles"]
    except Exception as e:
        log("trends", f"Wikipedia most-read unavailable: {str(e)[:100]}", "warn")
        return []
    out = [{"title": a["article"].replace("_", " "), "views": a["views"]} for a in arts
           if not WIKI_SKIP.match(a["article"]) and not UNSAFE.search(a["article"])][:n]
    log("trends", f"Bangla Wikipedia most read: {len(out)} pages", top=[f'{x["title"]} ({x["views"]:,})' for x in out[:5]])
    return out


def _secs(iso_dur):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso_dur or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def viral_videos(yt, region="BD", lang="bn", days=4):
    """The most-viewed Bangla Shorts of the last few days plus trending long videos, with their top comments.
    Costs about 110 YouTube API units (1 search = 100), so the engine runs it once a day."""
    since = (now_utc() - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = []
    for q in ("shorts", "বাংলা"):
        res = yt.search().list(part="id", type="video", q=q, regionCode=region, relevanceLanguage=lang,
                               order="viewCount", publishedAfter=since, maxResults=50,
                               videoDuration="short" if q == "shorts" else "any").execute()
        use("yt_units", 100)
        ids += [i["id"]["videoId"] for i in res.get("items", []) if i["id"].get("videoId")]
        if q == "shorts" and len(ids) >= 30:
            break                      # enough: save 100 units
    pop = yt.videos().list(part="id", chart="mostPopular", regionCode=region, maxResults=25).execute()
    ids += [i["id"] for i in pop.get("items", [])]
    use("yt_units", 1)
    out, now = [], now_utc()
    ids = list(dict.fromkeys(ids))
    for i in range(0, len(ids), 50):
        res = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).execute()
        use("yt_units", 1)
        for v in res.get("items", []):
            st, sn = v.get("statistics", {}), v["snippet"]
            views = int(st.get("viewCount", 0))
            pub = parse_iso(sn["publishedAt"].replace("Z", "+00:00"))
            hours = max(1, (now - pub).total_seconds() / 3600) if pub else 24
            secs = _secs(v.get("contentDetails", {}).get("duration"))
            out.append({"id": v["id"], "title": sn["title"], "channel": sn["channelTitle"], "seconds": secs,
                        "format": "short" if secs <= 180 else "long", "views": views,
                        "views_per_hour": int(views / hours),
                        "likes_per_1000_views": round(1000 * int(st.get("likeCount", 0)) / max(views, 1), 1),
                        "comments_per_1000_views": round(1000 * int(st.get("commentCount", 0)) / max(views, 1), 1),
                        "description_start": (sn.get("description") or "")[:160],
                        "tags": (sn.get("tags") or [])[:8], "language": sn.get("defaultAudioLanguage", "")})
    out.sort(key=lambda x: x["views_per_hour"], reverse=True)
    for v in [x for x in out if x["format"] == "short"][:4] + [x for x in out if x["format"] == "long"][:2]:
        try:
            res = yt.commentThreads().list(part="snippet", videoId=v["id"], order="relevance", maxResults=8,
                                           textFormat="plainText").execute()
            use("yt_units", 1)
            v["top_comments"] = [c["snippet"]["topLevelComment"]["snippet"]["textDisplay"][:140]
                                 for c in res.get("items", [])]
        except Exception:
            pass
    return out


def google_news(topic, region, limit=10, days=3, quiet=False):
    """Free fact source: recent Google News headlines and snippets for a topic."""
    out = []
    for hl in ("en", "bn") if region == "BD" else ("en",):
        try:
            r = requests.get("https://news.google.com/rss/search",
                             params={"q": f"{topic} when:{days}d", "hl": hl, "gl": region, "ceid": f"{region}:{hl}"},
                             timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            root = ET.fromstring(r.content)
        except Exception as e:
            log("research", f"Google News unavailable: {e}", "warn")
            continue
        for it in list(root.iter("item"))[:limit]:
            snippet = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
            snippet = re.sub(r"\s+", " ", snippet).strip()
            title = (it.findtext("title") or "").strip()
            out.append({"title": title, "source": it.findtext("source") or "",
                        "date": (it.findtext("pubDate") or "")[:16],
                        "snippet": "" if snippet.startswith(title[:30]) else snippet[:300]})
    if not quiet:
        log("research", f"Found {len(out)} recent news articles about the topic",
            headlines=[n["title"] for n in out[:5]])
    return out


def yt_suggest(query, region="BD", hl="bn"):
    """What people actually type into YouTube search, starting with `query` (free, no API units)."""
    try:
        r = requests.get("https://suggestqueries.google.com/complete/search", timeout=15,
                         params={"client": "firefox", "ds": "yt", "hl": hl, "gl": region.lower(), "q": query},
                         headers={"User-Agent": "Mozilla/5.0"})
        use("suggest_calls")
        return [x for x in r.json()[1] if isinstance(x, str)][:10]
    except Exception:
        return []


def search_demand(terms, region="BD"):
    """For each trend term: the YouTube searches that start with it. More suggestions = more people searching."""
    out = {}
    for t in terms:
        t = (t or "").strip()
        if not t or t in out:
            continue
        sug = yt_suggest(t[:60], region, "bn") or yt_suggest(t[:60], region, "en")
        out[t] = sug
    if out:
        log("trends", f"Checked YouTube search demand for {len(out)} trends",
            searched={k: len(v) for k, v in list(out.items())[:12]})
    return out


def wiki_find(name):
    """English Wikipedia articles whose title really matches `name` (Google Trends terms, people, clubs, films)."""
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", timeout=20, headers={"User-Agent": "trend-engine/1.0 (automated)"},
                         params={"action": "query", "format": "json", "list": "search", "srsearch": name[:120], "srlimit": 3})
        words = {w for w in re.findall(r"\w{4,}", name.lower())}
        return [x["title"] for x in r.json()["query"]["search"] if words & set(re.findall(r"\w{4,}", x["title"].lower()))][:1]
    except Exception:
        return []
