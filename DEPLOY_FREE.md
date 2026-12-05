# Run this bot 24x7 for free

A realistic guide. The bot downloads video, merges it with ffmpeg and uploads it to
Telegram, so it needs more than the "free Telegram bot hosting" panels give you.

## What this bot actually needs

| Resource | Why |
|---|---|
| **1 GB RAM minimum**, 2 GB+ comfortable | ffmpeg merging a 1080p video + audio peaks around 500 MB–1 GB |
| **5 GB disk free** | a single 4K download can be 1–3 GB before upload |
| **ffmpeg installed** | otherwise you get 360p only (no merge, no MP3) |
| **Outgoing internet only** | the bot uses long polling, so no open port, no domain, no HTTPS |

> **Warning about "free Telegram bot hosting" panels** (256 MB RAM, 1 GB disk):
> they are fine for a text bot, not for this one. A 1080p merge will be killed by
> the memory limit and the disk fills after one or two downloads. Skip them.

---

## Option 0 — Render (online, no credit card)

The only online platform that gives a working free web service without a card.
Small, but it runs — with the right settings.

| | |
|---|---|
| RAM / CPU | **512 MB**, less than 1 CPU |
| Disk | ephemeral (wiped on every restart) |
| Free hours | 750 instance hours per month |
| Cost | ₹0, **no card** |
| Catch | spins down after **15 minutes** without traffic; wakes in ~1 minute |

### Deploy

1. Push this repo to GitHub (already done).
2. Go to [render.com](https://render.com) → sign up with GitHub (no card).
3. **New → Blueprint** → pick this repository → **Apply**.
   `render.yaml` in the repo already sets the plan, region, health check and env vars.
4. In the service → **Environment** → set `BOT_TOKEN` to your BotFather token → save.
5. Wait for the build (ffmpeg installs inside the image), then open the service URL.
   You should see `ok v1.0.1`.

The bot binds `$PORT` automatically when Render provides one, so it counts as a
healthy web service. Nothing to configure.

### Cookies on Render (the disk is wiped)

Render throws away local files on every restart, so a `cookies.txt` you upload
will vanish. Keep the cookies in an environment variable instead:

```bash
base64 -w0 cookies.txt          # copy the one long line it prints
```

Render → **Environment** → add `COOKIES_B64` = that line → save. The bot writes
`/tmp/ytbot/cookies.txt` at startup and uses it automatically.

These cookies belong to **your** account and are shared by every user of the bot,
so use a throwaway account — see the README section "Cookies on a hosted bot".

### Keep it awake

Render sleeps after 15 idle minutes, and a polling bot receives no HTTP traffic.
Add a free pinger so it never sleeps:

1. Sign up at [cron-job.org](https://cron-job.org) or [UptimeRobot](https://uptimerobot.com) (both free, no card).
2. Create a monitor for `https://<your-service>.onrender.com/` every **10 minutes**.
3. Done — the ping keeps the instance running and the bot keeps polling Telegram.

### What actually works on 512 MB

| Format | Works? | Note |
|---|---|---|
| 360p / 480p | yes | fast, safe |
| 720p | yes | usually fine, set `MAX_CONCURRENT=1` |
| 1080p | sometimes | ffmpeg may get killed on a long video |
| 4K | no | not enough RAM |
| MP3 320k | yes | audio-only is light |
| Thumbnail | yes | tiny |

> The 50 MB Telegram upload limit still applies, and 750 instance hours is about
> 31 days of one always-on service — enough for one bot, not for two.

---

## Option 1 — Oracle Cloud Always Free (best)

A real always-on VM, free for the life of the account.

| | |
|---|---|
| Shape | `VM.Standard.A1.Flex` (ARM) |
| Always Free allowance | **2 OCPU + 12 GB RAM** total, 200 GB block storage |
| Cost | ₹0 |
| Catch | card verification at signup, and free instances must stay in the home region |

1. Sign up at [cloud.oracle.com](https://cloud.oracle.com) and pick an Indian home
   region (Mumbai or Hyderabad).
2. **Compute → Instances → Create instance**
   - Image: **Ubuntu 24.04** (or 22.04)
   - Shape: **Ampere → VM.Standard.A1.Flex**, 2 OCPU, 12 GB memory
   - Boot volume: 47–100 GB
   - Upload your SSH public key, keep **Assign a public IPv4 address** on
3. SSH in and install:

```bash
ssh ubuntu@<your-public-ip>

sudo apt update && sudo apt install -y python3-venv python3-pip ffmpeg git
git clone https://github.com/Atanu-halder9434/youtube_Dowenloeder_bot.git
cd youtube_Dowenloeder_bot
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
nano .env          # BOT_TOKEN=... , MAX_CONCURRENT=1
```

4. Make it survive reboots and crashes with systemd:

```bash
sudo tee /etc/systemd/system/ytbot.service > /dev/null <<'EOF'
[Unit]
Description=YouTube Downloader Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/youtube_Dowenloeder_bot
EnvironmentFile=/home/ubuntu/youtube_Dowenloeder_bot/.env
ExecStart=/home/ubuntu/youtube_Dowenloeder_bot/venv/bin/python bot.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ytbot
sudo systemctl status ytbot          # should say active (running)
journalctl -u ytbot -f               # live logs
```

That is it — the bot now starts on boot and restarts itself after a crash.

> **Idle reclamation:** Oracle may reclaim Always Free instances that stay under
> 20% CPU / network / memory for 7 days. A quiet bot can look idle. Running 1 OCPU
> instead of 2 makes it less likely, but there is no guarantee — keep a backup of
> `.env` and the repo is on GitHub anyway.

---

## Option 2 — Google Cloud free e2-micro

| | |
|---|---|
| Shape | `e2-micro` (1 vCPU, **1 GB RAM**) |
| Free region | `us-west1`, `us-central1`, `us-east1` only |
| Disk | 30 GB standard PD |

Same steps as Oracle (Ubuntu image → apt → venv → systemd). 1 GB RAM is enough for
720p/1080p, but a 4K merge may be killed by the OOM killer. Add swap if you want 4K:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

---

## Option 3 — an old Android phone with Termux (no card, no cloud)

Free if you already have the phone, and it stays at home on your own Wi-Fi.

```bash
# in Termux (install from F-Droid, not the Play Store build)
pkg update && pkg install python ffmpeg git -y
git clone https://github.com/Atanu-halder9434/youtube_Dowenloeder_bot.git
cd youtube_Dowenloeder_bot
pip install -r requirements.txt
cp .env.example .env && nano .env      # BOT_TOKEN=...

termux-wake-lock                       # stops Android killing it
python bot.py
```

Keep it plugged in. Optional autostart: install the **Termux:Boot** add-on and put
`termux-wake-lock && cd ~/youtube_Dowenloeder_bot && python bot.py` in
`~/.termux/boot/start-bot.sh`.

A Raspberry Pi or an old laptop at home works the same way and is more reliable.

---

## Option 3b — your own PC as a service (survives a reboot)

Running `python bot.py` in a terminal means the bot dies the moment you close the
window or the power goes. Install it as a systemd service instead:

```bash
cd ~/Desktop/youtube_Dowenloeder_bot
bash deploy/install.sh --dry-run      # shows the unit file, changes nothing
sudo bash deploy/install.sh           # installs, enables, starts
```

What you get:

- starts automatically on every boot
- restarts itself 10 seconds after a crash
- logs in `journalctl -u ytbot -f` instead of a terminal you have to keep open
- `docker` enabled too, so a local Bot API server comes back with it

```bash
journalctl -u ytbot -f             # live logs
sudo systemctl restart ytbot
sudo systemctl stop ytbot
```

### A power cut still stops a PC

No service can start a machine that is off. Two things fix that:

1. **BIOS setting** — enable `Restore on AC Power Loss` / `AC Power Recovery` →
   `Power On`. The PC then boots by itself when the current returns and the
   service starts the bot a few seconds later.
2. **A phone beats a UPS you don't have.** An old Android on the charger has a
   battery, so a power cut does not stop it. Run the bot in Termux (Option 3) and
   it survives what the PC cannot.

---

## Raise the 50 MB limit — one command

The limit is Telegram's, not the bot's. A local Bot API server raises it to
**2000 MB**, after which nothing needs compressing.

```bash
cd ~/youtube_Dowenloeder_bot
sudo bash deploy/local-api.sh --dry-run    # shows every step
sudo bash deploy/local-api.sh              # installs docker, starts the server,
                                           # edits .env, restarts ytbot
```

It asks for two values from <https://my.telegram.org/apps> →
**Development Tools → Create application**:

| Field | Value |
|:--|:--|
| App title | `ytdl-bot` |
| Short name | `ytdlbot` |
| URL | leave empty |
| Platform | Other / Desktop |

Then it prints `App api_id` (digits) and `App api_hash` (32 hex characters).
The script validates both, starts `tdlib/telegram-bot-api` with
`--restart unless-stopped`, waits until `getMe` answers through it, sets
`BOT_API_BASE_URL` and `MAX_FILE_MB=2000` in `.env`, and restarts the bot.

Undo any time:

```bash
docker rm -f telegram-bot-api
# then in .env: remove BOT_API_BASE_URL, set MAX_FILE_MB=50
sudo systemctl restart ytbot
```

`api_hash` is account access — keep it out of screenshots, chats and git.

---

## Option 4 — your own PC (free, but not always on)

Fine for testing, or if the PC is on most of the day. Nothing to install beyond
ffmpeg, just run `python bot.py`. Use the Termux/Oracle path if you need it to stay
up while the PC is off.

---

## Problems you will hit on a cloud VM

| Problem | Fix |
|---|---|
| **"Sign in to confirm you're not a bot"** | datacenter IPs get challenged. Export `cookies.txt` from a browser, upload it to the VM, set `COOKIES_FILE=/home/ubuntu/youtube_Dowenloeder_bot/cookies.txt` |
| **`Sign in to confirm your age`** | same, cookies fix it |
| **File is 180 MB, over the 50 MB limit** | use 480p/720p, or run a local Bot API server and set `BOT_API_BASE_URL` |
| **Bot dies after a few downloads** | disk full — check `df -h`; temp files are deleted after each job, but a crashed job can leave some in `/tmp/ytbot` |
| **Downloads fail after a YouTube change** | `venv/bin/pip install -U yt-dlp && sudo systemctl restart ytbot` |
| **Two users download at once, VM crawls** | set `MAX_CONCURRENT=1` on a 1 GB machine |

Add a weekly yt-dlp update so the bot keeps working after YouTube changes:

```bash
sudo tee /etc/cron.weekly/ytdl-update > /dev/null <<'EOF'
#!/bin/sh
/home/ubuntu/youtube_Dowenloeder_bot/venv/bin/pip install -U yt-dlp -q
systemctl restart ytbot
EOF
sudo chmod +x /etc/cron.weekly/ytdl-update
```

---

## Quick comparison

| Option | Cost | RAM | Always on | Card needed | Verdict |
|---|---|---|---|---|---|
| Render (free web service) | ₹0 | 512 MB | with a pinger | **no** | online, small |
| Oracle Always Free | ₹0 | 12 GB | yes | yes (verify) | **best** |
| GCP e2-micro | ₹0 | 1 GB | yes | yes | good, 4K tight |
| Old Android + Termux | ₹0 | phone | home only | no | free-est |
| Raspberry Pi / old laptop | ₹0 | varies | home only | no | reliable |
| 256 MB bot-hosting panels | ₹0 | 256 MB | yes | no | **too small for this bot** |
| Koyeb free instance | ₹0 | 512 MB | scales to zero | **yes** ($29 hold) | no |
| Hugging Face Spaces | ₹0 | 16 GB | sleeps 48 h | no | Docker Spaces need PRO now |
