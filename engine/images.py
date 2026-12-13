"""AI pictures for each scene: Cloudflare Workers AI (free daily allowance) first, Pollinations as a backup."""
import base64
import os
import re
import time
import urllib.parse

import requests

from .util import log, use

STYLE = ("photorealistic cinematic photo, natural light, sharp focus, rich color, high detail, "
         "no text, no letters, no watermark, no logos")
_last_poll = [0.0]


def cloudflare_image(prompt, path, model):
    acct, tok = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    if not (acct and tok):
        return False
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}",
                      headers={"Authorization": f"Bearer {tok}"},
                      json={"prompt": prompt[:2000], "steps": 6}, timeout=120)
    use("cf_images")
    if r.status_code == 429:
        raise RuntimeError("Cloudflare free daily image allowance used up")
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
            with open(path, "wb") as f:
                f.write(r.content)
            return True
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
