# Trend engine

A free, 24/7 cloud system that finds what's trending, picks the topics most likely to get views,
writes and narrates an original video (Shorts/Reels and long videos), and posts it to YouTube and a Facebook Page.
It also learns from each video's views. You control everything from a phone dashboard.

- **Runs on:** GitHub Actions (hourly) + GitHub Pages (dashboard)
- **Trends:** Google Trends + YouTube trending
- **AI:** Google Gemini free tier (ranking, web-grounded research, scripts, titles, tags)
- **Video:** Edge neural voices, Pixabay/Pexels stock footage, ffmpeg with burned-in captions (Bangla supported)
- **Posting:** YouTube Data API, Facebook Graph API (Page videos and Reels)

Start with **[SETUP.md](SETUP.md)**.

| Folder | What it is |
|---|---|
| `engine/` | The Python engine (`main.py` runs one cycle) |
| `index.html` | The dashboard |
| `control.json` | Your settings and on/off switch (the dashboard edits it) |
| `data/` | Logs, trend analysis, videos and usage, written by the engine |
| `tools/` | One-time helpers to connect YouTube and Facebook |
