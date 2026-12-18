"""Pictures for each scene.
Real photos of the actual person/place/thing come from Wikimedia Commons (free licences only, photographer credited).
Otherwise an AI picture: Cloudflare Workers AI (free daily allowance) first, Pollinations as a backup."""
import base64
import os
import re
import subprocess
import time
import urllib.parse
from pathlib import Path

import requests

from .util import log, use

STYLE = ("award-winning documentary photograph, ultra realistic, real people and real places, 35mm lens, "
         "dramatic natural light, shallow depth of field, rich true-to-life colour, high detail, "
         "wide or medium shot, people only far away or seen from behind, no close-up faces, no close-up hands, "
         "correct anatomy, no text, no letters, no watermark, no logos")
UA = {"User-Agent": "TrendEngineVideoMaker/1.0 (automated; python-requests)"}
FREE_LICENCE = re.compile(r"^(cc0|public domain|pd\b|pd-|cc[ -]by(-sa)?[ -]?\d|attribution)", re.I)
SKIP_WORDS = re.compile(r"logo|map|flag|coat of arms|emblem|diagram|chart|graph|signature|icon|seal|svg|locator|"
                        r"poster|cover|screenshot|scan|document|blank", re.I)
# never show politicians, officials or political events, even in a sports or business story
POLITICAL = re.compile(r"minister|president|prime|parliament|\bmp\b|senator|governor|ambassador|secretary|chairman|"
                       r"diplomat|embassy|consulate|summit|election|campaign|rally|protest|party|government|ministry|"
                       r"official visit|meets with|meeting of|bilateral|mou\b|signing|press information|state visit|"
                       r"white house|army chief|general\b|military|cabinet|mayor|council of ministers", re.I)
_last_poll = [0.0]
_last_commons = [0.0]
_cf_done = [False]   # Cloudflare's daily allowance ran out during this cycle: stop asking


def cloudflare_image(prompt, path, model):
    acct, tok = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    if not (acct and tok) or _cf_done[0]:
        return False
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}",
                      headers={"Authorization": f"Bearer {tok}"},
                      json={"prompt": prompt[:2000], "steps": 6}, timeout=120)
    use("cf_images")
    if r.status_code == 429 or "neurons" in r.text.lower() and not r.ok:
        _cf_done[0] = True
        raise RuntimeError("Cloudflare free daily image allowance used up, using the backup picture service for the rest of this cycle")
    ctype = r.headers.get("content-type", "")
    if r.ok and ctype.startswith("image/"):
        data = r.content
    else:
        j = r.json()
        if not j.get("success", r.ok) or "result" not in j:
            raise RuntimeError(f"Cloudflare error: {str(j.get('errors') or j)[:200]}")
        data = base64.b64decode(j["result"]["image"])
    with open(path, "wb") as f:
        f.write(data)
    return True


def pollinations_image(prompt, path, w, h):
    key = os.environ.get("POLLINATIONS_KEY")
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:900])
    params = {"width": w, "height": h, "nologo": "true", "model": "flux", "seed": int(time.time()) % 100000}
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    deadline = time.time() + 240
    while time.time() < deadline:
        if not key:
            wait = 46 - (time.time() - _last_poll[0])
            if wait > 0:
                time.sleep(wait)
        _last_poll[0] = time.time()
        try:
            r = requests.get(url, params=params, headers=headers, timeout=180)
        except Exception:
            time.sleep(10)
            continue
        use("pollinations_calls")
        if r.ok and r.headers.get("content-type", "").startswith("image/"):
            raw = Path(str(path) + ".raw")
            raw.write_bytes(r.content)
            # the free service stamps "pollinations.ai" in the bottom corner even with nologo: cut that strip off
            res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-vf", "crop=iw:ih*0.91:0:0",
                                  "-q:v", "2", str(path)], capture_output=True)
            raw.unlink(missing_ok=True)
            return res.returncode == 0
        m = re.search(r"Retry after (\d+)", r.text)
        time.sleep(int(m.group(1)) + 2 if m else 15)
    return False


def scene_image(prompt, kind, path, ctl):
    full = f"{prompt.strip().rstrip('.')}. {STYLE}, {'vertical 9:16 composition' if kind == 'short' else 'wide 16:9 composition'}"
    w, h = (768, 1344) if kind == "short" else (1344, 768)
    model = ctl.get("cf_image_model") or "@cf/black-forest-labs/flux-1-schnell"
    for name, fn in (("Cloudflare", lambda: cloudflare_image(full, path, model)),
                     ("Pollinations", lambda: pollinations_image(full, path, w, h))):
        try:
            if fn():
                return name
        except Exception as e:
            log("images", f"{name} picture failed: {str(e)[:150]}", "warn")
    return None


def _plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def commons_photo(query, path, kind, used):
    """A real, freely licensed photo from Wikimedia Commons that matches `query`.
    Returns a credit line, or None when nothing suitable is found."""
    if not query or not query.strip():
        return None
    pages = {}
    for attempt in range(3):
        try:
            r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
                "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 20,
                "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1280})   # a standard thumbnail size
            use("commons_calls")
            j = r.json()
            if "query" in j or "batchcomplete" in j and "error" not in j:
                pages = (j.get("query") or {}).get("pages", {})
                break
        except Exception as e:
            log("images", f"Photo search failed for '{query}': {str(e)[:100]}", "warn")
        time.sleep(3 * (attempt + 1))
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    best = None
    for pg in sorted(pages.values(), key=lambda p: p.get("index", 99)):
        title = pg.get("title", "")
        info = (pg.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        restr = (meta.get("Restrictions") or {}).get("value", "")
        w, h = info.get("width", 0), info.get("height", 0)
        if title in used or not FREE_LICENCE.search(lic) or "trademark" in restr.lower():
            continue
        desc = _plain((meta.get("ImageDescription") or {}).get("value", ""))[:400]
        if info.get("mime") not in ("image/jpeg", "image/png", "image/webp") or SKIP_WORDS.search(title):
            continue
        if POLITICAL.search(title) or POLITICAL.search(desc) or POLITICAL.search(_plain((meta.get("Artist") or {}).get("value", ""))):
            continue
        if min(w, h) < 480 or max(w, h) / max(1, min(w, h)) > 2.4:
            continue
        name = title.lower()
        # must really be OF the subject: most query words in the file name or description, at least one in the name
        hay = name + " " + desc.lower()
        hits = sum(1 for wd in words if wd in hay)
        if words and (hits < max(1, -(-len(words) // 2)) or not any(wd in name for wd in words)):
            continue
        score = sum(2 for wd in words if wd in name) + min(w * h, 12e6) / 4e6 - pg.get("index", 20) * 0.1
        if kind == "short" and h > w:
            score += 1
        if not best or score > best[0]:
            best = (score, title, info, lic, meta)
    if not best or best[0] < 1:   # needs at least one query word in the file name
        return None
    _, title, info, lic, meta = best
    img = None
    for attempt in range(4):
        wait = 1.5 - (time.time() - _last_commons[0])     # be gentle with Wikimedia: about one download a second
        if wait > 0:
            time.sleep(wait)
        _last_commons[0] = time.time()
        try:
            img = requests.get(info.get("thumburl") or info["url"], headers=UA, timeout=60)
            if img.status_code == 429:
                time.sleep(int(img.headers.get("Retry-After", 0) or 0) or 8 * (attempt + 1))
                continue
            img.raise_for_status()
            break
        except Exception as e:
            log("images", f"Could not download photo {title}: {str(e)[:100]}", "warn")
            return None
    if img is None or img.status_code != 200:
        log("images", f"Wikimedia is busy, skipped photo {title}", "warn")
        return None
    Path(path).write_bytes(img.content)
    used.add(title)
    artist = _plain((meta.get("Artist") or {}).get("value", ""))[:60] or "unknown"
    return f"{title.replace('File:', '')[:60]} by {artist}, {lic} (Wikimedia Commons)"


def wiki_photos(query, d, tag, used, n=3):
    """Real, freely licensed photos of a named person/team/place from the subject's own Wikipedia article
    (lead picture first, then the other pictures in the article). Reliable for famous people, where a plain
    Commons search often finds nothing. Returns [(file path, credit line)], at most n."""
    if not query or not query.strip():
        return []
    api = "https://en.wikipedia.org/w/api.php"
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    for attempt in range(3):          # Wikipedia sometimes answers with a busy page instead of data: wait and retry
        try:
            time.sleep(0.5 + 6 * attempt)
            s = requests.get(api, headers=UA, timeout=30, params={"action": "query", "format": "json", "list": "search",
                                                                  "srsearch": query, "srlimit": 3}).json()
            break
        except Exception:
            s = None
    try:
        s = s if s is not None else {}
        title = next((x["title"] for x in (s.get("query") or {}).get("search", [])
                      if any(w in x["title"].lower() for w in words)), None)
        if not title:
            return []
        j = requests.get(api, headers=UA, timeout=30, params={
            "action": "query", "format": "json", "titles": title, "redirects": 1, "prop": "pageimages|images",
            "piprop": "name", "imlimit": 60}).json()
        pg = next(iter((j.get("query") or {}).get("pages", {}).values()), {})
        lead = pg.get("pageimage")
        names = ([f"File:{lead}"] if lead else []) + [x["title"] for x in pg.get("images", []) if x["title"] != f"File:{lead}"]
        names = [x for x in names if re.search(r"\.(jpe?g|png)$", x, re.I) and not SKIP_WORDS.search(x)][:30]
        if not names:
            return []
        info = requests.get(api, headers=UA, timeout=30, params={
            "action": "query", "format": "json", "titles": "|".join(names[:25]), "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1280}).json()
    except Exception as e:
        log("images", f"Wikipedia photo search failed for '{query}': {str(e)[:100]}", "warn")
        return []
    use("commons_calls")
    cands = []
    for p in (info.get("query") or {}).get("pages", {}).values():
        t = p.get("title", "")
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        desc = _plain((meta.get("ImageDescription") or {}).get("value", ""))[:300]
        w, h = ii.get("width", 0), ii.get("height", 0)
        if t in used or not FREE_LICENCE.search(lic) or ii.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if POLITICAL.search(t + " " + desc) or min(w, h) < 400 or max(w, h) / max(1, min(w, h)) > 2.4:
            continue
        if t != f"File:{lead}" and words and not any(wd in t.lower() for wd in words):
            continue          # other people's photos in the same article (e.g. a team-mate) are not the subject
        score = (5 if t == f"File:{lead}" else 0) + sum(2 for wd in words if wd in t.lower()) + min(w * h, 12e6) / 4e6
        cands.append((score, t, ii, lic, meta))
    out = []
    for k, (_, t, ii, lic, meta) in enumerate(sorted(cands, key=lambda c: -c[0])[:n]):
        try:
            for wait in (1.2, 8, 20):
                time.sleep(wait)
                r = requests.get(ii.get("thumburl") or ii["url"], headers=UA, timeout=60)
                if r.status_code != 429:
                    break
            r.raise_for_status()
        except Exception as e:
            log("images", f"Could not download {t}: {str(e)[:80]}", "warn")
            continue
        path = Path(d) / f"{tag}_{k}.jpg"
        path.write_bytes(r.content)
        used.add(t)
        artist = _plain((meta.get("Artist") or {}).get("value", ""))[:60] or "unknown"
        out.append((path, f"{t.replace('File:', '')[:60]} by {artist}, {lic} (Wikimedia Commons)"))
    return out
