"""Quản lý phiên TikTok Web và điều phối đăng video qua Chrome hoặc phiên cookie cũ."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

from pipeline.infrastructure.audio_timing import probe_video_dimensions
from pipeline.infrastructure.tiktok_bridge_client import (
    BRIDGE_OFFLINE,
    UNCERTAIN,
    HostChromeBridgeUploader,
    Progress,
)
from pipeline.infrastructure.tiktok_diagnostics import DirectUploadError
from pipeline.infrastructure.tiktok_publisher import convert_to_vertical_9x16
from pipeline.infrastructure.tiktok_web_storage import (
    BUSY as BUSY,
)
from pipeline.infrastructure.tiktok_web_storage import (
    WebBusyError,
    exclusive,
    now,
    read_json,
    web_root,
    write_json,
)

Visibility = Literal["public", "private"]
NO_SESSION = "Chưa cấu hình phiên TikTok. Vào Cài đặt để đăng nhập trước khi đăng."
NO_SESSION_CHROME = (
    "Chưa đăng nhập Chrome riêng. Vào Cài đặt bấm 'Đăng nhập bằng Chrome riêng' và quét mã QR."
)
UNAVAILABLE = "Thiếu autotok hoặc Chromium. Hãy dựng lại image của môi trường thử nghiệm."
EXPIRED = "Phiên không hợp lệ. Hãy kiểm tra lại sessionid và tt-target-idc trong Cài đặt."
EXPIRED_CHROME = (
    "Phiên Chrome riêng đã hết hạn. Vào Cài đặt bấm 'Đăng nhập bằng Chrome riêng' "
    "để quét lại mã QR."
)
MOJIBAKE_ERR = (
    "Nội dung mô tả có dấu hiệu lỗi mã hóa UTF-8 (lỗi font tiếng Việt). "
    "Hãy kiểm tra lại chữ có dấu trước khi đăng."
)

# Phát hiện chuỗi tiếng Việt / emoji UTF-8 bị giải mã nhầm sang Latin-1
# (vd: "Pháº§n", "cÃ³", "Äá»", "ðŸ")
_MOJIBAKE_RE = re.compile(
    r"(?:Ã[\x80-\xbf]|Ä[\x80-\xbf]|Æ[\x80-\xbf]|á»[\x80-\xbf]|áº[\x80-\xbf]|ðŸ|â€[\x80-\xbf™œ\x9d¦])"
)


class TikTokDirectUploader(Protocol):
    def save(self, name: str, token: str, dc: str, proxy: str) -> None: ...
    def check(self, name: str) -> bool: ...
    def upload(self, name: str, video: Path, caption: str, **options: Any) -> str | None: ...


def detect_mojibake(text: str) -> bool:
    """Trả về True nếu chuỗi có dấu hiệu UTF-8 bị mã hóa sai kiểu Latin-1/CP1252."""
    if not text:
        return False
    return bool(_MOJIBAKE_RE.search(text))


def _bridge_url() -> str:
    return os.getenv("TIKTOK_HOST_BRIDGE_URL", "").strip().rstrip("/")


def _accounts(root: Path) -> Path:
    return root / "autotok_home" / "accounts"


def _chrome_profile(root: Path) -> Path:
    return root / "chrome_profile"


@lru_cache(maxsize=1)
def runtime_available() -> bool:
    try:
        import autotok
        from playwright.sync_api import sync_playwright

        if not callable(autotok.upload_video):
            return False
        custom = os.getenv("AUTOTOK_BROWSER_PATH")
        if custom:
            return os.access(custom, os.X_OK) and Path(custom).is_file()
        with sync_playwright() as pw:
            # Docker chỉ cài headless shell, không cài bản Chrome có giao diện.
            browser = pw.chromium.launch(headless=True, timeout=10000)
            browser.close()
        return True
    except Exception:
        return False


class AutoTokUploader:
    _supports_progress = True

    def __init__(self, root: Path) -> None:
        import autotok

        self.sdk = autotok
        self.store = autotok.AccountStore(root=_accounts(root), legacy_dirs=[])

    def save(self, name: str, token: str, dc: str, proxy: str) -> None:
        self.sdk.import_session(
            name, token, datacenter=dc or None, proxy=proxy or None, store=self.store
        )

    def check(self, name: str) -> bool:
        return bool(self.sdk.Client.from_account(name, store=self.store).check_session())

    def upload(
        self,
        name: str,
        video: Path,
        caption: str,
        *,
        on_progress: Progress | None = None,
        **options: Any,
    ) -> str | None:
        engine_mode = os.getenv("VIETDUB_TIKTOK_WEB_ENGINE", "studio").strip().lower()
        if engine_mode == "autotok":
            result = self.sdk.upload_video(
                name, video.resolve(), caption, store=self.store, **options
            )
            if not result:
                raise RuntimeError("Publish failed")
            return getattr(result, "video_id", None)

        from pipeline.infrastructure.tiktok_studio_browser import upload_via_tiktok_studio

        account = self.store.load(name)
        return upload_via_tiktok_studio(
            account,
            video.resolve(),
            caption,
            on_progress=on_progress,
            **options,
        )


def _engine(root: Path) -> TikTokDirectUploader:
    if not runtime_available():
        raise ValueError(UNAVAILABLE)
    return AutoTokUploader(root)


def _bridge_engine(root: Path, storage_dir: Path | None = None) -> HostChromeBridgeUploader:
    url = _bridge_url()
    if not url:
        raise ValueError(BRIDGE_OFFLINE)
    return HostChromeBridgeUploader(root, url, storage_dir=storage_dir)


def _message(exc: Exception, *, host_chrome: bool = False) -> str:
    # Không trả lại exception, URL, dữ liệu phản hồi hay thông tin xác thực của SDK.
    detail = f"{type(exc).__name__} {exc}".lower()
    if "uncertain" in detail:
        return UNCERTAIN
    if "bridge" in detail and ("chưa chạy" in detail or "xác thực" in detail):
        return str(exc)
    if "captcha" in detail or "challenge" in detail:
        return "TikTok yêu cầu xác minh. Hãy hoàn tất xác minh trên TikTok rồi thử lại."
    if any(
        x in detail
        for x in (
            "notloggedin",
            "accountnotfound",
            "cookie",
            "expired",
            "login",
            "sessionid",
            "datacenter",
            "unauthorized",
            "401",
        )
    ):
        return EXPIRED_CHROME if host_chrome else EXPIRED
    if any(x in detail for x in ("chromium", "browsernotinstalled", "missingdependency")):
        return UNAVAILABLE
    if any(x in detail for x in ("proxy", "timeout", "connection", "network")):
        return "Không kết nối được TikTok. Kiểm tra mạng và proxy trước khi thử lại."
    return "TikTok chưa xác nhận đăng video. Hãy kiểm tra kênh, phiên đăng nhập và quyền đăng."


def get_web_session_status(storage_dir: Path | None = None) -> dict[str, Any]:
    root = web_root(storage_dir)
    meta = read_json(root / "session_meta.json", {})
    name = meta.get("account_name")
    bridge_url = _bridge_url()
    bridge_online: bool | None = None
    if bridge_url:
        bridge_online = HostChromeBridgeUploader(root, bridge_url, storage_dir).is_online()

    meta_provider = meta.get("provider")
    if meta_provider == "host_chrome":
        saved = bool(name and _chrome_profile(root).is_dir())
        provider = "host_chrome"
        auth_mode = "host_chrome"
        available = bool(bridge_online) if bridge_url else False
    elif bridge_url and not meta_provider:
        saved = False
        provider = "host_chrome"
        auth_mode = "host_chrome"
        available = bool(bridge_online)
    elif bridge_url and meta_provider == "autotok":
        # Đã bật Host Chrome Bridge nhưng máy chỉ còn phiên cookie cũ: yêu cầu chuyển sang QR Chrome
        saved = bool(name and (_accounts(root) / f"{name}.json").is_file())
        provider = "autotok"
        auth_mode = "host_chrome"
        available = bool(bridge_online) or runtime_available()
    else:
        saved = bool(name and (_accounts(root) / f"{name}.json").is_file())
        provider = "autotok"
        auth_mode = "cookie"
        available = runtime_available()

    return {
        "provider": provider,
        "auth_mode": auth_mode,
        "bridge_online": bridge_online,
        "available": available,
        "connected": bool(saved and meta.get("connected")),
        "account_name": name,
        "datacenter": meta.get("datacenter"),
        "has_proxy": bool(meta.get("proxy_masked")),
        "updated_at": meta.get("updated_at"),
        "last_checked_at": meta.get("last_checked_at"),
        "last_error": meta.get("last_error"),
    }


def _validate_account_name(name: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}", name):
        raise ValueError("Tên gợi nhớ chỉ dùng chữ không dấu, số, dấu chấm, gạch ngang hoặc dưới.")


def open_web_session_login(
    account_name: str = "default",
    *,
    timeout_s: int = 180,
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    """Mở Google Chrome thật trên Windows với hồ sơ persistent riêng để quét mã QR 1 lần."""
    name = account_name.strip() or "default"
    _validate_account_name(name)
    root = web_root(storage_dir)
    with exclusive(root):
        bridge = _bridge_engine(root, storage_dir)
        result = bridge.open_login(account_name=name, timeout_s=timeout_s)
        if not result.get("connected"):
            raise ValueError("Chưa hoàn tất đăng nhập TikTok trong Chrome riêng.")
        # Dọn sạch phiên cookie cũ (nếu có) để không bao giờ dùng lại cookie nhân bản
        legacy_dir = _accounts(root)
        if legacy_dir.exists():
            shutil.rmtree(legacy_dir, ignore_errors=True)
        resolved_name = str(result.get("account_name") or name).strip() or name
        stamp = now()
        write_json(
            root / "session_meta.json",
            {
                "provider": "host_chrome",
                "account_name": resolved_name,
                "datacenter": None,
                "proxy_masked": None,
                "connected": True,
                "updated_at": stamp,
                "last_checked_at": stamp,
                "last_error": None,
            },
        )
        return get_web_session_status(storage_dir)


def import_web_session(
    sessionid: str,
    datacenter: str = "",
    account_name: str = "default",
    proxy: str = "",
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    if any(not ch.isprintable() for ch in sessionid + datacenter + account_name + proxy):
        raise ValueError("Thông tin phiên không được chứa ký tự điều khiển hoặc xuống dòng.")
    token, dc, name, server = (x.strip() for x in (sessionid, datacenter, account_name, proxy))
    if not re.fullmatch(r"[A-Za-z0-9._%~+=/-]{1,1024}", token):
        raise ValueError("Vui lòng nhập giá trị sessionid hợp lệ.")
    _validate_account_name(name)
    if dc and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", dc):
        raise ValueError("Giá trị tt-target-idc không hợp lệ.")
    if token in (dc, name):
        raise ValueError("Không dùng mã phiên làm tên tài khoản hoặc mã trung tâm dữ liệu.")
    root = web_root(storage_dir)
    with exclusive(root):
        engine = _engine(root)
        try:
            engine.save(name, token, dc, server)
        except Exception:
            raise ValueError(
                "Không lưu được phiên. Kiểm tra thông tin tài khoản và proxy."
            ) from None
        for old in _accounts(root).glob("*.json"):
            if old.name != f"{name}.json":
                old.unlink()
        write_json(
            root / "session_meta.json",
            {
                "provider": "autotok",
                "account_name": name,
                "datacenter": dc or None,
                "proxy_masked": "***" if server else None,
                "connected": True,
                "updated_at": now(),
                "last_checked_at": None,
                "last_error": None,
            },
        )
        return get_web_session_status(storage_dir)


def _session_engine(
    root: Path, storage_dir: Path | None, *, host_chrome: bool
) -> TikTokDirectUploader:
    return _bridge_engine(root, storage_dir) if host_chrome else _engine(root)


def check_web_session(storage_dir: Path | None = None) -> dict[str, Any]:
    root = web_root(storage_dir)
    with exclusive(root):
        path = root / "session_meta.json"
        meta = read_json(path, {})
        if not meta.get("account_name"):
            raise ValueError(NO_SESSION_CHROME if _bridge_url() else NO_SESSION)
        is_host_chrome = meta.get("provider") == "host_chrome"
        engine = _session_engine(root, storage_dir, host_chrome=is_host_chrome)
        try:
            ok = engine.check(meta["account_name"])
            meta.update(
                connected=ok,
                last_error=None if ok else (EXPIRED_CHROME if is_host_chrome else EXPIRED),
            )
        except WebBusyError:
            raise
        except Exception as exc:
            meta.update(connected=False, last_error=_message(exc, host_chrome=is_host_chrome))
        meta.update(last_checked_at=now())
        write_json(path, meta)
        return get_web_session_status(storage_dir)


def clear_web_session(storage_dir: Path | None = None) -> dict[str, Any]:
    root = web_root(storage_dir)
    with exclusive(root):
        # Xóa phiên Chrome riêng trên Host Bridge nếu đang bật
        if _bridge_url():
            try:
                _bridge_engine(root, storage_dir).disconnect()
            except WebBusyError:
                raise
            except Exception:
                pass
        profile = _chrome_profile(root)
        if profile.exists():
            shutil.rmtree(profile, ignore_errors=True)
        # Xóa được phiên cookie cũ kể cả khi SDK bị gỡ khỏi image.
        folder = _accounts(root)
        if folder.exists():
            shutil.rmtree(folder)
        (root / "session_meta.json").unlink(missing_ok=True)
        return get_web_session_status(storage_dir)


def _prepare_video(
    video_path: Path, folder: Path, convert_vertical: bool, on_progress: Progress | None
) -> Path:
    size = probe_video_dimensions(video_path)
    if not size:
        raise ValueError("Không đọc được kích thước video MP4.")
    if not convert_vertical or size[0] <= size[1]:
        return video_path
    if on_progress:
        on_progress("Đang chuyển video sang khổ dọc 9:16...", 25)
    output = folder / "vertical.mp4"
    try:
        convert_to_vertical_9x16(video_path, output)
    except Exception:
        raise ValueError("Không chuyển được video sang khổ dọc. Hãy kiểm tra FFmpeg.") from None
    return output


def publish_video_direct_web(
    video_path: Path,
    caption: str,
    visibility: Visibility = "public",
    ai_label: bool = False,
    allow_comment: bool = True,
    allow_duet: bool = True,
    allow_stitch: bool = True,
    convert_vertical: bool = True,
    on_progress: Progress | None = None,
    storage_dir: Path | None = None,
    *,
    expected_session: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not video_path.is_file() or video_path.suffix.lower() != ".mp4":
        raise ValueError("Không tìm thấy tệp MP4 hợp lệ.")
    if visibility not in ("public", "private"):
        raise ValueError("Quyền riêng tư không hợp lệ.")
    if not caption.strip():
        raise ValueError("Cần có nội dung mô tả video.")
    if detect_mojibake(caption):
        raise ValueError(MOJIBAKE_ERR)

    root = web_root(storage_dir)
    with exclusive(root), tempfile.TemporaryDirectory(dir=root) as folder:
        status = get_web_session_status(storage_dir)
        if not status["connected"]:
            raise ValueError(
                NO_SESSION_CHROME if status.get("auth_mode") == "host_chrome" else NO_SESSION
            )
        if expected_session and status["updated_at"] != expected_session:
            raise ValueError("Phiên TikTok đã thay đổi. Vui lòng chọn lại tài khoản.")

        engine = _session_engine(root, storage_dir, host_chrome=status["provider"] == "host_chrome")

        path = _prepare_video(video_path, Path(folder), convert_vertical, on_progress)
        if on_progress:
            on_progress("Đang tải video lên TikTok và chờ xác nhận...", 65)
        try:
            upload_kwargs: dict[str, Any] = {
                "visibility": visibility,
                "ai_label": ai_label,
                "allow_comment": allow_comment,
                "allow_duet": allow_duet,
                "allow_stitch": allow_stitch,
            }
            if getattr(engine, "_supports_progress", False) is True:
                upload_kwargs["on_progress"] = on_progress
            if dry_run and getattr(engine, "_supports_dry_run", False) is True:
                upload_kwargs["dry_run"] = True
            video_id = engine.upload(
                status["account_name"],
                path,
                caption.strip()[:2200],
                **upload_kwargs,
            )
        except Exception as exc:
            failure = DirectUploadError(exc)
            meta = read_json(root / "session_meta.json", {})
            meta["last_error"] = str(failure)
            if failure.diagnostic["reason"] == "session":
                meta["connected"] = False
            write_json(root / "session_meta.json", meta)
            raise failure from None
        if status["last_error"]:
            meta = read_json(root / "session_meta.json", {})
            meta["last_error"] = None
            write_json(root / "session_meta.json", meta)
        result: dict[str, Any] = {
            "ok": True,
            "provider": status["provider"],
            "visibility": visibility,
            "vertical_9x16": path != video_path,
            "video_id": video_id,
        }
        if dry_run:
            result["dry_run"] = True
            report = getattr(engine, "last_dry_run_report", None)
            if isinstance(report, dict):
                result["dry_run_report"] = report
        return result
