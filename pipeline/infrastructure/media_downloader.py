"""Small yt-dlp wrapper used by the web upload wizard.

The API creates a normal pipeline job from either an uploaded file or a public
video URL. URL jobs download into the job folder first, then the rest of the
pipeline reads the downloaded file exactly like an uploaded input.

YouTube thinh thoang chan request an danh voi loi "Sign in to confirm you're
not a bot" (yeu cau cookie tu 1 phien dang nhap that). Neu bien moi truong
`YTDLP_COOKIES_FILE` tro toi 1 file cookies.txt ton tai (sinh boi
`pipeline/infrastructure/cookie_refresh.py`, xem nut "Lam moi
cookie" trong trang Admin), file do duoc truyen vao yt-dlp qua `cookiefile`
cho CA `analyze_video()` lan `download_video()`.
"""

from __future__ import annotations

import os
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

# Uu tien H.264 (avc1) + AAC (mp4a) toi da Full HD 1080p cho CA video ngang
# (1920x1080) LAN video doc YouTube Shorts/TikTok (1080x1920) bang rang buoc
# doi xung [width<=1920][height<=1920] (tranh ha nham Shorts ve 480x854 va van
# chan 2K/4K AV1 nang).
QUALITY_FORMATS = {
    "best": (
        "bestvideo[width<=1920][height<=1920][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        "bestvideo[width<=1920][height<=1920][ext=mp4]+bestaudio[ext=m4a]/"
        "bestvideo[width<=1920][height<=1920]+bestaudio/"
        "best[width<=1920][height<=1920]/best"
    ),
    "1080p": (
        "bestvideo[width<=1920][height<=1920][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        "bestvideo[width<=1920][height<=1920]+bestaudio/"
        "best[width<=1920][height<=1920]"
    ),
    "720p": (
        "bestvideo[width<=1280][height<=1280][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        "bestvideo[width<=1280][height<=1280]+bestaudio/"
        "best[width<=1280][height<=1280]"
    ),
    "480p": (
        "bestvideo[width<=854][height<=854][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        "bestvideo[width<=854][height<=854]+bestaudio/"
        "best[width<=854][height<=854]"
    ),
}

QUALITY_FALLBACKS = {
    "best": [
        (
            "bestvideo[width<=1920][height<=1920][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[width<=1920][height<=1920][ext=mp4]+bestaudio[ext=m4a]"
        ),
        "bestvideo[width<=1920][height<=1920]+bestaudio/best[width<=1920][height<=1920]",
        "best[ext=mp4]/best",
        "bestvideo[width<=1280][height<=1280]+bestaudio/best[width<=1280][height<=1280]",
        "best[width<=1280][height<=1280]/best",
    ],
    "1080p": [
        (
            "bestvideo[width<=1920][height<=1920][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[width<=1920][height<=1920][ext=mp4]+bestaudio[ext=m4a]"
        ),
        "bestvideo[width<=1920][height<=1920]+bestaudio/best[width<=1920][height<=1920]",
        "best[width<=1920][height<=1920]/best",
        "bestvideo[width<=1280][height<=1280]+bestaudio/best[width<=1280][height<=1280]",
        "best[width<=1280][height<=1280]/best",
    ],
    "720p": [
        (
            "bestvideo[width<=1280][height<=1280][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[width<=1280][height<=1280][ext=mp4]+bestaudio[ext=m4a]"
        ),
        "bestvideo[width<=1280][height<=1280]+bestaudio/best[width<=1280][height<=1280]",
        "best[width<=1280][height<=1280]/best",
        "bestvideo[width<=854][height<=854]+bestaudio/best[width<=854][height<=854]",
        "best[width<=854][height<=854]/best",
    ],
    "480p": [
        (
            "bestvideo[width<=854][height<=854][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[width<=854][height<=854][ext=mp4]+bestaudio[ext=m4a]"
        ),
        "bestvideo[width<=854][height<=854]+bestaudio/best[width<=854][height<=854]",
        "best[width<=854][height<=854]/best",
        "worst[ext=mp4]/worst",
    ],
}

QUALITY_LABELS = {
    "best": "Tốt nhất",
    "1080p": "1080p",
    "720p": "720p",
    "480p": "480p",
}


@dataclass(frozen=True)
class QualityOption:
    id: str
    label: str
    format: str


@dataclass(frozen=True)
class VideoMetadata:
    url: str
    title: str
    thumbnail: str | None
    duration: int | None
    uploader: str | None
    source: str | None
    qualities: list[QualityOption]


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:150] or "downloaded-video"


def normalize_video_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if "youtube.com" not in host:
        return url.strip()

    query = parse_qs(parsed.query)
    video_id = query.get("v", [None])[0]
    if not video_id:
        return url.strip()

    clean_query = urlencode({"v": video_id})
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", clean_query, ""))


def check_ffmpeg() -> str | None:
    missing = [name for name in ("ffmpeg", "ffprobe") if not shutil.which(name)]
    if missing:
        return "Thiếu FFmpeg/FFprobe nên không thể ghép các luồng video đã tải."
    return None


def _cookie_options() -> dict[str, Any]:
    """Doc `YTDLP_COOKIES_FILE` tu env - tra ve `{"cookiefile": ...}` neu file
    ton tai, nguoc lai `{}` (yt-dlp se chay an danh, co the bi YouTube chan).
    """
    cookies_file = os.environ.get("YTDLP_COOKIES_FILE", "").strip()
    if cookies_file and Path(cookies_file).exists():
        return {"cookiefile": cookies_file}
    return {}


def _youtube_js_options() -> dict[str, Any]:
    """Cho phep yt-dlp tu giai ma JS challenge (EJS + Deno) de tai Full HD 1080p khong bi 403."""
    return {"remote_components": ["ejs:github"]}


def _is_youtube_cookie_error(message: str) -> bool:
    lower = message.lower()
    return (
        "sign in to confirm" in lower
        or "not a bot" in lower
        or "fresh cookies" in lower
        or "cookies are needed" in lower
    )


def _configured_cookies_path() -> Path:
    from pipeline.infrastructure.browser_cookie_manager import DEFAULT_COOKIES_PATH

    return Path(os.environ.get("YTDLP_COOKIES_FILE", str(DEFAULT_COOKIES_PATH)))


def _try_refresh_cookies() -> bool:
    """Refresh cookies from the saved Playwright profile.

    Returns False when setup was never done or refresh failed. Callers still
    surface a friendly error; this helper keeps normal users away from Admin for
    the common case where only cookies expired.
    """
    try:
        from pipeline.infrastructure.browser_cookie_manager import refresh_cookies

        refresh_cookies(_configured_cookies_path())
        return True
    except Exception:
        return False


def friendly_yt_dlp_error(message: str) -> str:
    lower = message.lower()
    if _is_youtube_cookie_error(message):
        return (
            "Nền tảng (YouTube/TikTok/Bilibili) yêu cầu xác thực bot nên chưa đọc được video "
            "(thường do đang bật VPN/Cloudflare WARP hoặc thiếu cookie). Hãy tắt VPN/WARP nếu "
            'đang bật, hoặc mở mục Cài đặt chọn "Làm mới cookie" / đặt tệp cookies.txt vào '
            "thư mục storage/ rồi thử lại."
        )
    if "tiktok" in lower and ("login" in lower or "verify" in lower or "captcha" in lower):
        return "TikTok yêu cầu đăng nhập/xác minh captcha. Hãy cập nhật cookie trong trang Admin."
    if "bilibili" in lower and ("risk control" in lower or "login" in lower):
        return (
            "Bilibili yêu cầu xác thực tài khoản. Hãy cập nhật cookie Bilibili trong trang Admin."
        )
    if "unsupported url" in lower:
        return "Đường dẫn này chưa được yt-dlp hỗ trợ."
    if "private" in lower:
        return "Video đang ở chế độ riêng tư hoặc không thể truy cập công khai."
    if "http error 403" in lower or "forbidden" in lower:
        return "Nguồn video từ chối stream này. Hãy thử lại hoặc chọn 720p/480p."
    if any(
        marker in lower
        for marker in (
            "unable to extract",
            "signature",
            "player response",
            "please report this issue",
            "updating yt-dlp",
        )
    ):
        return "yt-dlp không đọc được video này; có thể cần cập nhật yt-dlp."
    return message


def analyze_video(url: str) -> VideoMetadata:
    import yt_dlp

    normalized = normalize_video_url(url)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        **_youtube_js_options(),
        **_cookie_options(),
    }
    for attempt in range(2):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(normalized, download=False)
            break
        except Exception as exc:
            if attempt == 0 and _is_youtube_cookie_error(str(exc)) and _try_refresh_cookies():
                opts = {**opts, **_cookie_options()}
                continue
            raise RuntimeError(friendly_yt_dlp_error(str(exc))) from exc

    if info is None:
        raise RuntimeError("Không đọc được thông tin video.")

    formats = info.get("formats") or []
    heights = {
        fmt.get("height")
        for fmt in formats
        if fmt.get("vcodec") not in (None, "none") and isinstance(fmt.get("height"), int)
    }
    max_height = max(heights) if heights else None

    qualities = [QualityOption("best", QUALITY_LABELS["best"], QUALITY_FORMATS["best"])]
    for quality_id, height in (("1080p", 1080), ("720p", 720), ("480p", 480)):
        if max_height and max_height >= height:
            qualities.append(
                QualityOption(quality_id, QUALITY_LABELS[quality_id], QUALITY_FORMATS[quality_id])
            )

    return VideoMetadata(
        url=normalized,
        title=info.get("title") or "downloaded-video",
        thumbnail=info.get("thumbnail"),
        duration=info.get("duration"),
        uploader=info.get("uploader") or info.get("channel") or info.get("creator"),
        source=info.get("extractor_key") or info.get("extractor"),
        qualities=qualities,
    )


def download_video(url: str, quality: str, output_path: Path) -> Path:
    import yt_dlp

    ffmpeg_error = check_ffmpeg()
    if ffmpeg_error:
        raise RuntimeError(ffmpeg_error)
    if quality not in QUALITY_FORMATS:
        raise RuntimeError("Chất lượng tải xuống không hợp lệ.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_template = str(output_path.parent / "_download_%(id)s.%(ext)s")
    errors: list[str] = []

    refreshed_cookies = False
    use_cookies = bool(_cookie_options())
    tried_without_cookies = False
    index = 0
    while index < len(QUALITY_FALLBACKS[quality]):
        format_selector = QUALITY_FALLBACKS[quality][index]
        _cleanup_download_temps(output_path.parent)
        opts: dict[str, Any] = {
            "format": format_selector,
            "outtmpl": temp_template,
            "continuedl": True,
            "retries": 5,
            "fragment_retries": 5,
            "concurrent_fragment_downloads": 4,
            "merge_output_format": "mp4",
            "noplaylist": True,
            "restrictfilenames": True,
            "windowsfilenames": True,
            "quiet": True,
            "no_warnings": True,
            **_youtube_js_options(),
            **(_cookie_options() if use_cookies else {}),
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([normalize_video_url(url)])
            completed = _find_completed_file(output_path.parent)
            if completed is None:
                raise RuntimeError("Đã tải xong nhưng không tìm thấy tệp video.")
            if output_path.exists():
                output_path.unlink()
            return completed.rename(output_path)
        except Exception as exc:
            message = str(exc)
            lower = message.lower()
            if (
                use_cookies
                and not tried_without_cookies
                and not _is_youtube_cookie_error(message)
                and any(
                    marker in lower
                    for marker in (
                        "http error 403",
                        "forbidden",
                        "login_required",
                        "requested format is not available",
                    )
                )
            ):
                use_cookies = False
                tried_without_cookies = True
                errors.clear()
                index = 0
                continue
            if (
                not refreshed_cookies
                and _is_youtube_cookie_error(message)
                and _try_refresh_cookies()
            ):
                refreshed_cookies = True
                use_cookies = bool(_cookie_options())
                errors.clear()
                index = 0
                continue

            errors.append(message)
            if index == len(QUALITY_FALLBACKS[quality]) - 1:
                _cleanup_download_temps(output_path.parent)
                raise RuntimeError(friendly_yt_dlp_error("; ".join(errors))) from exc
            index += 1

    raise RuntimeError("Không tải được video.")


def _find_completed_file(download_dir: Path) -> Path | None:
    candidates = [
        path
        for path in download_dir.glob("_download_*")
        if path.is_file()
        and not path.name.endswith((".part", ".ytdl", ".temp"))
        and ".part-" not in path.name
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _cleanup_download_temps(download_dir: Path) -> None:
    for path in download_dir.glob("_download_*"):
        if path.is_file():
            with suppress(OSError):
                path.unlink()
