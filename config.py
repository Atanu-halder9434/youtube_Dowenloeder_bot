"""Bot configuration, read from environment variables (or a .env file)."""

from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# A bot token is exactly one colon: <digits>:<35 chars from A-Z a-z 0-9 _ ->
TOKEN_RE = re.compile(r"^\d{5,12}:[A-Za-z0-9_-]{30,45}$")


@dataclass(frozen=True)
class Settings:
    """Everything the bot needs to run, resolved once at startup."""

    bot_token: str
    max_file_mb: int
    max_concurrent: int
    work_dir: str
    cookies_file: str | None
    proxy: str | None
    allowed_users: frozenset[int]
    api_base_url: str | None = None
    fragments: int = 8
    split_large_files: bool = False


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"{name} must be a number, got {raw!r}") from exc


def load_settings() -> Settings:
    """Read .env / environment and return validated settings."""
    load_dotenv()

    token = (os.getenv("BOT_TOKEN") or "").strip().strip('"').strip("'")
    if not token:
        raise SystemExit(
            "BOT_TOKEN is missing. Copy .env.example to .env and paste the token "
            "from @BotFather (send /newbot or /mybots -> API Token)."
        )
    if not TOKEN_RE.match(token):
        raise SystemExit(
            "BOT_TOKEN looks wrong: " + repr(token) + "\n"
            "A token has exactly ONE colon and no spaces:\n"
            "    <bot id>:<35 characters>      e.g. 8123456789:AAHxyz...\n"
            "Common mistake: leaving the example number from .env.example in front,\n"
            "which gives two colons. Paste only what @BotFather sent you."
        )

    work_dir = (os.getenv("WORK_DIR") or "/tmp/ytbot").strip()
    Path(work_dir).mkdir(parents=True, exist_ok=True)

    cookies = (os.getenv("COOKIES_FILE") or "").strip()
    cookies_b64 = (os.getenv("COOKIES_B64") or "").strip()

    # Hosts with an ephemeral disk (Render, containers) wipe cookies.txt on every
    # restart, so the file can also arrive base64-encoded in an env var. It is
    # written into WORK_DIR at startup and used exactly like COOKIES_FILE.
    if cookies_b64 and not cookies:
        try:
            raw = base64.b64decode(cookies_b64, validate=False)
        except (binascii.Error, ValueError) as exc:
            raise SystemExit(f"COOKIES_B64 is not valid base64: {exc}") from exc
        if not raw.strip() or b"\t" not in raw:
            raise SystemExit(
                "COOKIES_B64 decoded, but it does not look like a Netscape "
                "cookies.txt (no tab-separated columns). Export it again with a "
                "'Get cookies.txt' browser extension."
            )
        cookie_path = Path(work_dir) / "cookies.txt"
        cookie_path.write_bytes(raw)
        cookie_path.chmod(0o600)
        cookies = str(cookie_path)

    if cookies and not Path(cookies).is_file():
        raise SystemExit(f"COOKIES_FILE points to a missing file: {cookies}")

    # python-telegram-bot appends the token straight to this string, so it must
    # end in "/bot". Both "http://localhost:8081" and "http://localhost:8081/bot"
    # are accepted and normalised.
    api_base = (os.getenv("BOT_API_BASE_URL") or "").strip().rstrip("/")
    if api_base and not api_base.endswith("/bot"):
        api_base += "/bot"

    allowed = frozenset(
        int(part)
        for part in (os.getenv("ALLOWED_USER_IDS") or "").replace(" ", "").split(",")
        if part
    )

    return Settings(
        bot_token=token,
        max_file_mb=_env_int("MAX_FILE_MB", 50),
        max_concurrent=max(1, _env_int("MAX_CONCURRENT", 2)),
        work_dir=work_dir,
        cookies_file=cookies or None,
        proxy=(os.getenv("PROXY") or "").strip() or None,
        allowed_users=allowed,
        api_base_url=api_base or None,
        fragments=max(1, min(32, _env_int("FRAGMENTS", 8))),
        split_large_files=(os.getenv("SPLIT_LARGE_FILES") or "").strip().lower()
        in {"1", "true", "yes", "on"},
    )
