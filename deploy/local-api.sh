#!/usr/bin/env bash
# Turn on a local Telegram Bot API server, so the bot can upload up to 2000 MB
# instead of 50 MB. Compression is then no longer needed.
#
#   sudo bash deploy/local-api.sh --dry-run     # show every step, change nothing
#   sudo bash deploy/local-api.sh               # do it
#
# You need api_id and api_hash from https://my.telegram.org/apps
# (Development Tools -> create an app). The script asks for them.

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONTAINER="telegram-bot-api"
PORT="${LOCAL_API_PORT:-8081}"
DRY_RUN=0

for arg in "$@"; do
    case "$arg" in
        --dry-run|-n) DRY_RUN=1 ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
run() {
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "   [dry-run] $*"
    else
        "$@"
    fi
}

# ---------- 1. credentials -------------------------------------------------
API_ID="${TELEGRAM_API_ID:-}"
API_HASH="${TELEGRAM_API_HASH:-}"

if [[ -z "$API_ID" || -z "$API_HASH" ]]; then
    if [[ "$DRY_RUN" == "1" ]]; then
        API_ID="<api_id>"; API_HASH="<api_hash>"
    else
        cat <<'EOF'
Get these from https://my.telegram.org/apps
  Development Tools -> Create application -> App api_id / App api_hash
EOF
        read -r -p "api_id:   " API_ID
        read -r -p "api_hash: " API_HASH
    fi
fi

if [[ ! "$API_ID" =~ ^[0-9]+$ ]]; then
    echo "api_id must be digits only, got: $API_ID" >&2
    exit 1
fi
if [[ ! "$API_HASH" =~ ^[0-9a-fA-F]{32}$ ]]; then
    echo "api_hash must be 32 hex characters, got ${#API_HASH} characters" >&2
    exit 1
fi

# ---------- 2. the bot token, to prove the server works --------------------
if [[ ! -f "$DIR/.env" ]]; then
    echo ".env not found in $DIR — set up the bot first." >&2
    exit 1
fi
BOT_TOKEN="$(grep -E '^BOT_TOKEN=' "$DIR/.env" | head -1 | cut -d= -f2- | tr -d '"'"'"' ')"
if [[ -z "$BOT_TOKEN" ]]; then
    echo "BOT_TOKEN is empty in $DIR/.env" >&2
    exit 1
fi

# ---------- 3. docker ------------------------------------------------------
if ! command -v docker >/dev/null 2>&1; then
    say "Installing docker"
    run apt-get update -qq
    run apt-get install -y docker.io
    run systemctl enable --now docker
fi

say "Pulling the Bot API server image"
# The upstream name is not published on Docker Hub; aiogram builds the same
# tdlib server daily for every architecture. Try both, first one wins.
IMAGE=""
for candidate in aiogram/telegram-bot-api:latest tdlib/telegram-bot-api:latest; do
    if [[ "$DRY_RUN" == "1" ]]; then
        IMAGE="$candidate"
        echo "   [dry-run] docker pull $candidate"
        break
    fi
    if docker pull "$candidate" >/dev/null 2>&1; then
        IMAGE="$candidate"
        echo "   using $candidate"
        break
    fi
    echo "   $candidate not available, trying the next one"
done
if [[ -z "$IMAGE" ]]; then
    cat >&2 <<'EOF'
Could not pull either image. Build the server from source instead:

  sudo apt install -y cmake g++ git make zlib1g-dev libssl-dev
  git clone --depth 1 https://github.com/tdlib/telegram-bot-api.git
  cd telegram-bot-api && mkdir build && cd build
  cmake -DCMAKE_BUILD_TYPE=Release .. && cmake --build . --target install
  cd ~ && telegram-bot-api --api-id=<id> --api-hash=<hash> --local       --http-port=8081 --dir=/var/lib/telegram-bot-api
EOF
    exit 1
fi

say "Starting the server on port $PORT"
if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "$CONTAINER"; then
    run docker rm -f "$CONTAINER"
fi
run docker run -d --name "$CONTAINER" \
    -p "127.0.0.1:${PORT}:8081" \
    -e TELEGRAM_API_ID="$API_ID" \
    -e TELEGRAM_API_HASH="$API_HASH" \
    -e TELEGRAM_LOCAL=1 \
    -v "${CONTAINER}-data:/var/lib/telegram-bot-api" \
    --restart unless-stopped \
    "$IMAGE"

# podman honours --restart only after podman-restart.service is enabled, and on
# Parrot / some Debian images `docker` is podman underneath.
if command -v podman >/dev/null 2>&1; then
    run systemctl enable --now podman-restart.service || true
fi

if [[ "$DRY_RUN" == "1" ]]; then
    say "Dry run finished — nothing was changed."
    exit 0
fi

say "Waiting for the server to answer"
for i in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:${PORT}/bot${BOT_TOKEN}/getMe" >/dev/null 2>&1; then
        echo "   server is up"
        break
    fi
    sleep 1
    if [[ "$i" == "30" ]]; then
        echo "Server did not answer in 30s. Its log:" >&2
        docker logs "$CONTAINER" --tail 40 >&2 || true
        exit 1
    fi
done

# ---------- 4. point the bot at it ----------------------------------------
say "Updating $DIR/.env"
cp "$DIR/.env" "$DIR/.env.bak.$(date +%s)"
set_env() {
    local key="$1" value="$2"
    if grep -qE "^${key}=" "$DIR/.env"; then
        # replace the line (the value has no slashes, so a plain sed is safe)
        sed -i "s|^${key}=.*|${key}=${value}|" "$DIR/.env"
    else
        printf '%s=%s\n' "$key" "$value" >> "$DIR/.env"
    fi
}
set_env BOT_API_BASE_URL "http://127.0.0.1:${PORT}/bot"
set_env MAX_FILE_MB "2000"
grep -E '^(BOT_API_BASE_URL|MAX_FILE_MB)=' "$DIR/.env"

# ---------- 5. restart the bot --------------------------------------------
if systemctl list-unit-files ytbot.service >/dev/null 2>&1; then
    say "Restarting ytbot"
    run systemctl restart ytbot
    sleep 3
    systemctl --no-pager -l status ytbot | head -12 || true
else
    say "ytbot.service is not installed — start the bot yourself to pick this up"
fi

cat <<EOF

Done. The bot now uploads through your own Bot API server:
  upload limit : 2000 MB   (was 50 MB)
  compression  : no longer needed
  server       : docker container "$CONTAINER", starts on boot

Check it in Telegram: /version, then download a 4K video — no ⚠️ on the buttons.

Server logs : docker logs -f $CONTAINER      (sudo if `docker ps` says podman)
Undo        : docker rm -f $CONTAINER
              then in .env remove BOT_API_BASE_URL and set MAX_FILE_MB=50
EOF
