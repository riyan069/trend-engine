"""Google Gemini (free tier) for trend ranking, research and script writing."""
import base64
import json
import os
import re
import time
import requests

from .util import log, use

API = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"


_flash = []


def newest_flash(key):
    """The full (not lite) Flash models by name. Each has its own free allowance, so a good model is nearly always available."""
    if not _flash:
        try:
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": key, "pageSize": 300}, timeout=30)
            names = [m["name"].split("/")[-1] for m in r.json().get("models", [])]
            _flash.extend(sorted((n for n in names if re.fullmatch(r"gemini-\d+(\.\d+)?-flash(-preview)?", n)),
                                 key=lambda n: -float(re.search(r"\d+(\.\d+)?", n).group()))[:3])
        except Exception:
            pass
        _flash.append("gemini-flash-latest")
    return _flash


def gemini(prompt, model="gemini-flash-latest", json_mode=True, search=False, step="ai", tries=3, images=(), temperature=0.8):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY secret is missing")
    parts = [{"text": prompt}]
    for label, data, *mime in images:    # pictures (or short videos) the AI should look at, each with its name in front
        parts += [{"text": label}, {"inlineData": {"mimeType": mime[0] if mime else "image/jpeg", "data": base64.b64encode(data).decode()}}]
    body = {"contents": [{"parts": parts}], "generationConfig": {"temperature": temperature}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    if search:
        body["tools"] = [{"google_search": {}}]
    models = list(dict.fromkeys([model or "gemini-flash-latest", "gemini-flash-latest", *newest_flash(key), "gemini-pro-latest"]))
    # Google's "high demand" spikes usually pass in a few minutes: go through all models, wait, then once more
    models = models + ["WAIT"] + models + ["gemini-flash-lite-latest"]       # the small model writes worst: only when all others fail
    last, missing = None, set()
    for m in models:
        if m in missing:
            continue
        if m == "WAIT":
            log(step, "All Gemini models are busy, waiting 90 seconds and trying again", "warn")
            time.sleep(90)
            continue
        r = None
        for attempt in range(tries):
            try:
                r = requests.post(API.format(m=m), params={"key": key}, json=body, timeout=360)
            except requests.exceptions.RequestException as e:   # slow or dropped connection: retry
                r = None
                last = f"{type(e).__name__}"
                log(step, f"Gemini took too long ({last}), trying again", "warn")
                time.sleep(10)
                continue
            use("gemini_calls")
            if r.status_code == 429 or r.status_code >= 500:
                last = f"{r.status_code} {r.text[:200]}"
                if "PerDay" in r.text:         # used up for today: waiting cannot help, ask the next model
                    log(step, f"Gemini {m}: free limit for today reached, trying the next model", "warn")
                    missing.add(m)
                    break
                log(step, f"Gemini busy ({r.status_code}), waiting before retry", "warn")
                if attempt + 1 < tries:
                    time.sleep(20 * (attempt + 1))
                continue
            break
        if r is None or r.status_code == 429 or r.status_code >= 500:
            continue   # next model
        if r.status_code == 404:
            last = f"model {m} not found"
            missing.add(m)   # do not ask again in the second round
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
    t = re.sub(r"(?<!\\)\\(?:u(?![0-9a-fA-F]{4})|(?![\"\\/bfnrtu]))", "", t)      # broken escapes such as \\u09 lose a letter, not the video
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
- Skip tragedies involving real victims and anything in the avoid list.
- NO POLITICS AT ALL: no politicians, ministers, MPs, governments, parliaments, parties, elections, protests,
  diplomacy, wars, sanctions or country-vs-country disputes, even when they appear inside a sports, business or
  entertainment story (e.g. a cricket board run by a minister, a boycott between countries). If a trend is mostly
  about such people or disputes, do not pick it. Prefer sport on the field, films, music, tech, science, gadgets,
  games, nature, food, travel, records, history curiosities and amazing facts."""


_LOWER_OK = {"vs", "x", "and", "of", "the", "in", "on", "at", "to", "for", "a", "an", "or", "with", "v"}


def fix_title(t):
    """Capitalise English words in a title ("al hilal" -> "Al Hilal"); Bangla and all-caps words are left alone."""
    def cap(m):
        w = m.group(0)
        if w.lower() in _LOWER_OK and not m.start() == 0:
            return w.lower() if w.islower() else w
        return w[0].upper() + w[1:] if w.islower() else w
    return re.sub(r"[A-Za-z][A-Za-z'.-]*", cap, t or "")


GAMING = re.compile(r"\b(gameplay|video ?game|gaming|simulator|roblox|minecraft|fortnite|gta|pubg|free fire|playstation|"
                    r"xbox|steam|esports?|walkthrough|mod apk)\b|গেমপ্লে|গেমিং", re.I)
TECHNIQUE = re.compile(r"bowling action|batting (secret|technique)|action|technique|বোলিং অ্যাকশন|রহস্য", re.I)
PREVIEW = re.compile(r"\bvs\.?\b|\bversus\b|\bv\b|preview|prediction|fixture|schedule|squad|playing xi|line-?up|সময়সূচি|প্রিভিউ|মুখোমুখি", re.I)
RESULT = re.compile(r"\bwon|\bwins?\b|beat|record|comeback|history|shock|upset|\d+-\d+|রেকর্ড|ইতিহাস|জয়", re.I)
BOOST = re.compile(r"cricket|football|fifa|premier league|la liga|champions league|ipl|bpl|world cup|bollywood|"
                   r"shah rukh|salman|messi|ronaldo|ক্রিকেট|ফুটবল|বলিউড|সিনেমা", re.I)


def adjust_score(c):
    """Our own data: sports and Bollywood win, gaming flops. Nudge Gemini's expected-views score accordingly."""
    text = " ".join(str(c.get(k, "")) for k in ("trend", "topic", "angle"))
    sc = c.get("score") or 0
    if GAMING.search(text):
        sc *= 0.4
    elif PREVIEW.search(text) and not RESULT.search(str(c.get("angle", ""))):
        sc *= 0.4          # "who will win" previews: 0-60 views, there is no story yet
    elif TECHNIQUE.search(text) and not re.search(r"bangladesh|টাইগার|বাংলাদেশ|মুস্তাফিজ|সাকিব|তামিম|নাহিদ", text, re.I):
        sc *= 0.6          # foreign-cricketer technique explainers flopped (median ~170 views)
    elif BOOST.search(text):
        sc = min(100, sc * 1.15)
    c["score"] = round(sc)
    return c


def score(v):
    """How well one of our videos did: views, plus extra weight for likes and comments (engagement)."""
    s = v.get("stats") or {}
    views = s.get("total_views", 0)
    if s.get("yt_avg_pct") is not None:   # YouTube Analytics: reward videos people actually watch to the end
        views *= 0.5 + min(s["yt_avg_pct"], 150) / 100
    return (views + 20 * s.get("yt_likes", 0) + 60 * s.get("yt_comments", 0)
            + 300 * s.get("yt_subs", 0) + 40 * s.get("yt_shares", 0))


def _perf_line(v):
    s = v["stats"]
    views = max(s.get("total_views", 0), 1)
    return (f'{v["topic"]} ({v["type"]}): {s.get("total_views", 0)} views, {s.get("yt_likes", 0)} likes, '
            f'{s.get("yt_comments", 0)} comments ({1000 * (s.get("yt_likes", 0) + s.get("yt_comments", 0)) / views:.0f} '
            f'engagements per 1000 views)'
            + (f', watched {s["yt_avg_pct"]:.0f}% on average ({s.get("yt_avg_sec", 0):.0f}s), '
               f'+{s.get("yt_subs", 0)} subscribers' if s.get("yt_avg_pct") is not None else ''))


def rank_trends(ctl, gtrends, ytpop, history, recent_topics, feedback=None, demand=None, playbook=None, wiki=None):
    perf = sorted([v for v in history if v.get("stats")], key=score, reverse=True)
    best = [_perf_line(v) for v in perf[:5]]
    worst = [_perf_line(v) for v in perf[-5:]] if len(perf) > 5 else []
    prompt = f"""You are a viral content strategist for a faceless YouTube + Facebook channel.
Region: {ctl['region']}. Language of the videos: {ctl['language']}.
Avoid list: {ctl.get('avoid') or 'none'}.

Google Trends searches right now (title | approx searches | related news):
{json.dumps(gtrends[:25], ensure_ascii=False)}

YouTube trending videos right now (title | views | views per hour since upload | likes and comments per 1000 views):
{json.dumps(ytpop[:30], ensure_ascii=False)}

What Bangladeshis read most on Bangla Wikipedia yesterday (page | views), a sign of real curiosity:
{json.dumps(wiki or [], ensure_ascii=False)}

What people in this country type into YouTube search for each trend (more and more specific suggestions = more
searches; no suggestions = almost nobody searches it on YouTube):
{json.dumps(demand or {}, ensure_ascii=False)}

Our past videos that performed best (views AND engagement): {best or 'no data yet'}
Our past videos that performed worst: {worst or 'no data yet'}
What our viewers say in the comments: {(feedback or {}).get('summary') or 'no comments yet'}
Topics our viewers asked for: {(feedback or {}).get('requests') or 'none yet'}
Learn from all of this: favour topics and formats like our winners, the topics viewers ask for, and trending
videos with high engagement (likes and comments per 1000 views show a passionate audience), avoid what flopped.
Topics we already covered recently (do not repeat): {recent_topics or 'none'}
What is going viral in Bangla right now and why (our own study of the most-viewed recent videos): {playbook or 'not studied yet'}

{RULES}

Pick the 8 trend topics most likely to bring the MOST views and the LARGEST audience for a new, original,
faceless explainer/facts video made from stock footage + voice-over. We are a SMALL new channel: we cannot outrank
big channels on huge global topics, so prefer topics where (a) Bangladeshi viewers clearly search on YouTube (see the
search suggestions), (b) a Bangla explanation is rare or missing, (c) there is a curiosity gap a 30-second video can
answer, and (d) the topic connects to Bangladesh or to things Bangladeshi youth love (cricket, football, Bangla and
Indian films and stars, Hollywood blockbusters, gaming, phones and tech, amazing facts). Avoid topics that only a
live stream, a trailer or a match highlight can satisfy (people want the clip, not an explainer). Our data (41 videos) ranks niches by typical views per Short: football (famous clubs and stars, finals, big
matches: median ~800), strange-but-true oddity stories (~1,000), Bollywood/celebrity debates (~300, best ~1,300) and
BANGLADESH cricket or cricketers Bangladeshis follow (best ~1,100). Weak: explainers on foreign cricketers' technique
("bowling action", "batting secret": median ~170, many under 30 views), gaming and tech (under 20). So rank highest:
football big-match/star stories, Bangladesh-linked sport, oddities and records, celebrity debates; give foreign-cricketer
technique explainers and video-game topics a low score unless there is a huge news hook.
DEBATE ANGLE (our growth lever): for Bollywood, film and celebrity topics, prefer a debate framing that splits the
audience and makes people comment, e.g. "who is the bigger star", "overrated or underrated", "remake vs original",
"box-office clash: who really won", "nepotism debate", "hit or flop: honest verdict". Build it only on public, verifiable
facts from the news (box office numbers, public statements, awards, records). Never repeat rumours, private-life gossip or
unproven accusations about a real person, and never touch politics or religion. End the idea with a question for viewers.
Give such debate-style Bollywood/celebrity ideas a higher score. Prefer topics that are rising, broad,
searchable and still fresh for 1-3 days. BE FIRST: we post within minutes, so a brand-new trend that big channels
have not covered yet (just appeared in Google Trends, few or no YouTube videos about it in the trending list) is worth
more than an old one everybody already made videos about. For each give a unique angle we can make in 1-10 minutes.

Return JSON: {{"summary": "2 sentences on what is trending and why",
"candidates": [{{"trend": "the EXACT title copied from one of the lists above (Google Trends, YouTube trending or Wikipedia)", "topic": "...", "angle": "the specific video idea", "best_format": "short" or "long",
"score": 0-100 (expected views), "audience": "who will watch and roughly how big",
"signals": "which trend data supports it", "why": "one sentence", "risk": "low|medium|high"}}]}}
Every candidate MUST be one of the items in the lists above: copy its title exactly into "trend".
Never invent a topic that is not in the lists. Sort by score, highest first."""
    return gemini(prompt, ctl.get("gemini_model"), step="analyse")


def rank_creators(ctl, news, recent_topics):
    """Bangladeshi creator slot: pick achievement / public-controversy stories from real news headlines only."""
    prompt = f"""You are a viral content strategist for a faceless Bangla YouTube Shorts channel.
Below are REAL recent news headlines about Bangladeshi YouTubers, TikTokers, streamers, gamers, musicians and other online
creators (title | source | date | snippet):
{json.dumps(news, ensure_ascii=False)}

Topics we already covered recently (do not repeat): {recent_topics or 'none'}

{RULES}

Pick up to 6 stories that Bangladeshi youth will most want to watch and argue about, of two kinds:
1. ACHIEVEMENT: a creator's award, milestone (subscribers, views, play button), record, international recognition, big
   earning or success story, a comeback.
2. CONTROVERSY: a publicly reported dispute, backlash, debate or rule-breaking that is widely covered in several news
   sources. Tell it neutrally and fairly: say what is publicly reported, give each side's public statement if there is one,
   and end with a question for viewers. Never accuse anyone of a crime, never state unproven claims as facts, never
   touch private life, family, relationships, health, minors, religion or politics, and no insults or mockery.
   If the facts are only rumours or one source, set risk to "high".
Every candidate MUST come from a headline above: copy that headline's title exactly into "trend".

Return JSON: {{"summary": "1-2 sentences", "candidates": [{{"trend": "exact headline title", "topic": "...",
"angle": "the specific video idea and its opening hook", "query": "the creator's name or the short search phrase to fetch more news",
"kind": "achievement" or "controversy", "best_format": "short", "score": 0-100 (expected views), "audience": "...",
"why": "one sentence", "risk": "low|medium|high"}}]}}. Sort by score, highest first."""
    res = gemini(prompt, ctl.get("gemini_model"), step="creators")
    for c in (res or {}).get("candidates", []):
        c["creator"] = True
        c["best_format"] = "short"
    return res


def viral_playbook(ctl, vids, ours):
    """Study what makes today's most-viewed Bangla videos spread, and turn it into rules for our videos."""
    prompt = f"""You are a YouTube growth analyst. Below are the most-viewed recent videos watched in {ctl['region']}
(mostly Bangla), sorted by views per hour since upload, with their length, engagement, opening lines of the
description, tags and top viewer comments. Then our own small channel's videos with their results.

VIRAL VIDEOS:
{json.dumps(vids[:40], ensure_ascii=False)}

OUR VIDEOS (title, views, % watched, subscribers gained):
{json.dumps(ours, ensure_ascii=False)}

Work out WHY the viral ones spread: title formulas and words, emotions (shock, pride, curiosity, humour, fear of
missing out), topics and formats, length, how the first seconds probably grab attention (judge from titles,
descriptions and comments), and what makes viewers comment. Only patterns a FACELESS channel made of photos,
captions and a voice-over can copy, and never politics. Compare with our videos: what do we do differently?

Return JSON: {{"summary": "3 sentences: what is going viral now and why",
"title_formulas": ["5-8 fill-in-the-blank title formulas in Bangla that the viral titles use"],
"hook_patterns": ["5-8 first-sentence patterns that stop the scroll, in Bangla with an example"],
"hot_topic_types": ["6-10 kinds of topics that get the most views per hour right now"],
"best_short_seconds": number, "comment_triggers": ["3-5 ways the viral videos make people comment"],
"do": ["5-8 concrete rules for our next videos"], "avoid": ["3-5 things that hurt us or that do not work"],
"our_gap": "one sentence: the biggest difference between us and the viral videos"}}"""
    return gemini(prompt, ctl.get("gemini_model"), step="playbook")


def look_at_clips(ctl, topic, scenes, cands, pictures):
    """The AI looks at a frame of every candidate (not only its tags) and picks what a viewer should see.
    scenes: {i: sentence}; cands: {i: [{"id", "about", "type"}]}; pictures: {id: jpeg bytes}. -> {i: [ids, best first]}"""
    shown = [(f"[{x}]", jpg) for x, jpg in pictures.items()]
    listing = {str(i): {"sentence": scenes[i], "candidates": [
        f'{c["id"]} ({c["type"]}): {c["about"][:110]}' for c in cands.get(i, []) if c["id"] in pictures]} for i in scenes}
    prompt = f"""You are the picture editor of a hit YouTube Shorts channel. Video topic: "{topic}".
Below are the spoken sentences with candidate clips and photos, followed by one frame of every candidate, each with its [id].
LOOK at each frame. For every sentence choose 3 to 5 candidates, best first, that:
- show exactly what the sentence says, or the same subject in action (an instant, obvious connection);
- are striking: close, bright, colourful, full of action, surprising, or a clear real photo of the named subject.
REJECT: dark or empty frames, blurry or dull shots, office and laptop filler, other people presented as the named person,
visible text, logos or flags of a DIFFERENT team, company or country than the story's, politicians, soldiers, weapons,
anything unsuitable for a family. Use a candidate for only one sentence. The first sentence gets the most striking picture.
If nothing fits a sentence, give it an empty list: a wrong picture is worse than none.

{json.dumps(listing, ensure_ascii=False)}

Return JSON: {{"<sentence number>": ["id", "id"], ...}} with every sentence number present."""
    res = gemini(prompt, ctl.get("gemini_model"), step="footage", images=shown, temperature=0.3)
    return {int(k): [str(x).strip("[]") for x in v] for k, v in (res or {}).items() if str(k).isdigit() and isinstance(v, list)}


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


def write_script(ctl, cand, kind, facts, learn="", searches=None):
    if kind == "short":
        length = "25-40 seconds when spoken (about 65-100 words total), 5-7 scenes: short Shorts get watched to the end and replayed"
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

{learn}

{('WHAT PEOPLE TYPE INTO YOUTUBE SEARCH about this topic: ' + json.dumps(searches, ensure_ascii=False) + chr(10) + 'Put the best-matching search phrase (exact words people type) at the start of the title, as the first tag, and in the first line of the description, so the video shows up in search.') if searches else ''}

GROWTH RULES (views, watch time, likes, comments, subscribers):
- Retention: the first sentence is the hook. It must create curiosity or promise a payoff in under 3 seconds
  (a surprising fact, a bold question, or "what nobody tells you about..."). No greetings, no "hello friends",
  no channel intro.
- THE FIRST 2 SECONDS DECIDE EVERYTHING (our viewers watch only about 18% on average, so most leave at once):
  the first sentence is at most 8 words, starts in the middle of the action or with the most shocking number,
  never with background or a name alone (bad: "Shah Rukh Khan is a famous actor." good: "এই এক সিনেমার জন্য
  শাহরুখ ৫ বছর অপেক্ষা করেছেন!"). The first scene's picture must be the most dramatic, curious image of the whole
  video, and its on_screen text the most surprising number. Scene 2 must already deliver something new.
- Story shape: hook (open a question the viewer needs answered) -> one line of context -> 3-6 escalating facts,
  each more surprising than the last, with real names, places, dates and NUMBERS from the facts above -> the
  twist or big reveal that answers the hook -> ending. Every 2-3 sentences add a "re-hook" that pulls the viewer
  forward (e.g. "but the real shock comes next", "and this is where it gets strange"), said naturally in the language.
- Make it personal: talk to the viewer ("you"), connect the topic to their life, feelings or country.
- Concrete beats vague: "3 goals in 9 minutes" beats "a great performance". Never pad, never repeat.
- {'Short: make the last sentence flow naturally back into the first, so the video loops.' if kind == 'short' else 'Long video: split into 4-6 sections, each opening with a mini-hook. Tease what is coming next.'}
- Ending: one question viewers can answer in a word or two (easy to comment), then one short natural line that
  makes them want MORE from the channel (e.g. "there is an even crazier story like this on our channel" / "follow
  for the next part"), and a call to subscribe for daily trend updates. No begging, no fake urgency, no "comment 1 if" bait.

TITLE RULES: honest curiosity plus a clear subject. The main search keyword (as people actually type it, often in
English, e.g. "Godzilla x Kong", "BAN vs SA") within the first 4 words. {'Under 55 characters' if kind == 'short' else '50-70 characters'}.
Bangla with the key English term is best for this audience. Use a question, a number, or a strong emotional word.
No ALL CAPS words, at most one emoji, never misleading. Write every English name and word in proper
capitalisation (Al Hilal, Tara Sutaria, PSG vs Mamelodi Sundowns, never "al hilal" or "tara sutaria"), and keep the
rest of the title in Bangla: do NOT start the title with an English phrase followed by a colon. Write 3 different options and choose the strongest.

DESCRIPTION RULES: first 2 lines are a second hook and contain the main keyword plus one related search phrase
(these lines show in search). Then a short, useful summary with 2-3 more keywords used naturally. No links and no
hashtags in "description_body" (the system adds them).

TAG RULES: 12-18 tags, under 450 characters in total. First tag = the exact main keyword. Then: English variants,
Bangla script variants, Banglish (Bangla in English letters) variants, 2-3 broader category tags, 1-2 long-tail
phrases people search. No "#", no repeated words-only tags, nothing unrelated.

HASHTAG RULES: exactly 3 (the first 3 show above the title): the main topic, the broader category, and
{'#shorts' if kind == 'short' else 'one Bangla trend tag'}. CamelCase English or Bangla, no spaces.

Return JSON:
{{"title_options": ["3 different titles"],
"title_youtube": "the strongest of the 3",
"title_english": "the same title in natural English (for English-language search), max 90 chars",
"description_english": "2-3 line English summary with the main keyword",
"title_facebook": "max 80 chars, conversational version",
"hook_text": "3-6 word on-screen text for the first 3 seconds, the same promise as the hook",
"description_body": "2-line hook, then {'2-4' if kind == 'short' else '6-10'} lines of summary",
"facebook_caption": "2-5 lines, conversational, ends with the comment question",
"comment": "a friendly first comment from the channel that asks the same easy question, max 150 chars",
"tags": ["..."],
"hashtags": ["#...", "#...", "#..."],
"thumbnail_text": "THUMBNAIL HEADLINE, 2-4 Bangla words, max 22 characters, big on a small phone screen. It must open a curiosity gap that only the video closes, and must NOT repeat the title (the title gives context, the thumbnail gives the emotion/mystery). Use one of: a shocking number or record (৯৯১ গোল!), an unanswered question (কেন থামল?), a hidden-truth tease (সত্যিটা কী?), a contrast (হিরো না জিরো?), or a reaction (এটা কী হলো!). Never the plain topic name, never a lie the video does not pay off",
"playlist": "one of: {', '.join(ctl.get('playlists', {}).keys()) or 'sports, entertainment, tech, news'}",
"category_id": "YouTube category id number as string, e.g. 24 Entertainment, 25 News, 27 Education, 28 Science & Tech, 17 Sports, 20 Gaming",
"celebrity": "English Wikipedia name of the ONE famous non-political person (actor, singer, cricketer, footballer, influencer) this video is mainly about, e.g. 'Shah Rukh Khan'; empty string if none",
"broll": "2-3 word ENGLISH stock search for the whole topic, very common subject (e.g. cricket stadium)",
"scenes": [{{"narration": "{'1-2 sentences' if kind == 'short' else '3-4 full sentences (35-55 words)'} spoken in this scene",
  "chapter": "{'empty string' if kind == 'short' else '2-4 word section title on the FIRST scene of each section, otherwise empty string'}",
  "visual_type": "clip" (moving real video footage, the DEFAULT) or "photo" (only when the sentence is about a specific named person, film poster, product or building whose exact look matters),
  "commons_query": "ENGLISH search for REAL news/event footage of this scene's subject on Wikimedia Commons (e.g. 'cricket match', 'Dhaka traffic', 'IPL', 'rocket launch'), 1-3 words",
  "clip_query": "ENGLISH stock-video search, 2-4 plain words of something a camera can film that matches this sentence's action and mood (e.g. 'cricket batsman hitting six', 'stadium crowd cheering night', 'auction paddle raised', 'counting money hands', 'smartphone unboxing', 'cinema audience watching'); never a person's name",
  "photo_query": "ENGLISH Wikimedia Commons search for a REAL photo of the exact named person (never a politician or official), place, team, film, building, animal or object this scene is about (e.g. 'Shah Rukh Khan', 'Old Trafford', 'Bangladesh national cricket team', 'Padma Bridge'); 1-5 words, proper names only; empty string if the scene has no specific real subject",
  "on_screen": "1-5 word key fact shown BIG on screen in the narration language, ideally a number, score, date, amount or name (e.g. '৩ গোলে জয়', '১০০ কোটি টাকা', '১৯৫৪ সাল'); empty string if nothing stands out",
  "image_prompt": "last-resort picture: detailed ENGLISH description of ONE realistic WIDE or MEDIUM shot of the setting, objects or crowd for this sentence (no close-up faces or hands, people only from behind or far away)",
  "visual": "2-3 word ENGLISH stock footage query of a literal, common, filmable subject",
  "visual_backup": "1-2 word simpler ENGLISH query"}}]}}

Footage rules: MOVING VIDEO holds viewers far better than still pictures, so use "visual_type": "clip" for most
scenes (at least 60%), and always give a good "clip_query" (also on photo scenes, as a backup). Make the clip match
the exact moment of the sentence (action, place, emotion), not a generic background. Scene 1 should be the most
dramatic moving shot. Use "photo" only where seeing the real named person or thing matters.
Celebrity rule: if the video is about a famous person, set "celebrity" and give that exact name as photo_query on at least every other scene (including scene 1), so viewers see the real person.
Picture rules: a scene with "photo_query" shows a REAL free-licensed photo of that subject when one exists, so
give a photo_query on every scene that mentions a specific real person, team, place, film, product or event
(usually at least half the scenes; vary them so the same subject is not shown again and again). Otherwise, and as a
backup, the scene gets an AI picture from "image_prompt", so it must show exactly what that scene's sentence is
about, with concrete, realistic details (who/what, doing what, where, which era).
"on_screen": give one on at least half the scenes, always when the sentence has a number; keep them short and punchy. Never ask for text, logos, or the face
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
    script = gemini(prompt, ctl.get("gemini_model"), step="script")
    for k in ("title_youtube", "title_facebook"):
        if script.get(k):
            script[k] = fix_title(script[k])
    script["title_options"] = [fix_title(t) for t in script.get("title_options", []) if isinstance(t, str)]
    if kind != "short":
        said = sum(len((sc.get("narration") or "").split()) for sc in script.get("scenes", []))
        if said < 0.6 * words:     # far too short for a long video: ask once more, with the numbers
            log("script", f"Script too short for a long video ({said} of about {words} words), asking for a full one", "warn")
            again = gemini(prompt + f"""

IMPORTANT: your last version had only {said} words of narration, but a long video needs about {words}
words. Write the full-length version: every scene 3-4 full sentences, more facts, examples and context.""",
                           ctl.get("gemini_model"), step="script")
            if sum(len((sc.get("narration") or "").split()) for sc in again.get("scenes", [])) > said:
                script = again
    return script


def read_comments(ctl, comments, own_titles):
    """Understand what viewers say, and write a reply to each comment worth answering (one AI call)."""
    prompt = f"""You run the YouTube channel that made these videos: {own_titles}.
Channel language: {ctl['language']}. Below are new viewer comments on our videos (id | video | text | likes).

{json.dumps([{k: c[k] for k in ("id", "video_title", "text", "likes")} for c in comments], ensure_ascii=False)}

1) Summarise what viewers like, dislike, correct or ask for (2-4 short sentences, English), and list topics they request.
2) Write a reply from the channel to each comment worth answering:
- warm, human, short (max 200 characters), in the same language and style as the commenter (Bangla, English or Banglish)
- thank them, answer their question correctly if you are sure, or invite their opinion; vary the wording, never copy-paste
- if they correct a mistake, thank them and admit it politely; never argue
- never include links, never beg for subscribes, never promise things, no hashtags, at most one emoji
- reply "" (skip) to spam, links, self-promotion, hate, insults, politics, sexual content, or comments you cannot understand
Return JSON: {{"summary": "...", "requests": ["topic", ...], "replies": [{{"id": "comment id", "reply": "text or empty"}}]}}"""
    return gemini(prompt, ctl.get("gemini_model"), step="comments")
