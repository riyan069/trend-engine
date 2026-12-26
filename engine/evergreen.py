"""Evergreen stories: true, strange and surprising subjects that stay interesting for years.

Trend videos die after two days. These do not, and they are what our viewers like: "gold found inside a duck" beat
almost every match preview. Ideas come from Wikipedia's hand-picked lists of unusual articles, and the facts come from
the full article, so the script has a real story to tell instead of a few headlines.
"""
import random
import re

import requests

from .util import load, log, save

API = "https://en.wikipedia.org/w/api.php"
UA = {"User-Agent": "trend-engine/1.0 (automated)"}
PAGES = ["Science", "Sports", "Places and infrastructure", "Technology, inventions and products", "History", "Food",
         "Popular culture, entertainment and the arts", "Society, economy and law", "Folklore"]
ROW = re.compile(r"^\|\s*(?:\{\{[^}]*\}\}\s*)*'*\[\[([^\]|#]+)(?:\|[^\]]*)?\]\]'*\s*\n\|\s*(.+)$", re.M)
# not for a family channel, or against our own rules (politics, religion, tragedies)
UNFIT = re.compile(r"sex|penis|vagina|breast|genital|masturbat|orgasm|erotic|porn|nud(e|ity)|prostitut|rape|fetish|condom|"
                   r"castrat|testic|scrotum|fart|flatul|feces|faeces|excrement|toilet|urin|butt\b|fuck|shit|"
                   r"suicid|murder|\bkill(ed|er|ing|s)?\b|attack|prison|assault|crime|massacre|genocide|holocaust|nazi|hitler|terror|bomb|execut|slave|cannibal|"
                   r"corpse|human sacrifice|president|minister|politic|election|parliament|war\b|army|military|"
                   r"jesus|christ|allah|muhammad|prophet|islam|muslim|hindu|jew|church|pope|bible|quran|god\b|racis|"
                   r"drug|cocaine|heroin|marijuana|cannabis|alcohol|beer|wine|whisky|dwarf", re.I)


def _plain(wikitext):
    t = re.sub(r"<ref[^>]*>.*?</ref>|<[^>]+>|\{\{[^{}]*\}\}", "", wikitext)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    return re.sub(r"\s+", " ", t.replace("'''", "").replace("''", "")).strip()


def parse_list(wikitext):
    """Rows of an "Unusual articles" page -> [(article title, one-line description)]"""
    out = []
    for m in ROW.finditer(wikitext):
        title, about = m.group(1).strip(), _plain(m.group(2))
        if ":" in title or not about or UNFIT.search(title + " " + about):
            continue
        out.append((title, about[:220]))
    return out


def ideas(done, n=45):
    """A fresh random handful of unusual subjects we have not made a video about."""
    done = {d.lower() for d in done}
    found = []
    for page in random.sample(PAGES, 3):
        try:
            r = requests.get(API, headers=UA, timeout=30, params={
                "action": "parse", "page": f"Wikipedia:Unusual articles/{page}", "prop": "wikitext", "format": "json"})
            rows = parse_list(r.json()["parse"]["wikitext"]["*"])
        except Exception as e:
            log("evergreen", f"Could not read the list '{page}': {str(e)[:100]}", "warn")
            continue
        found += [{"title": t, "about": a, "list": page} for t, a in rows if t.lower() not in done]
    random.shuffle(found)
    log("evergreen", f"{len(found)} unusual true stories to choose from", examples=[x["title"] for x in found[:6]])
    return found[:n]


def article(title, limit=7000):
    """The article's own text, as the fact sheet."""
    try:
        r = requests.get(API, headers=UA, timeout=30, params={
            "action": "query", "format": "json", "prop": "extracts", "explaintext": 1, "redirects": 1, "titles": title})
        page = next(iter((r.json().get("query") or {}).get("pages", {}).values()), {})
        text = re.split(r"\n==+ *(?:See also|References|Notes|External links|Further reading)", page.get("extract") or "")[0]
        return re.sub(r"\n{2,}", "\n", text).strip()[:limit]
    except Exception as e:
        log("evergreen", f"Could not read the article '{title}': {str(e)[:100]}", "warn")
        return ""


def done_titles():
    return load("evergreen.json", {}).get("done", [])


def mark_done(title):
    data = load("evergreen.json", {})
    data["done"] = (data.get("done", []) + [title])[-2000:]
    save("evergreen.json", data)
