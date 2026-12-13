"""Google Gemini (free tier) for trend ranking, research and script writing."""
import json
import os
import re
import time
import requests

from .util import log, use

API = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"


def gemini(prompt, model="gemini-flash-latest", json_mode=True, search=False, step="ai", tries=3):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY secret is missing")
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.8}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    if search:
        body["tools"] = [{"google_search": {}}]
    models = list(dict.fromkeys([model, "gemini-flash-latest", "gemini-2.5-flash"]))
    last = None
    for m in models:
        for attempt in range(tries):
            r = requests.post(API.format(m=m), params={"key": key}, json=body, timeout=180)
            use("gemini_calls")
            if r.status_code == 429 or r.status_code >= 500:
                last = f"{r.status_code} {r.text[:200]}"
                log(step, f"Gemini busy ({r.status_code}), waiting before retry", "warn")
                if attempt + 1 < tries:
                    time.sleep(20 * (attempt + 1))
                continue
            break
        if r.status_code == 404:
            last = f"model {m} not found"
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:300]}")
        data = r.json()
        meta = data.get("usageMetadata", {})
        use("gemini_in", meta.get("promptTokenCount", 0))
        use("gemini_out", meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0))
        log(step, f"Gemini {m}: {meta.get('promptTokenCount', 0)} tokens in, "
                  f"{meta.get('candidatesTokenCount', 0)} out")
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
        if not json_mode:
            return text
        return parse_json(text)
    raise RuntimeError(f"Gemini unavailable: {last}")


def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", t, re.S)
        if m:
            return json.loads(m.group(0))
        raise


RULES = """Hard rules:
- Use only the TOPIC of a trend. Never copy, re-upload or describe someone else's video as your own.
- Be factually accurate. If facts are uncertain, say so in the script or choose another topic.
- Family-friendly. No hate, no harassment, no medical or financial claims, no fake news, no misleading clickbait.
- Skip tragedies involving real victims, elections and partisan politics, and anything in the avoid list."""


def rank_trends(ctl, gtrends, ytpop, history, recent_topics):
    perf = sorted([v for v in history if v.get("stats")],
                  key=lambda v: v["stats"].get("total_views", 0), reverse=True)
    best = [f'{v["topic"]} ({v["type"]}): {v["stats"].get("total_views", 0)} views' for v in perf[:5]]
    worst = [f'{v["topic"]} ({v["type"]}): {v["stats"].get("total_views", 0)} views' for v in perf[-5:]] if len(perf) > 5 else []
    prompt = f"""You are a viral content strategist for a faceless YouTube + Facebook channel.
Region: {ctl['region']}. Language of the videos: {ctl['language']}.
Avoid list: {ctl.get('avoid') or 'none'}.

Google Trends searches right now (title | approx searches | related news):
{json.dumps(gtrends[:25], ensure_ascii=False)}

YouTube trending videos right now (title | views | views per hour since upload):
{json.dumps(ytpop[:30], ensure_ascii=False)}

Our past videos that performed best: {best or 'no data yet'}
Our past videos that performed worst: {worst or 'no data yet'}
Topics we already covered recently (do not repeat): {recent_topics or 'none'}

{RULES}

Pick the 8 trend topics most likely to bring the MOST views and the LARGEST audience for a new, original,
faceless explainer/facts video made from stock footage + voice-over. Prefer topics that are rising, broad,
searchable and still fresh for 1-3 days. For each give a unique angle we can make in 1-10 minutes.

Return JSON: {{"summary": "2 sentences on what is trending and why",
"candidates": [{{"trend": "the EXACT title copied from one of the two lists above", "topic": "...", "angle": "the specific video idea", "best_format": "short" or "long",
"score": 0-100 (expected views), "audience": "who will watch and roughly how big",
"signals": "which trend data supports it", "why": "one sentence", "risk": "low|medium|high"}}]}}
Every candidate MUST be one of the trends in the two lists above: copy its title exactly into "trend".
Never invent a topic that is not in the lists. Sort by score, highest first."""
    return gemini(prompt, ctl.get("gemini_model"), step="analyse")


def research(ctl, topic, angle, news_fn=None, query=None):
    prompt = f"""Today, research this trending topic for a short factual video: "{topic}" (angle: {angle}).
Region of viewers: {ctl['region']}. Give 8-15 bullet points of accurate, current facts, numbers and context,
and say clearly what is confirmed vs. unconfirmed. Plain text, English."""
    if ctl.get("skip_grounding") is False:
        try:
            return gemini(prompt, ctl.get("gemini_model"), json_mode=False, search=True, step="research", tries=1)
        except Exception as e:
            log("research", f"Gemini web search not available on the free tier right now ({str(e)[:80]}). Using Google News instead.", "warn")
    news = news_fn(query or topic, ctl["region"]) if news_fn else []
    if not news:
        return ""
    return "Latest news headlines and snippets (treat as the only reliable recent facts):\n" + "\n".join(
        f"- {n['title']} ({n['source']}, {n['date']})" + (f": {n['snippet']}" if n.get("snippet") else "") for n in news)


def write_script(ctl, cand, kind, facts):
    if kind == "short":
        length = "35-55 seconds when spoken (about 90-130 words total), 6-9 scenes"
    else:
        words = int(ctl.get("long_minutes", 6)) * 140
        length = f"about {ctl.get('long_minutes', 6)} minutes when spoken (about {words} words total), 18-32 scenes"
    prompt = f"""Write a complete {'YouTube Short / Facebook Reel (vertical)' if kind == 'short' else 'long YouTube / Facebook video (horizontal)'}
about: "{cand['topic']}". Angle: {cand.get('angle', '')}.
Language of narration, titles, description and hashtags: {ctl['language']}.
Length: {length}.

Facts you may use (use ONLY these for specific claims; do not invent numbers):
{facts or 'No fresh research available: stick to widely known, timeless facts.'}

{RULES}

Make it highly watchable: first line is a strong hook that creates curiosity in under 3 seconds, short punchy
sentences, a surprising fact every few seconds, and end with a question that invites comments plus a follow call.

Return JSON:
{{"title_youtube": "max 70 chars, keyword first, honest curiosity",
"title_facebook": "max 80 chars",
"description": "YouTube description: 2-line hook, then {'2-4' if kind == 'short' else '8-12'} lines of summary, then a follow/subscribe line",
"facebook_caption": "2-5 lines, conversational, ends with a question",
"tags": ["10-15 search tags, mix of {ctl['language']} and English"],
"hashtags": ["3-5 hashtags{', include #shorts' if kind == 'short' else ''}"],
"thumbnail_text": "2-4 words, huge, emotional",
"category_id": "YouTube category id number as string, e.g. 24 Entertainment, 25 News, 27 Education, 28 Science & Tech, 17 Sports",
"broll": "2-3 word ENGLISH stock search for the whole topic, very common subject (e.g. cricket stadium)",
"scenes": [{{"narration": "1-2 sentences spoken in this scene",
  "image_prompt": "detailed ENGLISH description of ONE picture that shows exactly what this sentence says: subject, action, setting, mood, camera angle",
  "visual": "2-3 word ENGLISH stock footage query of a literal, common, filmable subject",
  "visual_backup": "1-2 word simpler ENGLISH query"}}]}}

Picture rules: each scene gets an AI-generated picture from "image_prompt", so it must show exactly what that
scene's sentence is about, with concrete details (who/what, doing what, where). Never ask for text, logos, or the face
of a real, identifiable person: show them from behind, as a silhouette, or show the setting, crowd, objects or symbols
instead (e.g. "a cricket batsman in a green jersey seen from behind, hitting the ball in a packed night stadium").
Keep the same visual world across scenes (same team colours, same place).

Voice rules: the narration is read by a text-to-speech voice. Write it to be SPOKEN: short natural sentences, everyday
conversational words, no symbols, no abbreviations, no emojis, no brackets, numbers written so they read naturally.
When the language is not English, write English names and words in that language's script so they are pronounced
correctly (e.g. Bangla: "Chelsea" -> "চেলসি", "T20" -> "টি-টোয়েন্টি", "YouTube" -> "ইউটিউব").

Stock footage rules: footage comes from free stock libraries that only have generic clips. Never use names of
people, teams, nicknames, brands or places in visual queries. Describe what the camera literally sees,
e.g. "cricket stadium crowd", "cricket ball bat", "football players running", "phone screen typing",
"city traffic night", "rain window". Keep every visual matching the topic's real-world setting (no snow for a cricket match)."""
    return gemini(prompt, ctl.get("gemini_model"), step="script")
