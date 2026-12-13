# Trend engine: setup guide

Every service here is free and needs no payment card. It takes about 45 minutes, once.
After that the engine runs in the cloud 24/7. You control it from the dashboard on your phone.

## 1. Put the code on GitHub
1. Create a new **public** repository, for example `trend-engine`. It has to be public, because public
   repositories get unlimited free GitHub Actions minutes. Your keys stay private in Secrets.
2. Upload all of these files to it, keeping the folders as they are.
3. In the repository, open **Settings → Pages**. Set Source to *Deploy from a branch*, branch `main`, folder `/ (root)`.
   Your dashboard will be at `https://YOUR-NAME.github.io/trend-engine/`.
4. Open **Settings → Actions → General → Workflow permissions** and choose *Read and write permissions*.

## 2. Get the free AI key (Google Gemini)
1. Go to https://aistudio.google.com/apikey and sign in with Google.
2. Click **Create API key** and copy it.
3. In GitHub, go to **Settings → Secrets and variables → Actions → New repository secret**.
   Add a secret named `GEMINI_API_KEY` with the key as its value.

## 3. Get the free stock-footage key (Pixabay)
1. Sign up for free at https://pixabay.com/accounts/register/ and confirm your email.
2. Open https://pixabay.com/api/docs/ while logged in. Your key is shown in green under
   **Parameters → key (required)**. Copy it.
3. Add it as the secret `PIXABAY_API_KEY`.
4. Optional: if Pexels starts giving out keys again (https://www.pexels.com/api/), you can also add `PEXELS_API_KEY`
   for more vertical footage. The engine uses whichever keys it finds.

## 3b. Free AI pictures (Cloudflare Workers AI)
Each scene gets an AI picture that shows what the voice is saying. Cloudflare gives about 100 free pictures a day, with no card.
1. Sign up at https://dash.cloudflare.com/sign-up and verify your email.
2. Copy your **Account ID**: on the dashboard home page, open the menu next to your account name and click
   *Copy account ID*. It is also in the address bar after `dash.cloudflare.com/`.
3. Open https://dash.cloudflare.com/profile/api-tokens and choose **Create Token**. Use the **Workers AI** template
   (or *Create Custom Token* with *Account → Workers AI → Read* and *Edit*), then *Continue to summary* and *Create Token*. Copy the token.
4. Add two GitHub secrets: `CF_ACCOUNT_ID` and `CF_API_TOKEN`.

Without these, the engine uses a slower free picture service (one picture every 45 seconds, sometimes busy),
then stock video.

## 4. Connect YouTube
1. Go to https://console.cloud.google.com/ and create a project, for example "trend engine".
2. Open **APIs & Services → Library**, search for **YouTube Data API v3** and click *Enable*.
3. Open **APIs & Services → OAuth consent screen** (also called "Google Auth Platform"):
   - User type: **External**. Fill in the app name and your email.
   - Add yourself as a **test user**.
   - Then click **Publish app** so it is "In production". If you skip this, the login expires every 7 days.
     You do not need Google's verification to use it yourself.
4. Open **Credentials → Create credentials → OAuth client ID**, choose type **Desktop app**, then download the JSON file.
5. On a computer, run:
   ```
   pip install google-auth-oauthlib
   python tools/get_youtube_token.py client_secret_XXXX.json
   ```
   Log in with the account that owns your channel. If you see an "unverified app" screen, click
   *Advanced → Go to (your app)*. The script prints three values. Add each as a secret:
   `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.

> **Important:** YouTube keeps videos uploaded from a new, unaudited API project **private**.
> To let the engine post publicly, fill in the free
> [YouTube API audit form](https://support.google.com/youtube/contact/yt_api_form). Approval usually takes 1–4 weeks.
> Until then, open YouTube Studio and switch each video to Public yourself. Facebook has no such limit.

## 5. Connect your Facebook Page
1. Go to https://developers.facebook.com/, choose **My Apps → Create app**, pick the type *Other* and then *Business*.
2. Open **Tools → Graph API Explorer** and select your app. Click *Generate Access Token* and allow these
   permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`, `read_insights`.
   Select your Page when asked.
3. Copy that token, plus your **App ID** and **App Secret** from *App settings → Basic*, then run:
   ```
   python tools/get_facebook_token.py
   ```
4. Add the printed values as the secrets `FB_PAGE_ID` and `FB_PAGE_TOKEN`. This Page token does not expire.

## 6. Connect the dashboard
1. Go to GitHub **Settings (your profile) → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. For *Repository access*, choose **Only select repositories**, then pick `trend-engine`.
3. Under *Permissions*, set **Contents: Read and write** and **Actions: Read and write**.
4. Copy the token, open your dashboard, go to **Setup** and paste it. It is stored only on that device.

## 7. Start
Press **Start** on the dashboard. The first cycle runs right away, then every hour.
Watch **Live activity** to see what it is analysing. New videos appear under **Approve**.

### Good to know
- **Approval mode** is the default: you watch each video and tap *Approve*. Switch to **Auto** once you trust the quality.
- About 4–5 videos a day is the free maximum, because YouTube allows about 6 uploads a day.
  Posting more often also lowers the reach of each video.
- Generated videos are stored in the repository's Releases, which anyone can open because the repository is public.
- The voice uses Microsoft Edge's free neural voices through the open-source `edge-tts` tool. This is not an official
  API. If it ever stops working, the Live activity log will show a voice error.
- Google may use free-tier Gemini prompts to improve its products. Don't put private information into settings.
- If the engine stays stopped for 60 days, GitHub pauses the hourly schedule. Pressing Start turns it back on.
