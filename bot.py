#!/usr/bin/env python3
"""Telegram bot: send a link, get video (up to 4K), MP3 audio or the thumbnail.

Run:  python bot.py
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import InvalidToken, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import downloader
from config import Settings, load_settings

__version__ = "1.4.3"

log = logging.getLogger("ytbot")
URL_RE = re.compile(r"https?://[^\s<>\"']+")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


# --------------------------------------------------------------------------- #
# small in-memory helpers
# --------------------------------------------------------------------------- #
class LinkStore:
    """Short token -> (URL, probed info), so callback data stays under 64 bytes.

    The probed info travels with the token so the job knows the estimated size
    of every quality before it starts downloading anything.
    """

    def __init__(self, ttl: int = 3600) -> None:
        self._ttl = ttl
        self._data: dict[str, tuple[str, Any, float]] = {}

    def put(self, url: str, info: Any = None) -> str:
        self._purge()
        token = secrets.token_urlsafe(6)
        self._data[token] = (url, info, time.monotonic() + self._ttl)
        return token

    def get(self, token: str) -> Optional[tuple[str, Any]]:
        item = self._data.get(token)
        if not item:
            return None
        url, info, expires = item
        if time.monotonic() > expires:
            self._data.pop(token, None)
            return None
        return url, info

    def _purge(self) -> None:
        now = time.monotonic()
        for token in [k for k, (_, _, exp) in self._data.items() if exp < now]:
            self._data.pop(token, None)


@dataclass
class Job:
    chat_id: int
    message_id: int
    cancel: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.monotonic)


class ProgressReporter:
    """yt-dlp progress hook -> edited Telegram status message.

    yt-dlp calls this from a worker thread, so every UI update is handed back
    to the bot's event loop with ``run_coroutine_threadsafe``.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, job: Job, message: Any, mode: str):
        self.loop = loop
        self.job = job
        self.message = message
        self.mode = mode
        self._last_push = 0.0
        self._last_pct = -1

    # called inside the worker thread
    def __call__(self, status: dict) -> None:
        if self.job.cancel.is_set():
            raise downloader.DownloadCancelled()

        state = status.get("status")
        if state == "downloading":
            total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            done = status.get("downloaded_bytes") or 0
            pct = int(done * 100 / total) if total else 0
            if pct == self._last_pct and time.monotonic() - self._last_push < 5:
                return
            self._last_pct = pct
            speed = status.get("speed")
            eta = status.get("eta")
            line = f"⬇️ Downloading… {pct}%\n{_bar(pct)}\n"
            line += f"{downloader.human_size(done)} / {downloader.human_size(total)}"
            if speed:
                line += f"  ·  {downloader.human_size(speed)}/s"
            if eta:
                line += f"  ·  ETA {_clock(eta)}"
            self._push(line)
        elif state == "finished":
            self._push("🧩 Processing (merging audio + video)…")

    def _push(self, text: str) -> None:
        now = time.monotonic()
        if now - self._last_push < 2.0:
            return
        self._last_push = now
        asyncio.run_coroutine_threadsafe(self._edit(text), self.loop)

    async def _edit(self, text: str) -> None:
        try:
            await self.message.edit_text(text)
        except TelegramError:
            pass


def _bar(pct: int, width: int = 12) -> str:
    filled = max(0, min(width, int(width * pct / 100)))
    return "█" * filled + "░" * (width - filled)


def _clock(seconds: Any) -> str:
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return "?"
    return f"{seconds // 60}:{seconds % 60:02d}"


def _short_error(exc: Exception) -> str:
    text = ANSI_RE.sub("", str(exc) or exc.__class__.__name__)
    text = text.replace("ERROR: ", "").strip().splitlines()[0]
    return html.escape(text[:300])


def _caption(info: downloader.MediaInfo, settings: Settings) -> str:
    parts = [f"<b>{html.escape(info.title)}</b>"]
    meta = []
    if info.uploader:
        meta.append(f"👤 {html.escape(info.uploader)}")
    if info.duration:
        meta.append(f"⏱ {_clock(info.duration)}")
    if meta:
        parts.append("  ·  ".join(meta))
    if info.site:
        parts.append(f"🌐 {html.escape(info.site)}")
    if info.is_playlist:
        count = f"{info.entry_count} items" if info.entry_count else "a playlist"
        parts.append(f"📃 This link is {count} — I download the first item only.")
    if info.is_live:
        parts.append("🔴 This is a live stream — results may be incomplete.")
    parts.append("Choose a format:")
    parts.append(f"<i>Telegram upload limit here: {settings.max_file_mb} MB</i>")
    return "\n".join(parts)


def _menu(token: str, info: Any = None, settings: Any = None) -> InlineKeyboardMarkup:
    """Format keyboard, with the estimated size on every button when known."""

    def btn(label: str, data: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(label, callback_data=data)

    sizes = getattr(info, "sizes", None) or {}
    limit = settings.max_file_mb * 1024 * 1024 if settings else 0

    def label(text: str, height: str) -> str:
        est = sizes.get(height)
        if not est:
            return text
        shown = downloader.human_size(est).replace(" ", "")
        return f"{text} · {shown}" + (" ⚠️" if limit and est > limit else "")

    rows = [
        [
            btn(label("🎬 1080p", "1080"), f"v:1080:{token}"),
            btn(label("🎬 720p", "720"), f"v:720:{token}"),
            btn(label("🎬 480p", "480"), f"v:480:{token}"),
        ],
        [
            btn(label("🎬 360p", "360"), f"v:360:{token}"),
            btn(label("🎬 4K", "best"), f"v:best:{token}"),
            btn("🖼 Thumbnail", f"t:0:{token}"),
        ],
        [
            btn("🎵 MP3 320k", f"a:320:{token}"),
            btn("🎵 MP3 192k", f"a:192:{token}"),
        ],
        [btn("✖️ Close", f"x:0:{token}")],
    ]
    return InlineKeyboardMarkup(rows)


def _quality_name(quality: str) -> str:
    return "4K / best" if str(quality).lower() in {"best", "max"} else f"{quality}p"


def _audio_estimate(duration: int, kbps: str) -> int | None:
    """MP3 size = bitrate x duration."""
    if not duration or not str(kbps).isdigit():
        return None
    return int(int(kbps) * 1000 / 8 * duration)


def _cancel_kb(job_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("⛔ Cancel", callback_data=f"c:0:{job_id}")]]
    )


# --------------------------------------------------------------------------- #
# command handlers
# --------------------------------------------------------------------------- #
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    text = (
        "👋 <b>Media Downloader</b>\n\n"
        "Send me a link from <b>any site</b> — YouTube, Instagram, TikTok, "
        "Facebook, X, Reddit, Vimeo, SoundCloud, Dailymotion, Twitch and about "
        "1,800 more — and I will offer:\n\n"
        "🎬 <b>Video</b> up to 4K (MP4, audio merged in)\n"
        "🎵 <b>Audio</b> as MP3 (320 or 192 kbps)\n"
        "🖼 <b>Thumbnail</b> in the highest resolution available\n\n"
        f"Upload limit: <b>{settings.max_file_mb} MB</b> per file.\n"
        "Send /help for tips."
    )
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, link_preview_options=LinkPreviewOptions(is_disabled=True)
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "<b>How to use</b>\n\n"
        "1. Paste a link and send it.\n"
        "2. Tap the format you want.\n"
        "3. Wait — the file arrives in this chat.\n\n"
        "<b>Which sites work</b>\n"
        "YouTube, Shorts, Instagram (post, reel, IGTV), TikTok, Facebook, X/Twitter, "
        "Reddit, Vimeo, SoundCloud, Dailymotion, Twitch clips, Bilibili, "
        "Odysee, news sites and direct .mp4 links. Anything yt-dlp supports "
        "works — send /sites for the count.\n\n"
        "<b>Notes</b>\n"
        "• Instagram, Facebook, TikTok and X usually need a cookies.txt — "
        "they block anonymous access (set COOKIES_FILE).\n"
        "• Private or age-restricted videos always need cookies.\n"
        "• A playlist or gallery link downloads only its first item.\n"
        "• If a site has no thumbnail, the preview is text only.\n"
        "• Big files: raise MAX_FILE_MB only if you run a local Bot API server.\n\n"
        f"<i>Version {__version__}</i>"
    )
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, link_preview_options=LinkPreviewOptions(is_disabled=True)
    )


async def cmd_sites(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """How many sites the underlying yt-dlp build can handle."""
    try:
        from yt_dlp.extractor import gen_extractors

        total = len(gen_extractors())
    except Exception:  # never fail a command over a count
        total = 0
    sample = (
        "YouTube · Instagram · TikTok · Facebook · X · Reddit · Vimeo · "
        "SoundCloud · Dailymotion · Twitch · Bilibili · Odysee · news sites · "
        "direct links"
    )
    text = (
        "<b>Supported sites</b>\n\n"
        f"yt-dlp in this build knows <b>{total or '1,800+'}</b> extractors.\n\n"
        f"<i>{sample}</i>\n\n"
        "Send any link from those sites and pick a format. If a site needs a "
        "login, add a cookies.txt and set COOKIES_FILE."
    )
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, link_preview_options=LinkPreviewOptions(is_disabled=True)
    )


async def cmd_version(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(f"YouTube Downloader Bot v{__version__}")


# --------------------------------------------------------------------------- #
# link handler
# --------------------------------------------------------------------------- #
async def on_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    message = update.effective_message
    user = update.effective_user
    if message is None or not message.text:
        return

    if settings.allowed_users and (user is None or user.id not in settings.allowed_users):
        await message.reply_text("⛔ You are not allowed to use this bot.")
        return

    match = URL_RE.search(message.text)
    if not match:
        await message.reply_text("🔗 Send me a link — YouTube, Instagram, TikTok, X, Reddit, or any site yt-dlp supports.")
        return
    url = match.group(0)

    note = await message.reply_text("🔍 Reading the link…")
    try:
        info = await asyncio.to_thread(downloader.probe, url, settings)
    except Exception as exc:  # network, private video, unsupported site…
        log.warning("probe failed for %s: %s", url, exc)
        await _safe_edit(note, f"❌ {_short_error(exc)}")
        return

    token = context.bot_data["links"].put(url, info)
    caption = _caption(info, settings)
    keyboard = _menu(token, info, settings)

    tmp_dir = tempfile.mkdtemp(dir=settings.work_dir, prefix="preview-")
    try:
        thumb = await asyncio.to_thread(downloader.fetch_thumbnail, info.thumbnail, tmp_dir, "preview")
        if thumb:
            with open(thumb, "rb") as handle:
                await message.reply_photo(
                    photo=handle,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=keyboard,
                )
            await _safe_delete(note)
            return
    except TelegramError as exc:
        log.info("preview photo failed (%s), falling back to text", exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    await _safe_edit(
        note,
        caption,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


# --------------------------------------------------------------------------- #
# button handler
# --------------------------------------------------------------------------- #
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or not query.data:
        return

    parts = query.data.split(":")
    if len(parts) != 3:
        await query.answer()
        return
    action, quality, token = parts

    if action == "x":
        await query.answer()
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except TelegramError:
            pass
        return

    if action == "c":
        job = context.bot_data["jobs"].get(token)
        if job:
            job.cancel.set()
            await query.answer("Cancelling…")
        else:
            await query.answer("Nothing to cancel.")
        return

    entry = context.bot_data["links"].get(token)
    if not entry:
        await query.answer("This menu expired — send the link again.", show_alert=True)
        return
    url, info = entry

    await query.answer()
    chat_id = query.message.chat_id
    await start_job(context, chat_id, url, info, action, quality)


async def start_job(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    url: str,
    info: Any,
    action: str,
    quality: str,
) -> None:
    settings: Settings = context.bot_data["settings"]
    semaphore: asyncio.Semaphore = context.bot_data["semaphore"]

    job_id = secrets.token_urlsafe(4)
    job = Job(chat_id=chat_id, message_id=0)
    context.bot_data["jobs"][job_id] = job

    if semaphore.locked():
        await context.bot.send_message(chat_id, "⏳ Queue is busy — your download starts in a moment.")

    status = await context.bot.send_message(
        chat_id, "⏳ Starting…", reply_markup=_cancel_kb(job_id)
    )
    job.message_id = status.message_id

    context.application.create_task(
        _run_job(context, job_id, job, status, url, info, action, quality)
    )


async def _run_job(
    context: ContextTypes.DEFAULT_TYPE,
    job_id: str,
    job: Job,
    status: Any,
    url: str,
    info: Any,
    action: str,
    quality: str,
) -> None:
    settings: Settings = context.bot_data["settings"]
    semaphore: asyncio.Semaphore = context.bot_data["semaphore"]
    loop = asyncio.get_running_loop()
    out_dir = tempfile.mkdtemp(dir=settings.work_dir, prefix="job-")

    try:
        if action == "t":
            await _safe_edit(status, "🖼 Fetching the thumbnail…")
            async with semaphore:
                path, title = await asyncio.to_thread(
                    downloader.download_thumbnail_file, url, out_dir, settings
                )
            await context.bot.send_chat_action(job.chat_id, ChatAction.UPLOAD_DOCUMENT)
            safe_title = re.sub(r"[^\w\-. ]+", "_", title)[:60] or "thumbnail"
            with open(path, "rb") as handle:
                await context.bot.send_document(
                    job.chat_id,
                    document=handle,
                    filename=f"{safe_title}.jpg",
                    caption=f"🖼 <b>{html.escape(title)}</b>\nFull resolution thumbnail.",
                    parse_mode=ParseMode.HTML,
                )
            await _safe_delete(status)
            return

        # ---- size check BEFORE downloading anything ----
        limit = settings.max_file_mb * 1024 * 1024
        chosen = quality
        note = ""

        needs_fit = False
        if action == "v":
            sizes = getattr(info, "sizes", None) or {}
            chosen, est, wanted = downloader.fit_quality(sizes, quality, limit)
            if chosen is None:
                # Nothing fits: fetch the smallest video and re-encode it to fit.
                heights = sorted(int(k) for k in sizes if k.isdigit())
                chosen = str(heights[0]) if heights else quality
                smallest = sizes.get(chosen)
                duration = int(getattr(info, "duration", 0) or 0)
                budget = downloader.target_video_bitrate(duration, limit)
                if budget and budget < downloader.MIN_USABLE_VIDEO_BPS:
                    await _safe_edit(
                        status,
                        f"❌ This video is {duration // 60} minutes long. In "
                        f"{settings.max_file_mb} MB it would have to run at "
                        f"{budget // 1000} kbps — too low to watch.\n\n"
                        "What actually works:\n"
                        "• 🎵 MP3 — audio fits fine at this length\n"
                        "• run a local Bot API server (2000 MB) — "
                        "`sudo bash deploy/local-api.sh`\n"
                        "• `SPLIT_LARGE_FILES=1` in .env — sends it in parts",
                        reply_markup=None,
                    )
                    return
                needs_fit = True
                size_text = (
                    downloader.human_size(smallest) if smallest
                    else "unknown size"
                )
                note = (
                    f"⚠️ This video is too big for the "
                    f"{settings.max_file_mb} MB Telegram limit — even "
                    f"{chosen}p is about {size_text}.\n"
                    "Downloading the smallest version and compressing it to fit. "
                    "Quality will drop.\n"
                    "For full quality run a local Bot API server "
                    "(BOT_API_BASE_URL) — see DEPLOY_FREE.md."
                )
            elif chosen != quality:
                note = (
                    f"ℹ️ {_quality_name(quality)} would be about "
                    f"{downloader.human_size(wanted or 0)} — over the "
                    f"{settings.max_file_mb} MB limit.\n"
                    f"Downloading {_quality_name(chosen)} "
                    f"(~{downloader.human_size(est or 0)}) instead."
                )
        elif action == "a":
            duration = int(getattr(info, "duration", 0) or 0)
            est = _audio_estimate(duration, quality)
            if est and est > limit:
                alt = _audio_estimate(duration, "192")
                if alt and alt <= limit:
                    chosen = "192"
                    note = (
                        f"ℹ️ MP3 {quality}k would be about {downloader.human_size(est)} — "
                        f"over the {settings.max_file_mb} MB limit.\n"
                        f"Downloading MP3 192k (~{downloader.human_size(alt)}) instead."
                    )
                else:
                    # Even 192k is too big: download it and re-encode lower.
                    chosen = "192"
                    needs_fit = True
                    note = (
                        f"⚠️ This is a long video — MP3 {quality}k would be about "
                        f"{downloader.human_size(est)}.\n"
                        "Compressing the audio to fit the limit instead."
                    )

        if note:
            await context.bot.send_message(job.chat_id, note)

        reporter = ProgressReporter(loop, job, status, action)
        async with semaphore:
            result = await asyncio.to_thread(
                downloader.download_media,
                url,
                "audio" if action == "a" else "video",
                chosen,
                out_dir,
                settings,
                reporter,
                job.cancel,
            )

        # A single file above the limit: with a local Bot API server the limit is
        # 2000 MB, so send a 3 GB video as two parts instead of shrinking it.
        if (
            settings.split_large_files
            and action == "v"
            and result.filesize > limit
            and settings.max_file_mb >= 500
        ):
            await _safe_edit(status, "✂️ Splitting into parts…", reply_markup=None)
            duration = result.duration or int(getattr(info, "duration", 0) or 0)
            parts = await asyncio.to_thread(
                downloader.split_video, result.path, out_dir, limit, duration
            )
            if parts and len(parts) > 1:
                await _deliver_parts(context, job.chat_id, parts, result)
                await _safe_delete(status)
                return

        if result.filesize > limit:
            minutes = int((result.duration or 0) / 60)
            if minutes >= 30:
                hours = minutes / 60
                # very rough: roughly half of realtime on 2 CPU cores, ultrafast
                est = hours * 0.6
                span = f"{est:.1f}".rstrip("0").rstrip(".")
                eta = (
                    f"\nThis is a {minutes} minute video — the encode takes about "
                    f"{span} hour{'s' if est >= 1.5 else ''} on 2 CPU cores, "
                    "less on more."
                )
            else:
                eta = ""
            await _safe_edit(
                status,
                f"🗜 Compressing the whole video to fit {settings.max_file_mb} MB{eta}…",
                reply_markup=None,
            )
            duration = result.duration or int(getattr(info, "duration", 0) or 0)
            if action == "a":
                fitted = await asyncio.to_thread(
                    downloader.compress_audio_to_fit, result.path, out_dir, duration, limit
                )
            else:
                fitted = await asyncio.to_thread(
                    downloader.compress_to_fit, result.path, out_dir, duration, limit,
                    result.height,
                )
            if fitted:
                result.path = fitted
                result.filesize = os.path.getsize(fitted)
            else:
                await _safe_edit(
                    status,
                    "❌ Could not compress this file under the "
                    f"{settings.max_file_mb} MB limit.\n"
                    "Try a shorter clip, or run a local Bot API server to raise the limit.",
                    reply_markup=None,
                )
                return

        if result.filesize > limit:
            await _safe_edit(
                status,
                f"❌ That file is {downloader.human_size(result.filesize)}, "
                f"over the {settings.max_file_mb} MB limit.\n"
                "Try a lower quality (720p / 480p / MP3 192k).",
            )
            return

        await _safe_edit(
            status,
            f"📤 Uploading {downloader.human_size(result.filesize)}…",
            reply_markup=None,
        )
        await context.bot.send_chat_action(
            job.chat_id,
            ChatAction.UPLOAD_VIDEO if action == "v" else ChatAction.UPLOAD_VOICE,
        )
        await _deliver(context, job.chat_id, result, action)
        await _safe_delete(status)

    except downloader.DownloadCancelled:
        await _safe_edit(status, "⛔ Cancelled.", reply_markup=None)
    except Exception as exc:
        log.exception("job failed for %s", url)
        await _safe_edit(status, f"❌ {_short_error(exc)}", reply_markup=None)
    finally:
        context.bot_data["jobs"].pop(job_id, None)
        shutil.rmtree(out_dir, ignore_errors=True)


async def _deliver_parts(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    parts: list[str],
    result: downloader.DownloadResult,
) -> None:
    """Upload a split video part by part, numbered."""
    total = len(parts)
    for index, path in enumerate(parts, start=1):
        thumb_handle = None
        if result.small_thumbnail and os.path.exists(result.small_thumbnail):
            thumb_handle = open(result.small_thumbnail, "rb")
        try:
            await context.bot.send_chat_action(chat_id, ChatAction.UPLOAD_VIDEO)
            with open(path, "rb") as media:
                await context.bot.send_video(
                    chat_id,
                    video=media,
                    filename=os.path.basename(path),
                    caption=(
                        f"<b>{html.escape(result.title)}</b>\n"
                        f"Part {index}/{total}"
                    ),
                    parse_mode=ParseMode.HTML,
                    duration=result.duration or 0,
                    width=result.width or 0,
                    height=result.height or 0,
                    supports_streaming=True,
                    thumbnail=thumb_handle,
                    read_timeout=120,
                    write_timeout=1200,
                )
        finally:
            if thumb_handle:
                thumb_handle.close()


async def _deliver(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    result: downloader.DownloadResult,
    action: str,
) -> None:
    caption = f"<b>{html.escape(result.title)}</b>"
    if result.uploader:
        caption += f"\n👤 {html.escape(result.uploader)}"
    filename = os.path.basename(result.path)
    thumb_handle = None
    try:
        if result.small_thumbnail and os.path.exists(result.small_thumbnail):
            thumb_handle = open(result.small_thumbnail, "rb")

        with open(result.path, "rb") as media:
            if action == "a":
                await context.bot.send_audio(
                    chat_id,
                    audio=media,
                    filename=filename,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    title=result.title,
                    performer=result.uploader or "Unknown",
                    duration=result.duration or 0,
                    thumbnail=thumb_handle,
                    read_timeout=120,
                    write_timeout=1200,
                )
            else:
                await context.bot.send_video(
                    chat_id,
                    video=media,
                    filename=filename,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    duration=result.duration or 0,
                    width=result.width or 0,
                    height=result.height or 0,
                    supports_streaming=True,
                    thumbnail=thumb_handle,
                    read_timeout=120,
                    write_timeout=1200,
                )
    finally:
        if thumb_handle:
            thumb_handle.close()


# --------------------------------------------------------------------------- #
# telegram helpers
# --------------------------------------------------------------------------- #
async def _safe_edit(message: Any, text: str, **kwargs: Any) -> None:
    try:
        await message.edit_text(text, **kwargs)
    except TelegramError as exc:
        # "message is not modified" and friends are harmless
        log.debug("edit failed: %s", exc)


async def _safe_delete(message: Any) -> None:
    try:
        await message.delete()
    except TelegramError:
        pass


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("unhandled error", exc_info=context.error)


def _start_health_server() -> None:
    """Bind $PORT with a tiny HTTP server.

    Free PaaS platforms (Render, Koyeb) only accept a *web service*, so the bot
    must answer HTTP on the port they give us. The bot itself still uses long
    polling — this endpoint exists so the platform sees a healthy service and
    so an uptime pinger can keep the instance awake.
    """
    port = (os.getenv("PORT") or "").strip()
    if not port:
        return
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = f"ok v{__version__}".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_HEAD(self) -> None:  # noqa: N802
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: Any) -> None:  # silence request logs
            return

    try:
        server = ThreadingHTTPServer(("0.0.0.0", int(port)), Handler)
    except OSError as exc:
        log.error("Could not bind port %s: %s", port, exc)
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Health server listening on 0.0.0.0:%s", port)


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = load_settings()
    log.info("YouTube Downloader Bot v%s starting", __version__)
    if not downloader.ffmpeg_available():
        log.warning(
            "ffmpeg not found! High-resolution video (separate audio+video streams) "
            "and MP3 conversion will fail. Install ffmpeg first."
        )

    builder = (
        ApplicationBuilder()
        .token(settings.bot_token)
        .concurrent_updates(True)
        .read_timeout(60)
        .write_timeout(1200)
        .media_write_timeout(1200)
    )
    if settings.api_base_url:
        # Local Bot API server: allows uploads up to 2 GB.
        builder = builder.base_url(settings.api_base_url).local_mode(True)
        log.info("Using local Bot API server: %s", settings.api_base_url)
    app: Application = builder.build()

    app.bot_data["settings"] = settings
    app.bot_data["links"] = LinkStore()
    app.bot_data["jobs"] = {}
    app.bot_data["semaphore"] = asyncio.Semaphore(settings.max_concurrent)

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("sites", cmd_sites))
    app.add_handler(CommandHandler("version", cmd_version))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_link))
    app.add_error_handler(on_error)

    _start_health_server()

    log.info("Polling for updates…")
    try:
        app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    except InvalidToken:
        log.error(
            "Telegram rejected the token. Open @BotFather -> /mybots -> your bot -> "
            "API Token and paste it into .env (one colon, no spaces). If the token "
            "was shared anywhere, use /revoke first."
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
