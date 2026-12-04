"""Bot configuration, read from environment variables (or a .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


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

    token = (os.getenv("BOT_TOKEN") or "").strip()
    if not token:
        raise SystemExit(
            "BOT_TOKEN is missing. Copy .env.example to .env and put your "
            "token from @BotFather in it."
        )

    work_dir = (os.getenv("WORK_DIR") or "/tmp/ytbot").strip()
    Path(work_dir).mkdir(parents=True, exist_ok=True)

    cookies = (os.getenv("COOKIES_FILE") or "").strip()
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
    )
