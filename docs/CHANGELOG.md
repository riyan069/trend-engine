# Change log

Every change to the engine, newest first, with what happened and why. Times are Dhaka time unless marked UTC.

## 2026-12-27 Dhaka: real clips instead of story films (TEST BRANCH `quality-v3`, not live, nothing posted by it)
**Owner's feedback on the tests:** stock clips "like the old", animation "worst", story film "not story, bring real running and trending clips".
**New `engine/real.py`:** finds real filmed events first (Wikimedia Commons collections, NASA), checks the licence, lets the AI watch each clip with sound, keeps only striking and clear ones, then writes the voice-over around what is visible. The clip's own sound is heard when the voice stops. Slow motion and replays. Shorts only.
**Rights:** only CC0, CC BY / BY-SA (credited) and public domain from bodies whose films are free (NASA, NOAA, USGS ...). Match footage, films, TV and other people's viral clips are not used: they bring copyright strikes. The Internet Archive was rejected because its licence labels are unreliable.
**Tested so far:** 17 unit tests pass; both shapes rendered locally with two real clips and a stand-in voice. Subject choice, watching, script and the real voice are only tested in the cloud preview.
**Not connected to the live engine yet.**
**Owner's decision (2026-12-27): Shorts only, no long videos.** Our own data agrees: long videos averaged about 40 views, Shorts about 400 (2026-12-20). The long countdown written the same day was removed; `long_per_day` stays 0.
**First cloud test (two rocket Shorts): rejected by our own review.** 52 and 63 seconds, both the same subject, filler shots (a wrapped tank, a water truck), narration that only described the picture, and an engine test wrongly called an explosion. Cause: the subject was chosen before the footage. Now the engine reads the titles of hundreds of clips, watches the best ten, takes the single most unbelievable moment (7/10 or better) and tells that one event with archive and encyclopedia facts in about 30 seconds. The AI also listens to the finished voice and reports on it.
**Second cloud test: no video.** The hunt chose strong moments (airport tornado CCTV, Everest avalanche, cooling towers blown up), but Wikimedia answered 429 to nearly every download, also from the owner's PC. Their User-Agent policy asks robots for contact details, which we do not send. Now: originals only, one file at a time, longer and longer waits. Still open: the owner's permission to send a contact address or link. The second attempt also crashed on a broken character code in the AI's answer (fixed, with a test).

## 2026-12-20 Dhaka: niche tuning (applies to the next videos)
**Owner's request:** find the best niche. **Data (posted Shorts, views each):** football 5 videos median 802 (avg 538); oddity/news 2 videos 1,015; film/celebrity 10 videos median 285 (best 1,288); cricket 16 videos median 170 (avg 279, best 1,108 for Bangladesh-linked/Sri Lankan-batter stories); tech 2 videos ~14; gaming ~14. Small sample, so treat as a lean, not proof.
**Change (`engine/ai.py`):** ranking prompt now puts football big-match/star stories, Bangladesh-linked sport, oddities/records and celebrity debates first; new `TECHNIQUE` filter multiplies the score of foreign-cricketer technique explainers ("bowling action", "batting secret") by 0.6 unless Bangladesh is mentioned.
**Test run:** a manual cycle (run 50590178515) found "Today's target reached (6 shorts, 1 long)": the quota day resets at 14:00 Dhaka, so the creator slot is first exercised in the first cycle after the reset.

## 2026-12-20 Dhaka: Bangladeshi-creator slot, evening schedule, channel analysis (applies to the next videos)
**Owner's request:** 10 Shorts a day, all as viral/trending and best quality as possible, 2-3 about Bangladeshi creators' achievements and controversies, post between 2 PM and 12 AM, analyse everything because views are low.
**Analysis of the channel (41 posted videos, YouTube Analytics 2026-12-20):** 9,283 views in total, 20 subscribers gained. 8,606 of those views (93%) come from the Shorts feed, only 213 from search, 41 from suggested videos, 281 from the channel page. So growth depends on the Shorts feed pushing a video; thumbnails and titles matter little. Long videos got 6-228 views (avg ~40) vs Shorts avg ~400, so dropping them was right. Best Shorts (900-1,300 views): cricket tied to Bangladesh interest (Sri Lankan batters, Nahid Rana, PSG final), celebrity debate (Tara Sutaria vs Janhvi), one oddity (gold inside a duck, 1,015). Many Shorts got only 6-30 views: generic "bowling action" stories on foreign players and gaming/tech topics. Average % watched is 40-50% (viral Shorts need 80%+ or loops), so the first 2 seconds and 18-30 s length matter most.
**Quota limit (not changeable by code):** YouTube API gives 10,000 units a day and one upload costs 1,600 units, so max 6 uploads/day. 10 a day needs a quota increase from Google (YouTube API Services audit/"quota extension" form). `shorts_per_day` stays 6 until it is granted; then set it to 10 and `post_hours` to [14,15,16,17,18,19,20,21,22,23].
**New creator slot (`engine/main.py` creator_slot/creator_candidates, `engine/ai.py` rank_creators):** every 3rd video of the day (max `creator_per_day` = 3, so 2 per day at 6 videos) is about a Bangladeshi YouTuber/TikToker/streamer/musician. Stories come ONLY from real Google News headlines of the last 7 days (7 searches, Bangla + English). Two kinds: achievement (award, milestone, record, success) and controversy (only publicly reported, covered by several sources; told neutrally with both sides' public statements; ends with a question to viewers). Hard safety rules: no accusations of crime, no unproven claims, no private life/family/minors/religion/politics, no insults; rumour-only stories are marked high risk and skipped. If fewer than 3 headlines or Gemini fails, the normal trend ranking is used. Videos carry `creator: true`.
**Schedule:** `post_hours` = 14:30, 16:00, 17:30, 19:00, 20:30, 22:00 Dhaka (all inside 2 PM-12 AM; evening 7-11 PM is when Bangladeshi viewers are most active, though our data is too small to prove an exact best hour: videos posted 14:00-19:00 got ~900-1,300 views, but views also depend on topic and age of the video). `auto_posting` stays "slots".
**Honest note:** no setting can promise millions of views. What raises the chance: topics Bangladeshis already search/watch (cricket, football, stars, creators), a strong first 2 seconds, 18-30 s length, and many different topics so the feed can test us.

## 2026-12-20 Dhaka: Shorts only, no more long videos
**Owner's request:** make everything Shorts (reels); no long videos.
**Change:** `control.json` `long_per_day` 1 -> 0 (and the default in `engine/util.py`). `shorts_per_day` stays 6 (YouTube's 10k daily units / 1600 per upload = max 6 uploads). The scheduler already handles 0 long videos; dashboard setting "long per day" can be changed back any time. Videos already made/posted are unaffected.
**Monetization note:** Shorts alone can qualify for the YouTube Partner Program (1,000 subs + 10M public Shorts views in 90 days, or 4,000 public watch hours; fan-funding tier at 500 subs + 3M Shorts views / 3,000 hours). Shorts ad revenue per view is low, and YouTube may reject mass-produced repetitive content, so quality/variety matters.

## 2026-12-18 Dhaka: duplicate videos fixed + Bollywood debate angle (applies to the next videos)
**Owner's report:** the engine built the same video twice (Kagiso Rabada: posted 13:51 UTC, built again 15:08 UTC; earlier also Tara Sutaria, Shah Rukh Khan, Doctor Doom).
**Cause:** `generate()` only skipped a candidate when its topic text was EXACTLY equal to a recent topic; Gemini words the same subject differently each time ("explosive strike rate" vs "terrifying bowling speeds").
**Fix (`engine/main.py`):** new `is_repeat()` compares each candidate with videos of the last 3 days (not failed ones): same trend name, OR a shared proper name (person/club/film, generic words like Bangladesh/cricket/Khan ignored), OR strong word overlap. `trend` is now stored on each video. Tested on the real topic strings: Rabada, Tara Sutaria, ducks/gold, Shah Rukh Khan are blocked; different players (Archer, Nahid Rana) pass. Side effect: the same star can't be covered twice within 3 days.
**Debate angle (`engine/ai.py`):** Bollywood/celebrity ideas now prefer a debate framing (who is bigger, overrated?, remake vs original, box-office verdict) that ends with a question to viewers, built only on public verifiable facts; no rumours, private gossip, unproven accusations, politics or religion.
**Channel analysis (13 posted videos with data, 2026-12-18):** cricket 14 videos / 4,922 views (avg 352); football 5 / 2,137 (avg 427); Bollywood+film 8 / 2,288 (avg 286, Tara Sutaria Shorts ~950 each); news 2 / 749 (one oddity Short 734); tech 3 / 43; gaming 1 / 14. Traffic: channel page 98, Shorts feed 21, search 6. Total 157 views in the analytics window, +3 subscribers.

## 2026-12-18 Dhaka: thumbnails v2 (curiosity + face) and free clips of the famous person (applies to the next videos)
**Owner's request:** thumbnail clicks are only 1-2%, work very hard on it; also use clips of the related person if possible.
**Thumbnails (`engine/thumbs.py` rewritten):**
- Long videos: the person's FACE is found (OpenCV YuNet detector, model in `engine/models/`, `opencv-python-headless` + `numpy<2` added to requirements.txt), zoomed big on the right 58% of the picture with a red circle round it; the left 42% is a near-black panel with a huge 2-3 line headline (white lines, last line bigger and yellow). Red badge top-left, channel name top-right.
- The thumbnail photo is the first candidate that has a verified face (lead Wikipedia photo first); if none has a face, or for Shorts, the old full-bleed layout with the headline at the bottom is used (face-centred zoom when a face is found).
- Headline prompt rewritten: must open a curiosity gap and must NOT repeat the title (title = context, thumbnail = mystery/emotion); patterns: shocking number, unanswered question, hidden-truth tease, contrast, reaction.
- Honest note: Shorts viewers mostly click from the Shorts feed, which ignores thumbnails; the thumbnail matters for long videos, search, channel page and suggested. After 2-3 days of new long videos, compare their impression click-through rate in YouTube Studio with the old 1-2%. Studio's "Test & compare" can A/B two thumbnails on a long video.
**Clips of the famous person:**
- When `celebrity` is set, the engine also searches Wikimedia Commons for free-licensed video of that person (e.g. Cristiano Ronaldo has 11; Shah Rukh Khan, Messi, Kohli have none). Found clips are offered to the AI relevance check for the person scenes; approved ones are shown instead of the photo (credited in the description). If none, photos are used as before.
- Still NOT used: copyrighted film/TV/match/interview footage (Content ID strikes).
- Tested locally: face detection on 8 real photos, long and Shorts layouts, Commons video search. Not yet seen in a real cloud run.

## 2026-12-18 Dhaka: real photos of famous people (applies to the next videos)
**Owner's request:** when a video is about a celebrity or someone everybody knows, show their real photos and clips; recent videos had none.
**Why it was missing:** the Wikimedia Commons search often finds nothing for famous names (tested: Shah Rukh Khan and Lionel Messi returned 0 results) and is often "busy"; most scenes then fell back to stock clips or AI pictures.
- New `images.wiki_photos()`: finds the person's own Wikipedia article and takes its free-licensed photos (lead picture first, then others whose file name has the person's name; politicians still filtered out). Up to 3 photos per scene, shown one after another. Credits go in the video description. Tested: Shah Rukh Khan, Cristiano Ronaldo, Tara Sutaria, Peter Siddle return real photos. Retries when Wikipedia is busy (429 / non-JSON).
- The script now has a `celebrity` field. When it is set, scene 1 and every other scene show that person's real photo first (before stock clips).
- The thumbnail now uses the first real photo when there is one, so the person's face is on the thumbnail.
- Order for a photo scene: Wikipedia article photos, then Commons search, then stock clip, then AI picture.
- **Real video clips of celebrities: not added.** Film, TV, match and interview footage is copyrighted (Content ID would claim or strike the channel), so the engine only uses free-licensed footage (Wikimedia Commons, Pixabay, Pexels). Famous people almost never have free footage, so photos with slow zoom are the safe option.
- Tested locally (photo download + Shorts render of several photos). Not yet seen in a real cloud run.

## 2026-12-18 Dhaka: eye-catching thumbnails (applies to the next videos)
**Owner's request:** thumbnails that excite people and make them want to watch.
- New `engine/thumbs.py`: the thumbnail now starts from a clean scene picture (before, it was a video frame with the subtitles burned in), boosts colour/contrast/sharpness, darkens the edges and the bottom, and puts a huge two-colour headline on it (white top line, yellow bottom line, thick black outline). A red badge (top-left: sports "খেলার খবর", entertainment "এক্সক্লুসিভ", tech "টেক", news "ব্রেকিং", else "ট্রেন্ডিং") and the channel name (top-right) are added. Size follows the video (1920x1080 long, 1080x1920 Shorts); long words shrink so nothing runs off the edge.
- Headline wording: the script prompt now asks for a curiosity headline (a shocking number, a question or a cliffhanger, 2-4 Bangla words, max 22 characters) instead of a plain topic name. No false clickbait.
- Shorts thumbnails are now uploaded too (before: long videos only). Costs 50 YouTube units each.
- If the new thumbnail fails for any reason, the old plain frame + text is used, so a video is never lost.
- Optional settings in control.json: `thumb_badges` (playlist name -> badge text), `channel_name`.
- Tested locally (long and Shorts layouts, Bangla text, headline split). Not yet seen in a real cloud run; videos already uploaded keep their old thumbnails.

## 2026-12-18 Dhaka: clean titles + favour sports/Bollywood over gaming (applies to the next videos)
**Why:** titles like "al hilal ক্লাব…" looked unprofessional; gaming Shorts got 7-10 views while sports/Bollywood got 500+.
- Titles: the script prompt now asks for proper capitalisation of English names and no English-phrase-then-colon openings. `ai.fix_title()` also capitalises English words in `title_youtube`, `title_facebook` and `title_options` after Gemini writes them (Bangla and ALL-CAPS words untouched; "vs", "x" stay lowercase).
- Topics: `ai.adjust_score()` multiplies a candidate's score by 0.4 for gaming/gameplay/simulator topics and by 1.15 (max 100) for cricket/football/Bollywood topics; candidates are re-sorted before choosing. The ranking prompt also says to favour sports/Bollywood and score gaming low.
- Tested locally (fix_title and adjust_score examples, py_compile). Not yet seen in a real cloud run. Videos already uploaded keep their titles.

## 2026-12-18 00:10 Dhaka: extra Short uploaded on request
**Owner's request:** upload one or two more Shorts now.
- The engine's own count said the YouTube quota was used up (10,343 of 10,000 units), but that is an estimate, so I raised `shorts_per_day` to 6 for the day and ran one cycle to test.
- Result: upload succeeded (https://youtu.be/_hWqdmw3P5U, Al Hilal Saudi Pro League Short, 27 s). Playlist and first comment were skipped to save units.
- `shorts_per_day` is still 6 in control.json; set it back to 5 if wanted.

## 2026-12-16 ~20:45 Dhaka: steady, professional footage
**Owner's feedback:** the sideways pan on every clip disturbed viewing; people should see the clip exactly.
- Video clips are shown steady and complete, with no added pan or zoom (the footage already moves).
- In Shorts, a wide (landscape) clip is shown across the full width over a blurred copy of itself, so nothing is cut off.
  Vertical clips fill the screen.
- Photos and pictures keep only a slow, gentle zoom (6%, was up to 20% with sideways pans). The two sideways pan moves were removed.
- Tested locally: frames show the whole clip, steady; picture and sound match (39.1 s).

## 2026-12-16 20:13 Dhaka: clips work; upload connection fix
- First video with the new footage system ("pathum nissanka", spotted by the radar at 19:56): **6 of 6 scenes got approved
  moving clips** (Pixabay, 447 candidates found, 96 checked by the AI; Wikimedia was busy). Picture and sound checked: 37.1 s.
- The upload then failed ("SSL unexpected EOF" / "Broken pipe"): the YouTube connection opened at the start of the cycle had
  gone stale during the 17 minutes it took to make the video. Fixed: a fresh connection is opened for the upload, and a
  dropped connection is retried up to 3 times with a reconnect. Other errors (quota, upload limit) are not retried this way.
  The video stayed "ready" and was uploaded by the next cycle: https://youtu.be/6H29mA4wuJ4

## 2026-12-16 ~20:30 Dhaka: more footage sources
**Owner's request:** many more clips, more sources and more checks; clips should be trending and relevant.
- Clips are now searched in **3 free sources** per scene: **Pixabay** (3 searches per scene), **Pexels** (used when the
  `PEXELS_API_KEY` secret works; the old key was paused, and on 2026-12-16 Pexels had stopped issuing new keys, so it is skipped for now) and **Wikimedia Commons** videos (free-licensed or public-domain real
  footage of events, sports and places, e.g. 930 cricket videos and 120 of Dhaka). The script writer adds a `commons_query`
  for real event footage. Up to 16 candidates per scene go to the AI clip check.
- CC BY / BY-SA Commons clips are credited in the description: the credit line is now "Credits for photos and video clips (free licences)".
- Political Commons footage is skipped. If Wikimedia is busy, Commons is skipped for that video.
- The backup word matching (used when Gemini is busy) now needs half the search words, not two-thirds.
- The log now shows candidates per source and which clips were approved per scene.
- Tested locally with a full render: approved Pixabay and Commons clips used, the Commons credit added, picture and sound
  checked. The live Commons search could not be tested from the owner's PC (Wikimedia rate limit); the first cloud video will show it.
- Again not done: downloading clips from other platforms and editing them to avoid copyright detection (asked again). Only
  footage whose licence allows reuse is used.

## 2026-12-16 19:21 Dhaka: first radar video; clip check loosened
- The trend radar spotted "dasun shanaka" at 19:13, and the Short was live at 19:21 (https://youtu.be/yrD3fE1gLec, 44 s,
  picture and sound checked). Fast mode and the radar work as designed.
- But the AI clip check approved 0 of 60 candidate clips: it rejected even general cricket footage for cricket sentences.
  The rule now accepts same-subject footage (any cricket batting, bowling, stadium or crowd for a cricketer; any smartphone
  for a phone; cash for money) and still rejects unrelated footage.

## 2026-12-16 ~20:00 Dhaka: trend radar, faster cycles, more data
**Owner's request:** use every data source possible, and above all be fast, before other channels.
- **Trend radar:** between videos, every cycle checks Google Trends (free). A brand-new trend (started in the last 3 hours,
  not seen before, at least as big as the median trend, not political) starts a video at once, even before the normal gap
  (at least 30 minutes after the last video), and that trend is put first in the topic choice. Seen trends are kept in
  `data/radar.json`. On the first run it only records what is trending.
- **Cycles every ~10 minutes** instead of ~20: the pause between cycles is 8 minutes. GitHub Actions minutes are free for public repositories.
- **New data source: Bangla Wikipedia's most-read pages** of the previous day (free Wikimedia API), a signal of what
  Bangladeshis are curious about. Adult and unsafe pages are filtered out, and topics from it may be chosen like trends.
- Google Trends items now carry their start time. The political-topic filter is shared by the radar and the topic choice, and now also catches party names.
- All data sources used now: Google Trends BD, YouTube trending BD, YouTube search suggestions, Google News, Bangla Wikipedia
  most-read, the daily viral playbook (most-viewed Bangla Shorts and their comments), our own YouTube Analytics (watch %,
  subscribers, traffic sources), views, likes and comments on our videos, and viewer comments.
- Tested locally: radar first run, no change, political trend ignored, new big trend fires, a 5-hour-old trend ignored; the
  breakout trend is researched first; live Google Trends and Wikipedia data were read successfully.

## 2026-12-16 ~19:30 Dhaka: post immediately, only matching clips
**Owner's request:** in Auto mode, post as fast as possible, with no waiting for posting times, so we are early on new trends.
Use the most related clips possible, never unrelated ones, and focus on quality.
- **Fast mode** (Auto default, setting `auto_posting`: "asap"; "slots" restores fixed posting times): a video is posted the
  moment it is ready. A new one is made as soon as the spacing allows: the day's remaining videos are spread over the hours
  left until the 14:00 reset, at least 0.75 h and at most 1.5 h apart (`min_gap_hours`, `max_gap_hours`). Nothing is made
  during night hours 01:00-07:00 Dhaka (`quiet_hours`), when few people watch. Approval mode still uses posting times.
- **First mover:** the topic ranker now prefers brand-new trends that big channels have not covered yet.
- **AI clip check:** for each scene, up to 10 candidate clips are found. Gemini sees each sentence with the clips' tags and
  titles in one request, and approves only clips that clearly show it (wrong sport, unrelated place or generic background is
  rejected). A scene with no approved clip gets a real photo or a picture instead. If Gemini is busy, strict tag matching is used
  (2/3 of the search words must appear). Unchecked stock footage is never used.
- Tested locally: fast-mode timing at several times of day with real data, clip approval, rejection, and the fallback when Gemini is busy.

## 2026-12-16 evening: real video clips, fixed pictures
**Owner's request:** use as many moving video clips as possible, matched to each scene, and fix the broken AI pictures.
**Found in the Dan Lawrence video:** backup AI pictures with mangled hands and the wrong person (a woman in a red kit for a
male cricketer), "real photos" unrelated to the topic (a dining room, an office building), and a "pollinations.ai" watermark on
backup pictures.
**Changes:**
- **Video clips first:** for each scene the script writer chooses `visual_type` "clip" (default, at least 60% of scenes) or
  "photo" (only when the named person or thing must be seen), and writes a `clip_query` for the exact moment of the sentence.
  Clips come from Pixabay's free video library (free for YouTube, no credit needed).
- **Fast cuts:** long scenes get one different clip every ~4.5 seconds (up to 4 per scene), with a slow pan, instead of one looping clip.
- **Real photos only if they really match:** most of the search words must be in the photo's name or description, and at least one in the name.
- **AI pictures are the last resort:** wide or medium shots of places, objects and crowds only; no close-up faces or hands. The backup service's watermark is cut off.
- Tested locally: a Short and a long video with clip scenes, a photo scene and an AI fallback scene. The check confirmed picture and
  sound match (39.1 s). The cuts change every few seconds. A real backup picture came out clean, with no watermark.
- **Not done, on purpose:** downloading viral clips from other platforms or channels, and editing them (reverse, flip, crop,
  pitch) to get past YouTube's copyright detection. The owner asked three times. This is copyright infringement and detection
  evasion; Content ID usually catches it anyway, and the result is strikes or deletion of the channel. The engine learns from viral
  videos' *ideas* (the viral playbook), not their footage.

## 2026-12-16 18:23 Dhaka: replacement long video posted
- "Dan Lawrence KKR-এ ৯ কোটিতে? আসল সত্যটা শুনলে মাথা ঘুরে যাবে!" (https://youtu.be/ARhgK1XVAh4): 254 s, 18 scenes,
  7 real photos. The new safety check confirmed picture and sound are both 254.2 s. It is the first video made with every fix of the day.
- Seen in this cycle: Google News once sent a malformed feed for one topic, and the engine moved on to the next idea, as designed.
  Cloudflare's daily picture allowance ran out, so the backup picture service was used.

## 2026-12-16 17:50 Dhaka: broken sound in the Bancroft video (fixed)
**What went wrong:** the long video posted at 17:24 (https://youtu.be/nEeN0arSkw4) had the voice only in the first scene,
and YouTube showed it as about 85 minutes long (picture 124 s, sound track "5115 s"). Cause: the first-word silence trim
added earlier that day saved scene 1's voice as WAV while the other scenes were MP3. The joining step (ffmpeg concat
demuxer) copied the first file's format onto all the others, so their timing broke. The owner deleted it at about 17:55, and it was marked `removed` so a proper replacement is made at once. Deleted (`removed`) videos no longer count toward the daily target, just like rejected ones.
**Fixes:**
- The voice clips are now joined by decoding each one into a single clean track (`join_audio`), whatever format each clip is in.
  The trimmed first clip keeps the same format as the others.
- **New safety check before every upload** (`check_video`): picture and sound must both exist and be the same length as
  the voice-over (within 2 s). Otherwise the video is not uploaded and the next cycle makes a new one. Run on the broken
  file, it reports: "length 5115.2s but the voice-over is 124.4s".
- Tested with a full local render using MP3 voices with a silent start: picture 16.13 s, sound 16.14 s.

## 2026-12-16: learning from viral videos, channel branding
- **17:24: the replacement long video was posted** ("Cameron Bancroft ball tampering কাণ্ডের পর কীভাবে ফিরে এলেন?",
  https://youtu.be/nEeN0arSkw4), using the missed 17:00 slot. It was only 2 minutes long instead of about 6, because the scene
  template said "1-2 sentences per scene". Fixed: long videos now get 3-4 sentences (35-55 words) per scene, and a script under
  60% of the target length is rewritten once.
- **Missed slots are caught up:** a posting time missed by up to 90 minutes (because a video was removed or Gemini was busy) is still
  used, and its video is made and posted at once. Before, at 17:08 the engine skipped the empty 17:00 slot and waited for 20:00.
  Setting: `catchup_minutes` (default 90).
- **Gemini overload:** at 16:47 the long video failed because every Gemini model answered "503 high demand" for 2 minutes.
  The engine now also tries `gemini-pro-latest`, and if all models are busy it waits 90 seconds and goes through them once more.
  The viral study itself worked in that cycle (75 videos studied).
- **"Run one cycle now" starts within about a minute.** Before, a cycle started by hand could wait up to 20 minutes
  behind the previous cycle's pause (seen at 16:25: the requested cycle waited until 16:41). The pause now checks every minute and steps aside.
- **Viral playbook** (new, `update_playbook` in the engine): once a day it finds the most-viewed Bangla Shorts of the last
  4 days (YouTube search), plus trending videos in Bangladesh and their top comments. Gemini works out why they spread:
  title formulas, scroll-stopping hooks, hot topic types, the best Short length, what makes people comment, and
  the biggest gap between them and us. Saved in `data/playbook.json`. The topic ranker and script writer follow it.
  Cost: about 110 YouTube API units a day. It runs only when today's uploads still have enough units left; otherwise it waits for the next reset.
- **Channel branding:** `tools/make_branding.py` makes `branding/logo.png` (profile picture) and `branding/banner.png`.
  The first version (an English "TB" with an arrow) looked too plain and AI-made to the owner, so it was redesigned as a Bangla wordmark
  "ট্রেন্ড বাংলা" in Bangladesh green and red (Hind Siliguri font), on a real photo of Sher-e-Bangla stadium at night
  (CC BY-SA 4.0; credited in the channel description).
  `branding/CHANNEL_TEXT.md` has the channel description and keywords. YouTube does not let apps change the profile
  picture, so the owner uploads these in YouTube Studio. **Done:** the owner uploaded the logo and banner on 2026-12-16.

## 2026-12-16 16:25 Dhaka: old videos replaced
- At the owner's request, the 2 finished videos made before the upgrades were removed and not posted: the IPL auction
  Short (Nahid and Taskin), due at 17:00, and the Britney Spears and Justin Timberlake long video, due at 20:00. Their files were deleted.
- Only 1 video had been posted since the 14:00 reset, so 5 new ones are made with all of today's upgrades. The first
  starts right away, and the others are made just before 20:00, 23:00, 08:00 and 11:00.

## 2026-12-16: stronger first seconds
**Finding (first YouTube Analytics data):** viewers watch only **17.6%** of a video on average, so most swipe away in the
first seconds. Of the first 27 views YouTube has counted, 11 came from the channel page (mostly the owner) and only
7 from the Shorts feed, so YouTube is not yet pushing the videos to new people.
- The first sentence is at most 8 words and starts mid-action or with the most shocking number. The first scene gets the most
  dramatic picture and the most surprising fact card.
- Any silence before the first word is cut, so the voice starts on the very first frame.
- On Shorts, scenes longer than 3.4 seconds become 2 quick shots (a punch-in cut half way), so the picture changes every 2–3 seconds.
- Tested locally: a 1-second silent start was trimmed, and 5-second scenes were split into 2 shots.

## 2026-12-16: YouTube Analytics
- New helper `tools/connect_analytics.py`: a one-time login that adds read-only YouTube Analytics access to the existing
  login (upload, comments and playlists keep working). The new key is written to a file, never shown, and goes into the
  `YT_REFRESH_TOKEN` secret.
- The engine reads YouTube Analytics every 6 hours: watch time, % of each video watched, average watch time,
  subscribers gained and lost, shares, and where views come from (Shorts feed, search, suggested videos and so on). It's saved in `data/analytics.json`.
- Video scoring now rewards videos people watch to the end and videos that bring subscribers, not just views. The script
  writer is told which videos were watched longest, so it copies their hooks and pacing.
- Dashboard v9: a "YouTube Analytics" part in **Viewers** (views, minutes watched, subscribers, traffic sources), and
  % watched and subscribers per video in **Videos**.
- The owner's channel is already phone-verified (2026-12-16). Facebook will be connected later.
- Connected on 2026-12-16: the login was done with the channel's Gmail (channel "Trend Bangla"), and `YT_REFRESH_TOKEN` was updated by the owner.
  The first cloud cycle at 16:20 read Analytics successfully.

## 2026-12-16: growth upgrade

**Problems found** (checked on the live data):
- Videos were made 3–9 hours **before** their posting time, so they waited and trends went stale. For example, a video made at
  02:32 was posted at 11:00. Cycles themselves ran reliably, about every 21 minutes.
- 2 videos (GTA 6, Bengal Winter) were thrown away on 2026-12-14 because YouTube's **daily upload limit for the channel** was
  reached (`uploadLimitExceeded`). The duplicates and re-uploads that day had used it up.
- Gemini's backup model `gemini-2.5-flash` no longer exists, so when the main model was busy, some cycles stopped with an error.
- Views are 5–30 per video, mostly from the owner.

**Changes:**
- **Just-in-time production.** A video is made about 70 minutes (Short) or 100 minutes (long) before its posting time,
  and posts within about 20 minutes of the slot. In Approval mode, a video waiting for approval keeps its planned slot.
- **Upload limit:** a video that hits YouTube's daily limit now waits 3 hours and is tried again, instead of failing.
  No new videos are made while one is waiting for the limit to reset.
- **Search demand:** topics are ranked using YouTube search suggestions for Bangladesh (free). The script puts the exact
  phrase people type at the start of the title, as the first tag, and in the first line of the description.
- **Topic strategy:** prefer topics Bangladeshi viewers search for, where a Bangla explanation is rare and there's a curiosity
  gap. Avoid topics only a trailer, live stream or match clip can satisfy.
- **Shorts** are now 25–40 seconds (was 35–55 seconds), so more viewers watch to the end.
- **English title and description** are added as a YouTube translation, so English searches find the videos too.
  If YouTube rejects it, the upload is retried without it.
- **AI backup model** changed to `gemini-flash-lite-latest`.
- Added this change log, [GROWTH.md](GROWTH.md), and an updated README.

## 2026-12-14
- Private data option prepared (not active yet): if a `DATA_TOKEN` secret and a private repository `trend-data` exist,
  settings and data live there. The owner chose to finish this later. The steps are in the chat history and in Claude's notes.
- **No politics:** political topics are skipped, and photos of politicians or officials are blocked. This came after a
  cricket-board video showed ministers in real government photos; the owner deleted it.
- Pictures: slower, retried Wikimedia downloads. Cloudflare is no longer asked for pictures once its daily allowance is used.
- Gemini: waits up to 6 minutes and retries. Comments: deleted videos are skipped. The 2 re-uploaded videos are tracked by their remaining copies
  (`AYgOE6x509U`, `vyR6dzjXsdk`). The owner deleted the originals.
- One-day "boost" setting for extra videos on a chosen date (used on 2026-12-14).
- The daily target follows YouTube's allowance day (resets 14:00 Dhaka). Approved videos post at the next free time.
- Learning and engagement: score by views plus likes and comments, read and reply to comments (up to 15 a day), link a related video in the first comment.
- Quality upgrade: real Wikimedia photos, fact cards, progress bar, more motion, a storyteller voice, a gripping story structure.
- The engine wakes itself about every 20 minutes, because GitHub's schedule did not fire at first.
- Volume: 5 Shorts + 1 long a day. YouTube API: 10,000 units a day, and one upload costs about 1,600.
- Dashboard: works on slow connections, shows errors on screen, uses server time (the owner's PC clock was 6 hours behind).

## 2026-12-13: first version
- Pipeline: trends → Gemini ranking → Google News facts → script → voice → pictures → ffmpeg → YouTube.
- Fixed on day 1:
  - The Pexels key was paused, so Pixabay was added.
  - Gemini web search isn't free, so Google News is used for facts.
  - A made-up topic was produced, so topics must now come from the trend data.
  - The voice sounded robotic and didn't match the pictures, so the Gemini voice and per-sentence AI pictures were added.
  - The first upload went to the wrong channel (Gmail A), so the login was redone with Gmail B.
  - Duplicate uploads happened, so cycles now use the latest code and check titles already on the channel.

- **Posting window 2:30 PM-10 PM Dhaka** (fixed slots): `auto_posting: "slots"`, `post_hours` [14.5, 15.75, 17, 18.25, 19.5, 20.75, 22] (7 videos, every 75 min).
  `post_hours` now accepts fractions (14.5 = 14:30) in the engine and the dashboard. `catchup_minutes` 30. Old one-day `boost` removed.
