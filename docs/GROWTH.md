# How the engine grows views and subscribers

There is no safe way to buy or fake views, subscribers or comments. Bots, view exchanges and comment spam break
YouTube's rules and can get the channel removed. Everything here is about getting **real** people to find, watch and
follow the channel.

Last updated: 2026-12-16.

## Where the channel stands (2026-12-16)

- 17 videos posted so far. Most have 5–30 views, and most of those views and subscribers come from the owner.
- This is normal for a 3-day-old channel. YouTube first shows a new channel's videos to small test audiences, and
  grows that audience only when those viewers watch to the end, replay, like or follow.
- So the goal is to win those small tests, video after video. The 4 levers are below.

## What the engine does automatically

### 1. Picks topics people actually search for
- Every cycle, it checks Google Trends and YouTube trending for Bangladesh.
- For each trend, it reads **YouTube's search suggestions** (what people type into the YouTube search box in Bangladesh).
  A trend with many specific suggestions has real search demand.
- The AI prefers topics where Bangladeshi viewers search, a Bangla explanation is rare, and the topic has a curiosity gap.
- It skips topics that only a trailer, live stream or match clip can satisfy, plus politics and tragedies.
- It learns from the channel's own winners: views plus likes and comments, and what commenters ask for.

### 1b. Copies what goes viral (since 2026-12-16)
- Once a day, it studies the most-viewed Bangla Shorts and trending videos of the last few days, and their comments.
  It writes a "viral playbook": title formulas, hooks, hot topic types, the best length and comment triggers.
  Every new video follows it. See `data/playbook.json`.

### 2. Gets found in search
- It puts the exact phrase people type at the start of the title, as the first tag, and in the first line of the description.
- It adds an **English title and description** (a YouTube translation), so people searching in English can also find
  the video, while Bangla viewers still see the Bangla title.
- It writes 12–18 tags, exactly 3 hashtags, and chapters on long videos.

### 3. Keeps viewers watching (the signal YouTube cares about most)
- Shorts are 25–40 seconds, because short Shorts get watched to the end and replayed.
- The first sentence is a hook, with a hook box on screen. Facts get more surprising as the video goes, with a reveal at the end.
- Real photos of the actual subject, pop-up fact cards with numbers, moving pictures, and a progress bar.
- The ending loops back to the start on Shorts.

### 4. Turns viewers into followers
- The first comment asks an easy question and links the most related earlier video.
- Every 2 hours, it reads comments and replies to real viewers (up to 15 a day).
- Every description has a subscribe link and links to recent videos. Videos are sorted into playlists.

### Fast posting (since 2026-12-16 evening)
- In Auto mode a video goes live the moment it is ready: no waiting for a posting time. The engine makes one every
  0.75-1.5 hours (spread over the day's remaining allowance) and skips 01:00-07:00, when few people watch.
- It prefers brand-new trends, to be first before bigger channels cover them.
- Clips: moving footage for most scenes, each clip approved by the AI as really matching its sentence.
- If YouTube's upload limit is reached, the finished video waits and is tried again 3 hours later, instead of being thrown away.

## Which Bangla real-footage videos reach millions (checked 2026-12-27)
YouTube searches in Bangla, sorted by views. These are the winners only, so they show what is possible, not what is usual;
newer videos in the same searches often had under 3,000 views. Views of most Shorts could not be read.

| Video | Length | Views |
|---|---|---|
| Luckiest People Caught On Camera (Noman's Show) | 10:25 | 4.8M |
| Strangest plane / machine (অদ্ভুত মেশিন) | 4:47 | 4.0M |
| 10 zoo moments caught on camera (Apni Ki Janen?) | 8:09 | 2.75M |
| 10 scariest machines (অদ্ভুত মেশিন) | 6:56 | 1.4M |
| Earthquake CCTV in Bangladesh (Prothom Alo) | 0:47 | 1.36M |

Lesson: real footage with a storyteller, the wildest moment last, and events close to home. These channels win with long videos, but ours
does not (about 40 views on average against about 400 for Shorts), so we use the idea in Shorts only.

## What only you can do (each one helps a lot)

| Step | Why it matters | How |
|---|---|---|
| ~~Verify the channel by phone~~ | Done (already verified, 2026-12-16) | |
| **Connect the Facebook Page** | In Bangladesh, Facebook Reels reach far more people than YouTube for a new creator. The engine can post every video there too, for free | Ask Claude to "connect Facebook" |
| **Add YouTube Analytics** | The engine learns from watch time, % watched and subscribers gained per video, not just views | Being connected on 2026-12-16: `tools/connect_analytics.py` |
| **Share each new video once** | The first viewers in the first hour decide how far YouTube pushes a video. Real people from your Facebook, WhatsApp and Messenger count | Share the link. Never ask people to "watch and like for support" in bulk, and never use exchange groups |
| **Pin the first comment** | Pinned questions get more replies, which helps the video | YouTube Studio → Comments → ⋮ → Pin |
| ~~Channel art~~ | Done: the owner uploaded the new logo and banner (2026-12-16) | Description and keywords: `branding/CHANNEL_TEXT.md` |

## Honest expectations
- Growth on YouTube is uneven: most videos get little, and then one gets picked up.
- Watching your own videos doesn't help. YouTube recognises its owner's views.
- Plan in weeks, not days. Review on the dashboard which topics earn real views, and tell Claude what to change.
