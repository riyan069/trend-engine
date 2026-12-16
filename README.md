# Trend engine

A free, 24/7 cloud system that finds what's trending in Bangladesh, picks the topics most likely to get views,
writes and narrates an original Bangla video (YouTube Shorts and long videos), and posts it to the channel
**Trend Bangla (@trendbanglabd)**. It learns from views, likes and comments, replies to viewers, and you control
everything from a dashboard: https://riyan069.github.io/trend-engine/

- **Runs on:** GitHub Actions. Each cycle wakes the next one about 20 minutes later, plus GitHub's own timer as a backup. The dashboard is on GitHub Pages.
- **Trends and demand:** Google Trends (Bangladesh), YouTube trending (Bangladesh), and YouTube search suggestions (what people actually type into YouTube).
- **Facts:** Google News (last 3 days, English and Bangla).
- **AI:** Google Gemini free tier, for ranking topics, writing scripts, titles, tags and descriptions, and replying to comments.
- **Voice:** Gemini natural voice "Puck", with a Microsoft Edge voice as backup.
- **Pictures:** real free-licensed photos from Wikimedia Commons (credited in the description), Cloudflare AI pictures, and Pollinations as backup. Political people and topics are blocked.
- **Video:** ffmpeg, with Bangla captions, a hook box, pop-up fact cards and a progress bar on Shorts.
- **Posting:** YouTube Data API: upload, English title and description, playlist, first comment, and replies to viewers. Facebook is coded but not connected.

Start with **[SETUP.md](SETUP.md)**. What changed and why: **[docs/CHANGELOG.md](docs/CHANGELOG.md)**.
How the engine tries to grow views and subscribers, and what only you can do: **[docs/GROWTH.md](docs/GROWTH.md)**.

| Folder | What it is |
|---|---|
| `engine/` | The Python engine (`main.py` runs one cycle) |
| `index.html` | The dashboard |
| `control.json` | Your settings and on/off switch (the dashboard edits it) |
| `data/` | Logs, trend analysis, videos, usage and viewer feedback, written by the engine |
| `docs/` | Change log and growth guide |
| `tools/` | One-time helpers to connect YouTube and Facebook |
