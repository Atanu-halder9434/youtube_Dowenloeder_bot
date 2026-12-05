#!/usr/bin/env bash
# Install the bot as a systemd service so it starts on boot and restarts itself.
#
#   bash deploy/install.sh --dry-run     # show the unit file, change nothing
#   sudo bash deploy/install.sh          # install, enable and start
#
# Works for any install path: it uses the folder this script lives in.

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="$(id -un)"
SERVICE_NAME="ytbot"
UNIT="/etc/systemd/system/${SERVICE_NAME}.service"
DRY_RUN=0

for arg in "$@"; do
    case "$arg" in
        --dry-run|-n) DRY_RUN=1 ;;
        -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

# ---- sanity checks -------------------------------------------------------
if [[ ! -f "$DIR/bot.py" ]]; then
    echo "bot.py not found in $DIR — run this from inside the project." >&2
    exit 1
fi
if [[ ! -f "$DIR/.env" ]]; then
    echo ".env is missing. Copy .env.example to .env and add BOT_TOKEN first." >&2
    exit 1
fi
if [[ ! -x "$DIR/venv/bin/python" ]]; then
    echo "venv is missing. Run: python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt" >&2
    exit 1
fi
if ! "$DIR/venv/bin/python" -c "import telegram, yt_dlp" 2>/dev/null; then
    echo "Dependencies are not installed in venv. Run: venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

if command -v ffmpeg >/dev/null 2>&1; then
    FFMPEG_LINE=""
else
    FFMPEG_LINE=""
    echo "warning: ffmpeg not found — 1080p/4K merging and MP3 will fail." >&2
fi

# ---- the unit ------------------------------------------------------------
read -r -d '' UNIT_BODY <<EOF || true
[Unit]
Description=Media Downloader Telegram Bot
After=network-online.target docker.service
Wants=network-online.target
# give the network a moment after a power cut
StartLimitIntervalSec=0

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${DIR}
EnvironmentFile=${DIR}/.env
ExecStart=${DIR}/venv/bin/python ${DIR}/bot.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

if [[ "$DRY_RUN" == "1" ]]; then
    echo "--- $UNIT (dry run, nothing written) ---"
    printf '%s\n' "$UNIT_BODY"
    exit 0
fi

if [[ "$(id -u)" != "0" ]]; then
    echo "Run with sudo: sudo bash deploy/install.sh" >&2
    exit 1
fi

# ---- install -------------------------------------------------------------
printf '%s\n' "$UNIT_BODY" > "$UNIT"
systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"

# docker (for the local Bot API server) should also come back after a reboot
if systemctl list-unit-files docker.service >/dev/null 2>&1; then
    systemctl enable --now docker 2>/dev/null || true
fi

sleep 2
systemctl --no-pager --full status "$SERVICE_NAME" || true

cat <<EOF

Installed. Useful commands:
  journalctl -u ${SERVICE_NAME} -f      live logs
  sudo systemctl restart ${SERVICE_NAME}
  sudo systemctl stop ${SERVICE_NAME}
  sudo systemctl disable ${SERVICE_NAME}

The bot now starts automatically when the machine boots.
If a power cut leaves the PC off, enable "Restore on AC Power Loss" in the BIOS,
otherwise the PC stays off and no service can help.
EOF
