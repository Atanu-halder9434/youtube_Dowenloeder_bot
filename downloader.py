"""yt-dlp wrapper: probe a link, fetch its thumbnail, download video or audio.

All functions here are blocking (network + disk). The bot calls them through
``asyncio.to_thread`` so the Telegram event loop stays responsive.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse

import yt_dlp
from yt_dlp.utils import DownloadError

MEDIA_EXTS = {
    ".mp4", ".mkv", ".webm", ".mov", ".m4v",
    ".mp3", ".m4a", ".opus", ".ogg", ".flac", ".wav",
}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class DownloadCancelled(Exception):
    """Raised when the user presses the Cancel button mid-download."""


@dataclass
class MediaInfo:
    url: str
    video_id: str
    title: str
    uploader: str
    duration: int
    is_live: bool
    thumbnail: str | None
    site: str = ""            # "Youtube", "Instagram", "TikTok", ...
    domain: str = ""          # "instagram.com"
    is_playlist: bool = False
    entry_count: int = 0
    # height ("360".."2160", "best") -> estimated bytes of video + audio
    sizes: dict[str, int] = field(default_factory=dict)


@dataclass
class DownloadResult:
    path: str
    title: str
    uploader: str
    duration: int
    width: int | None
    height: int | None
    filesize: int
    thumbnail: str | None          # full resolution cover, jpg when possible
    small_thumbnail: str | None    # <= 320px jpg, safe to attach to Telegram


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def human_size(num: float | int | None) -> str:
    """1536 -> '1.5 KB'."""
    if not num:
        return "0 B"
    size = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TB"


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def video_format(quality: str) -> str:
    """Build a yt-dlp format string.

    The first choice prefers H.264 + AAC inside MP4, which every phone and
    Telegram client plays without re-encoding. Fallbacks pick any codec.
    """
    q = (quality or "best").strip().lower()
    if q in {"best", "max"}:
        return (
            "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/"
            "bv*+ba/"
            "b/bv*+b"
        )
    try:
        height = int(q)
    except ValueError:
        height = 1080
    height = max(144, min(height, 4320))
    # The tail (`b`, `bv*+b`) matters off YouTube: Twitter, Reddit, news sites
    # and direct .mp4 links often have a single muxed file and no audio-only one.
    return (
        f"bv*[height<={height}][vcodec^=avc1]+ba[acodec^=mp4a]/"
        f"bv*[height<={height}]+ba/"
        f"b[height<={height}]/"
        f"bv*+ba/b[height<={height}]/b/bv*+b"
    )


def _base_opts(settings: Any) -> dict:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "retries": 10,
        "fragment_retries": 10,
        "socket_timeout": 30,
        # Parallel fragments are the single biggest speed lever: YouTube serves
        # each fragment slowly on its own, but many at once saturate the line.
        "concurrent_fragment_downloads": getattr(settings, "fragments", 8),
        "http_chunk_size": 10 * 1024 * 1024,
        "buffersize": 1024 * 1024,
        "nopart": False,
        "trim_file_name": 120,
        "http_headers": {"User-Agent": USER_AGENT},
    }
    if getattr(settings, "cookies_file", None):
        opts["cookiefile"] = settings.cookies_file
    if getattr(settings, "proxy", None):
        opts["proxy"] = settings.proxy
    return opts


def _first_video(info: dict) -> dict:
    """A playlist link should still give us one item instead of 200."""
    if info.get("_type") in {"playlist", "multi_video"}:
        for entry in info.get("entries") or []:
            if entry:
                return entry
        raise DownloadError("This playlist has no downloadable video.")
    return info


def _run_ffmpeg(args: list[str], timeout: int = 3600) -> bool:
    """Run ffmpeg; True when it exited cleanly. No output-file assumption."""
    if not ffmpeg_available():
        return False
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def _ffmpeg(args: list[str]) -> bool:
    """Run ffmpeg that writes a single file, and check that file is not empty."""
    if not _run_ffmpeg(args):
        return False
    try:
        return os.path.getsize(args[-1]) > 0
    except OSError:
        return False


def _to_jpg(src: str, dst: str, max_width: int | None = None) -> str | None:
    """Convert any image to jpg, optionally downscaled to max_width."""
    args: list[str] = ["-i", src]
    if max_width:
        args += ["-vf", f"scale='min({max_width},iw)':-2"]
    args += ["-q:v", "4", dst]
    return dst if _ffmpeg(args) else None


def _image_files(out_dir: str) -> list[str]:
    found = [
        os.path.join(out_dir, name)
        for name in os.listdir(out_dir)
        if os.path.splitext(name)[1].lower() in IMAGE_EXTS
    ]
    return sorted(found, key=lambda p: os.path.getsize(p), reverse=True)


def _pick_media(out_dir: str) -> str:
    files = [
        os.path.join(out_dir, name)
        for name in os.listdir(out_dir)
        if os.path.splitext(name)[1].lower() in MEDIA_EXTS
    ]
    files = [f for f in files if os.path.getsize(f) > 0]
    if not files:
        raise DownloadError("yt-dlp finished but produced no media file.")
    return max(files, key=os.path.getsize)


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def _fmt_size(fmt: dict, duration: int) -> int | None:
    """Bytes for one format: exact size, approximate size, or bitrate x duration."""
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if size:
        return int(size)
    tbr = fmt.get("tbr")
    if tbr and duration:
        return int(float(tbr) * 1000 / 8 * duration)
    return None


def estimate_video_sizes(info: dict) -> dict[str, int]:
    """height -> estimated bytes of the best video at that height plus audio.

    YouTube and most sites serve video and audio separately, so the real file is
    video + best audio. Without this the 4K button looks like it fits and the
    user waits for a 600 MB download that Telegram then refuses.
    """
    formats = info.get("formats") or []
    duration = int(info.get("duration") or 0)

    best_audio = 0
    for f in formats:
        if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none"):
            best_audio = max(best_audio, _fmt_size(f, duration) or 0)

    sizes: dict[str, int] = {}
    for f in formats:
        height = f.get("height")
        if not height or f.get("vcodec") in (None, "none"):
            continue
        size = _fmt_size(f, duration)
        if not size:
            continue
        muxed = f.get("acodec") not in (None, "none")
        total = size if muxed else size + best_audio
        key = str(int(height))
        sizes[key] = max(sizes.get(key, 0), total)

    if sizes:
        sizes["best"] = max(sizes.values())
    return sizes


def fit_quality(
    sizes: dict[str, int], quality: str, limit_bytes: int
) -> tuple[str | None, int | None, int | None]:
    """Pick a quality that fits `limit_bytes`.

    Returns (quality_to_use, estimated_bytes, size_of_what_was_asked).
    quality_to_use is None when nothing fits at all.
    """
    if not sizes:
        return quality, None, None        # unknown sizes: try the request as-is

    wanted = "best" if str(quality).lower() in {"best", "max"} else str(quality)
    requested_size = sizes.get(wanted)

    heights = sorted(
        (int(k), v) for k, v in sizes.items() if k.isdigit()
    )

    if wanted == "best":
        if requested_size and requested_size <= limit_bytes:
            return "best", requested_size, requested_size
        fitting = [(h, size) for h, size in heights if size <= limit_bytes]
        if fitting:
            h, size = fitting[-1]           # biggest that fits
            return str(h), size, requested_size
        return None, None, requested_size

    try:
        height = int(wanted)
    except ValueError:
        return quality, requested_size, requested_size

    if requested_size is not None and requested_size <= limit_bytes:
        return wanted, requested_size, requested_size

    fitting = [(h, size) for h, size in heights if h <= height and size <= limit_bytes]
    if fitting:
        h, size = fitting[-1]
        return str(h), size, requested_size
    return None, None, requested_size


MIN_USABLE_VIDEO_BPS = 80_000      # below this the video is unwatchable


def target_video_bitrate(duration: int, limit_bytes: int) -> int:
    """Public alias used by the bot to sanity-check a request."""
    return _target_video_bitrate(duration, limit_bytes)


def _target_video_bitrate(duration: int, limit_bytes: int) -> int:
    """Video bitrate (bps) that keeps video+audio under the limit."""
    if duration <= 0:
        return 0
    total = int(limit_bytes * 8 / duration * 0.90)   # 10% headroom for the container
    return max(60_000, total - 64_000)               # minus the 64k audio track


def _scale_for_bitrate(video_bps: int, cap_height: int | None = None) -> int:
    if video_bps < 350_000:
        height = 360
    elif video_bps < 700_000:
        height = 480
    elif video_bps < 1_500_000:
        height = 720
    else:
        height = 1080
    return min(height, cap_height) if cap_height else height


def compress_to_fit(
    src: str,
    out_dir: str,
    duration: int,
    limit_bytes: int,
    height: int | None = None,
) -> str | None:
    """Re-encode a video so it fits `limit_bytes`. Returns the new path or None.

    Used when even the smallest quality is bigger than the Telegram limit: the
    user gets a smaller file instead of an error. Quality drops, which is the
    trade-off; a local Bot API server is the way to keep the original.
    """
    if not ffmpeg_available() or not duration or not os.path.exists(src):
        return None

    # Very long videos (podcasts, live archives) take hours to encode on a small
    # VPS; ultrafast cuts that roughly in half at the cost of a slightly bigger
    # file, which the bitrate budget already accounts for.
    preset = "ultrafast" if duration > 7200 else "veryfast"

    for attempt, factor in enumerate((1.0, 0.7)):
        video_bps = int(_target_video_bitrate(duration, limit_bytes) * factor)
        target_h = _scale_for_bitrate(video_bps, height)
        out = os.path.join(out_dir, f"compressed{'' if attempt == 0 else '_2'}.mp4")
        kbps = max(48, video_bps // 1000)
        args = [
            "-i", src,
            "-vf", f"scale=-2:'min({target_h},ih)'",
            "-c:v", "libx264", "-preset", preset,
            "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
            "-c:a", "aac", "-b:a", "64k", "-ac", "1",
            "-movflags", "+faststart",
            out,
        ]
        if _ffmpeg(args) and os.path.getsize(out) <= limit_bytes:
            return out
        if os.path.exists(out):
            os.remove(out)
    return None


def compress_audio_to_fit(
    src: str, out_dir: str, duration: int, limit_bytes: int
) -> str | None:
    """Re-encode audio to an MP3 bitrate that fits `limit_bytes`."""
    if not ffmpeg_available() or not duration or not os.path.exists(src):
        return None
    kbps = int(limit_bytes * 8 / duration / 1000 * 0.92)
    kbps = max(32, min(kbps, 320))
    out = os.path.join(out_dir, f"audio_{kbps}k.mp3")
    if _ffmpeg(["-i", src, "-vn", "-c:a", "libmp3lame", "-b:a", f"{kbps}k", "-ac", "1", out]):
        if os.path.getsize(out) <= limit_bytes:
            return out
        os.remove(out)
    return None


def split_video(
    src: str, out_dir: str, part_bytes: int, duration: int
) -> list[str]:
    """Cut a video into parts that each fit `part_bytes`, without re-encoding.

    Telegram refuses a single file over its limit, so a 3 GB 4K video is sent as
    two parts. `-c copy` means this is fast (seconds), not a re-encode.
    """
    if not ffmpeg_available() or not os.path.exists(src):
        return []
    total = os.path.getsize(src)
    if total <= part_bytes:
        return [src]

    parts = max(2, math.ceil(total / (part_bytes * 0.95)))
    base = int(duration / parts * 0.95) if duration and duration > 0 else 600
    base = max(20, base)
    ext = os.path.splitext(src)[1]
    pattern = os.path.join(out_dir, "part_%03d" + ext)

    # A cut can only happen on a keyframe, so a part often comes out a little
    # bigger than planned. Retry with a shorter segment instead of giving up.
    for factor in (1.0, 0.8, 0.6, 0.45):
        for name in os.listdir(out_dir):
            if name.startswith("part_"):
                os.remove(os.path.join(out_dir, name))
        ok = _run_ffmpeg([
            "-i", src,
            "-c", "copy",
            "-map", "0",
            "-f", "segment",
            "-segment_time", str(max(10, int(base * factor))),
            "-reset_timestamps", "1",
            pattern,
        ])
        if not ok:
            continue
        files = sorted(
            os.path.join(out_dir, name)
            for name in os.listdir(out_dir)
            if name.startswith("part_")
            and os.path.getsize(os.path.join(out_dir, name)) > 0
        )
        if files and all(os.path.getsize(f) <= part_bytes for f in files):
            return files
    return []


def probe(url: str, settings: Any) -> MediaInfo:
    """Read metadata for a link without downloading it."""
    opts = _base_opts(settings) | {"skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        raw = ydl.extract_info(url, download=False) or {}

    entries = [e for e in (raw.get("entries") or []) if e]
    is_playlist = raw.get("_type") in {"playlist", "multi_video"} or bool(entries)
    info = _first_video(raw)

    site = str(info.get("extractor_key") or info.get("extractor") or "").strip()
    domain = str(info.get("webpage_url_domain") or "").strip()
    if not domain and info.get("webpage_url"):
        domain = urlparse(str(info["webpage_url"])).netloc
    if not site:
        site = domain or "Unknown site"

    return MediaInfo(
        url=url,
        video_id=str(info.get("id") or ""),
        title=(info.get("title") or "Untitled").strip(),
        uploader=(info.get("uploader") or info.get("channel") or info.get("uploader_id") or "").strip(),
        duration=int(info.get("duration") or 0),
        is_live=bool(info.get("is_live")),
        thumbnail=info.get("thumbnail"),
        site=site,
        domain=domain,
        is_playlist=is_playlist,
        entry_count=len(entries),
        sizes=estimate_video_sizes(info),
    )


def fetch_thumbnail(
    thumb_url: str | None,
    out_dir: str,
    name: str = "cover",
) -> str | None:
    """Download a thumbnail URL and return a local jpg (or the raw file)."""
    if not thumb_url:
        return None
    os.makedirs(out_dir, exist_ok=True)
    try:
        request = urllib.request.Request(thumb_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
    except Exception:  # network hiccup: a preview image is not worth failing over
        return None
    if not data:
        return None

    ext = os.path.splitext(urlparse(thumb_url).path)[1].lower() or ".jpg"
    raw = os.path.join(out_dir, f"{name}{ext}")
    with open(raw, "wb") as handle:
        handle.write(data)

    if ext in {".jpg", ".jpeg"}:
        return raw
    jpg = os.path.join(out_dir, f"{name}.jpg")
    return _to_jpg(raw, jpg) or raw


def download_media(
    url: str,
    mode: str,
    quality: str,
    out_dir: str,
    settings: Any,
    progress: Callable[[dict], None] | None = None,
    cancel_event: Any | None = None,
) -> DownloadResult:
    """Download `url` as video or mp3 into `out_dir`.

    mode: "video" | "audio"
    quality: video height ("1080", "720", ... , "best") or mp3 bitrate ("320")
    """
    os.makedirs(out_dir, exist_ok=True)

    def hook(status: dict) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled()
        if progress is not None:
            progress(status)

    opts = _base_opts(settings)
    opts.update(
        {
            "outtmpl": os.path.join(out_dir, "%(title).110B [%(id)s].%(ext)s"),
            "writethumbnail": True,
            "progress_hooks": [hook],
            "overwrites": True,
            "continuedl": True,
        }
    )

    if mode == "audio":
        # `b` at the end covers sites that only expose a muxed file; ffmpeg
        # extracts the audio from it anyway.
        opts["format"] = "bestaudio/best/b"
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": str(quality if quality.isdigit() else "192"),
            }
        ]
    else:
        opts["format"] = video_format(quality)
        opts["merge_output_format"] = "mp4"

    with yt_dlp.YoutubeDL(opts) as ydl:
        raw_info = ydl.extract_info(url, download=True)
    info = _first_video(raw_info or {})

    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled()

    path = _pick_media(out_dir)
    requested = (info.get("requested_downloads") or [{}])[0]

    # Cover art: the largest image yt-dlp wrote next to the media file.
    thumbnail = None
    small_thumbnail = None
    images = _image_files(out_dir)
    if images:
        src = images[0]
        if os.path.splitext(src)[1].lower() in {".jpg", ".jpeg"}:
            thumbnail = src
        else:
            thumbnail = _to_jpg(src, os.path.join(out_dir, "cover.jpg")) or src
        small_thumbnail = _to_jpg(
            thumbnail, os.path.join(out_dir, "cover_small.jpg"), max_width=320
        )

    return DownloadResult(
        path=path,
        title=(info.get("title") or "Untitled").strip(),
        uploader=(info.get("uploader") or info.get("channel") or "").strip(),
        duration=int(info.get("duration") or 0),
        width=info.get("width") or requested.get("width"),
        height=info.get("height") or requested.get("height"),
        filesize=os.path.getsize(path),
        thumbnail=thumbnail,
        small_thumbnail=small_thumbnail,
    )


def download_thumbnail_file(url: str, out_dir: str, settings: Any) -> tuple[str, str]:
    """Return (local_path, title) for the best thumbnail of a link."""
    info = probe(url, settings)
    os.makedirs(out_dir, exist_ok=True)
    path = fetch_thumbnail(info.thumbnail, out_dir, name="thumbnail")
    if not path:
        raise DownloadError("This video has no downloadable thumbnail.")
    return path, info.title
