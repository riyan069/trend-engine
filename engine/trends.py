"""Trend sources: Google Trends (RSS) and YouTube trending (Data API)."""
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
        out.append({"title": title, "searches": _num(traffic), "news": [x for x in news if x][:2]})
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


def google_news(topic, region, limit=10):
    """Free fact source: recent Google News headlines and snippets for a topic."""
    out = []
    for hl in ("en", "bn") if region == "BD" else ("en",):
        try:
            r = requests.get("https://news.google.com/rss/search",
                             params={"q": f"{topic} when:3d", "hl": hl, "gl": region, "ceid": f"{region}:{hl}"},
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
