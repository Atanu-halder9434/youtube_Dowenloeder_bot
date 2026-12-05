<div align="center">

# 🎬 Media Downloader Bot

**Paste a link from any site → get Video (up to 4K), MP3 audio, or the full-resolution thumbnail — right inside Telegram.**

No ads. No shady download sites. No API keys. Runs on your own machine.

> 🖥️ **Want it online 24x7 for ₹0?** Follow [DEPLOY_FREE.md](DEPLOY_FREE.md) — Render (no card), Oracle Always Free, GCP e2-micro, or an old phone with Termux.

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![python-telegram-bot](https://img.shields.io/badge/python--telegram--bot-21%2B-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white)](https://python-telegram-bot.org/)
[![yt-dlp](https://img.shields.io/badge/powered%20by-yt--dlp-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://github.com/yt-dlp/yt-dlp)
[![ffmpeg](https://img.shields.io/badge/needs-ffmpeg-007808?style=for-the-badge&logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
[![Status](https://img.shields.io/badge/status-working-brightgreen?style=for-the-badge)]()
[![Version](https://img.shields.io/badge/version-1.0.0-blueviolet?style=for-the-badge)]()

</div>

---

## 📚 Table of Contents

| | |
|---|---|
| [✨ What it does](#-what-it-does) | [🚀 Quick start](#-quick-start) |
| [🎛️ Formats you get](#️-formats-you-get) | [🐳 Run with Docker](#-run-with-docker) |
| [⚙️ Settings](#️-settings) | [🗂️ Project structure](#️-project-structure) |
| [🧠 How a download works](#-how-a-download-works) | [🩺 Troubleshooting](#-troubleshooting) |
| [⚖️ Legal](#️-legal) | [📌 Version](#-version) |

---

## ✨ What it does

<table>
<tr>
<td width="50%" valign="top">

### 🎬 Video
- 360p / 480p / 720p / 1080p / **4K-or-best**
- Merged to **MP4 (H.264 + AAC)** — plays on every phone, TV and browser
- `supports_streaming` on, so it seeks while downloading in Telegram

</td>
<td width="50%" valign="top">

### 🎵 Audio
- **MP3 320 kbps** or **192 kbps**
- Title, artist and cover art attached automatically
- Perfect for music, podcasts, lectures

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🖼️ Thumbnail
- **Highest resolution available**
- Sent as a **file**, so Telegram never compresses it
- Handy for re-uploads, edits, playlists

</td>
<td width="50%" valign="top">

### ⚡ Nice touches
- Live progress: percent, speed, ETA
- ⛔ **Cancel** button on every job
- Works with YouTube, Shorts, `youtu.be`, music.youtube **and every other yt-dlp site**
- Playlist link → downloads only the first video
- Auto-cleanup of temp files after every job

</td>
</tr>
</table>

---

## 🎛️ Formats you get

| Button | What happens | Typical file |
|:--|:--|:--|
| `🎬 1080p` | best video ≤1080p + best audio, merged | `.mp4` (H.264/AAC) |
| `🎬 720p` | best video ≤720p + best audio, merged | `.mp4` |
| `🎬 480p` | best video ≤480p + best audio, merged | `.mp4` |
| `🎬 360p` | smallest watchable, fastest download | `.mp4` |
| `🎬 4K / Best` | highest resolution the video offers | `.mp4` |
| `🎵 MP3 320k` | audio only, converted to MP3 | `.mp3` |
| `🎵 MP3 192k` | audio only, smaller file | `.mp3` |
| `🖼 Thumbnail` | max-res thumbnail | `.jpg` |

> **Format preference:** the selector asks for `avc1` (H.264) + `mp4a` (AAC) first, then falls back to any codec. That is why the output plays everywhere instead of only in VLC.

### Sizes are checked before the download, not after

Every button shows the estimated size, and a `⚠️` marks the ones Telegram will
refuse. If you pick one of those, the bot does not waste ten minutes downloading
600 MB and then give up — it picks the **best quality that fits** and tells you:

```
ℹ️ 4K / best would be about 610.0 MB — over the 50 MB limit.
Downloading 480p (~30.0 MB) instead.
```

If even the smallest video does not fit — a two-hour talk where 360p alone is
155 MB — the bot does not give up. It downloads that smallest version and
**re-encodes it with ffmpeg to fit the limit**:

```
⚠️ This video is too big for the 50 MB Telegram limit — even 360p is about 155.3 MB.
Downloading the smallest version and compressing it to fit. Quality will drop.
For full quality run a local Bot API server (BOT_API_BASE_URL) — see DEPLOY_FREE.md.
```

The bitrate is computed from the duration (video bitrate = limit ÷ duration, minus
64 kbps audio), the resolution follows the bitrate (360p under 350 kbps, 480p under
700, 720p under 1.5 Mbps), and it retries once at 70% if the first pass is still too
big. Audio gets the same treatment: a long video drops from 320 kbps to 192, and if
that is still too big it is re-encoded at the bitrate that fits, down to a 32 kbps
floor.

The estimate is video + audio, because YouTube and most sites serve those as two
separate streams — a 4K video stream alone looks small until you add the audio.

---

## 🌍 Supported sites

Anything [yt-dlp](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)
supports — around **1,750 extractors** in a current build. Send `/sites` in the
chat to see the count for your install.

| Works out of the box | Needs a `cookies.txt` |
|:--|:--|
| YouTube, Shorts, `youtu.be`, music.youtube | Instagram (posts, reels, IGTV) |
| Vimeo, Dailymotion, Odysee, Bilibili | Facebook (private / age-gated) |
| SoundCloud, Bandcamp, Mixcloud | X / Twitter (some posts) |
| Reddit, Twitch clips, Streamable | TikTok (region-locked ones) |
| News sites, podcasts, direct `.mp4` / `.m3u8` links | anything behind a login |

Two limits that are not site-specific:

- **One item per link.** A playlist, channel or Instagram carousel downloads its
  first item; the preview says so before you pick a format.
- **No thumbnail?** Some sites don't publish one — the preview is text only and
  the thumbnail button says so instead of failing.

The video selector prefers H.264 + AAC (plays everywhere), then falls back to any
codec, then to a single muxed file — that last step is what makes sites like X,
Reddit and news portals work, because they serve one file instead of separate
video and audio streams.

### Cookies on a hosted bot — whose account is it?

The cookies are **yours, the bot owner's**. There is one `cookies.txt` on the
server and every user of the bot downloads through it. Users never upload
anything.

| Where the bot runs | How to give it cookies |
|:--|:--|
| Your PC, a VPS, a phone | put the file anywhere, set `COOKIES_FILE=/path/cookies.txt` |
| Render, Docker, any host with an ephemeral disk | `base64 -w0 cookies.txt`, paste the output into `COOKIES_B64` — the bot writes the file into `WORK_DIR` on every start |

Two rules that matter:

- **Use a throwaway account**, not your main Instagram/Facebook/Google login.
  Cookies are a full session; if the account gets locked, every download through
  it stops working.
- **Cookies expire.** When Instagram/TikTok suddenly says "login required" again,
  export a fresh `cookies.txt` and replace the env var.

---

## 🚀 Quick start

### 1️⃣ Requirements

| Need | Why |
|---|---|
| 🐍 **Python 3.10+** | runs the bot |
| 🎞️ **ffmpeg** on `PATH` | merges 1080p/4K video+audio, converts MP3 |
| 🤖 **Bot token** from [@BotFather](https://t.me/BotFather) | talks to Telegram |

### 2️⃣ Install

```bash
git clone https://github.com/Atanu-halder9434/youtube_Dowenloeder_bot.git
cd youtube_Dowenloeder_bot

python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

### 3️⃣ Install ffmpeg

```bash
sudo apt install ffmpeg           # Debian / Ubuntu / Mint
brew install ffmpeg               # macOS
winget install Gyan.FFmpeg        # Windows
```

### 4️⃣ Add your token

```bash
cp .env.example .env
nano .env                         # put BOT_TOKEN=123456:ABC... here
```

### 5️⃣ Run

```bash
python bot.py
```

```text
2026-12-04 05:38:11 INFO ytbot: YouTube Downloader Bot v1.0.0 starting
2026-12-04 05:38:11 INFO ytbot: Polling for updates…
```

Open your bot in Telegram → **Start** → paste a link → tap a format. Done. 🎉

---

## 🐳 Run with Docker

```bash
docker build -t ytdl-bot .

docker run -d --restart unless-stopped \
  --env-file .env \
  -v "$PWD/cookies.txt:/app/cookies.txt:ro" \
  ytdl-bot
```

The image ships **ffmpeg** already, so 1080p and MP3 work out of the box.

---

## ⚡ Speed and huge files

**Speed.** Each YouTube fragment is slow on its own, so the bot downloads
`FRAGMENTS` of them at once (default 8, up to 32), with chunked HTTP and 10
retries. Raising it to 12–16 usually helps on a fast line; past that the server
becomes the limit, not your connection. `MAX_CONCURRENT=1` on a small machine
keeps two big downloads from fighting each other.

**Files bigger than the limit.** With a local Bot API server the limit is
2000 MB. A 3 GB video is not shrunk — it is cut into parts with `ffmpeg -c copy`,
which takes seconds because nothing is re-encoded, and uploaded as
`Part 1/3`, `Part 2/3`, `Part 3/3`. Each part is checked against the limit before
it is sent; if a keyframe lands badly and a part comes out too big, the cut is
retried at a shorter segment length.

Compression only happens when a single part still cannot fit — that is the last
resort, not the first.

A 147-minute video inside 50 MB works out to 60 kbps, so the bot refuses instead
of spending an hour and a half encoding something nobody would watch:

```
❌ This video is 147 minutes long. In 50 MB it would have to run at 60 kbps — too low to watch.

What actually works:
• 🎵 MP3 — audio fits fine at this length
• run a local Bot API server (2000 MB) — `sudo bash deploy/local-api.sh`
• `SPLIT_LARGE_FILES=1` in .env — sends it in parts
```

**Very long videos.** There is no duration limit in the code: a 4-hour podcast or
an 11-hour archive downloads fine. The only ceiling is Telegram's 2000 MB, and
that decides the quality:

| Video length | Bitrate that fits 2000 MB | What you get |
|:--|:--|:--|
| 1 hour | ~4.4 Mbps | 1080p |
| 4 hours | ~1.1 Mbps | ~720p |
| 11 hours | ~0.4 Mbps | ~360p |

For long videos the bot first looks for a quality that fits **without**
re-encoding — a 144p or 240p stream of an 11-hour video is often under 2000 MB
and arrives in minutes. Only if nothing fits does it encode, and anything over
2 hours switches to the `ultrafast` preset (roughly half the time, slightly
bigger file) and tells you how long to expect.

| Situation | What the bot does |
|:--|:--|
| fits the limit | uploads as is, full quality |
| bigger than the limit | **compresses the whole video into one file** — full length, no parts |
| the budget would force an unwatchable bitrate | refuses and explains the options |
| `SPLIT_LARGE_FILES=1` and limit ≥ 500 MB | cuts with `-c copy` and sends numbered parts instead |

One file is the default because that is what people want: a four-hour video
arrives as a four-hour video. Telegram caps a single bot upload at 2000 MB, so a
long 4K video has to be re-encoded down to that budget — roughly 1.1 Mbps for
four hours, which lands around 720p. Re-encoding hours of video takes a while
(the bot says so while it works).

---

## ⚙️ Settings

Everything lives in `.env` — no code editing needed.

| Key | Default | What it does |
|:--|:--|:--|
| `BOT_TOKEN` | — | 🔑 token from @BotFather (**required**) |
| `MAX_FILE_MB` | `50` | 📦 biggest file the bot will upload |
| `MAX_CONCURRENT` | `2` | 🧵 downloads running at the same time |
| `FRAGMENTS` | `8` | ⚡ parallel fragments per download (1-32), the speed knob |
| `WORK_DIR` | `/tmp/ytbot` | 🗃️ temp folder, emptied after each job |
| `COOKIES_FILE` | — | 🍪 `cookies.txt` for age-restricted videos and Instagram / TikTok / X |
| `COOKIES_B64` | — | 🍪 same cookies, base64 — for hosts that wipe the disk |
| `PROXY` | — | 🌐 proxy URL passed to yt-dlp |
| `BOT_API_BASE_URL` | — | 🖥️ local Bot API server → **2 GB uploads** |
| `ALLOWED_USER_IDS` | — | 👥 comma-separated Telegram ids; empty = public |
| `LOG_LEVEL` | `INFO` | 📝 `INFO` or `DEBUG` |

### 📦 About the 50 MB limit

Telegram's cloud Bot API refuses uploads over **50 MB**, so a 1080p video usually fails there.

| Option | How | Max |
|:--|:--|:--|
| 🌐 Cloud API | do nothing | 50 MB |
| 🖥️ [Local Bot API server](https://github.com/tdlib/telegram-bot-api) | `.env` → `BOT_API_BASE_URL=http://localhost:8081/bot` and `MAX_FILE_MB=2000` | **2 GB** |

When a file is too big the bot says so and suggests a lower quality — it never fails silently.

---

## 🗂️ Project structure

```text
youtube_downloader_bot/
│
├── 🎬 bot.py            Telegram handlers, format menu, progress bar, upload
├── ⬇️ downloader.py     yt-dlp wrapper: probe · thumbnail · video/audio download
├── ⚙️ config.py         .env settings, validation, local API URL normalisation
│
├── 📋 requirements.txt  python-telegram-bot · yt-dlp · python-dotenv
├── 🐳 Dockerfile        ffmpeg + python:3.12-slim, ready to run
├── 🔐 .env.example      every setting, documented
└── 📖 README.md         you are here
```

---

## 🧠 How a download works

```text
  ┌──────────┐   link    ┌──────────────┐   metadata   ┌────────────┐
  │  👤 User │ ────────▶ │   bot.py     │ ───────────▶ │   yt-dlp   │
  └──────────┘           └──────────────┘              └────────────┘
        ▲                        │                            │
        │   🎬 1080p / 🎵 MP3    │  probe + thumbnail         │
        │   🖼 thumbnail         ▼                            ▼
        │                 ┌──────────────┐   download   ┌────────────┐
        └──────────────── │  format menu │ ───────────▶ │  ffmpeg    │
             📤 file      └──────────────┘   merge/conv └────────────┘
                                │                            │
                                │  progress hook             │
                                ▼                            ▼
                          ┌──────────────┐            ┌────────────┐
                          │ status edit  │            │  temp dir  │
                          │ % · speed    │            │  (deleted) │
                          └──────────────┘            └────────────┘
```

1. **Probe** — `yt-dlp` reads title, duration, uploader and thumbnail without downloading.
2. **Menu** — a short token maps to the URL, so callback data stays under Telegram's 64-byte limit.
3. **Download** — runs in a worker thread (`asyncio.to_thread`), so the bot stays responsive for other users.
4. **Progress** — the yt-dlp hook is throttled to 1 edit / 2 s and pushed back to the event loop with `run_coroutine_threadsafe`.
5. **Deliver** — size checked against `MAX_FILE_MB`, then `send_video` / `send_audio` / `send_document`.
6. **Cleanup** — temp folder deleted in a `finally` block, even on cancel or error.

---

## 🩺 Troubleshooting

| 😖 Problem | 🛠️ Fix |
|:--|:--|
| **"Sign in to confirm you're not a bot"**, age-restricted, members-only | Export `cookies.txt` (Netscape format) with a browser extension, set `COOKIES_FILE`, restart |
| **Instagram / TikTok / Facebook: "login required" or empty result** | those sites block anonymous access — same cookies fix, logged in to that site |
| **A playlist link downloaded only one video** | by design: one item per link, the preview warns you |
| **Only 360p available**, 1080p missing | `ffmpeg` is not installed — separate video+audio streams can't be merged |
| `Unable to extract` / signature errors | YouTube changed something → `pip install -U yt-dlp` |
| Bot is silent | Check the terminal log — a wrong token prints `Unauthorized` |
| `File is 180 MB, over the 50 MB limit` | Use 480p/720p, or set up the local Bot API server |
| MP3 conversion fails | ffmpeg build without `libmp3lame` → install a full ffmpeg |
| Nothing downloads in Docker | Mount `cookies.txt` and check `--env-file .env` |

---

## ⚖️ Legal

> Download only what **you own** or what the platform and the rights holder allow.
> YouTube's Terms of Service forbid downloading content you have no rights to, and copyright stays with the creator.
> Use this for your own uploads, Creative Commons material, or content you have permission to keep.

---

## 📌 Version

Current build: **`v1.0.0`** — send `/version` in the chat to confirm which build is running.

<div align="center">

**⭐ If this saved you time, drop a star on the repo.**

Made with 🐍 Python · 📥 yt-dlp · 🎞️ ffmpeg · ✈️ Telegram

</div>
