"""Chỉ giữ mã số và nhãn đã định nghĩa. Không lưu URL, nội dung phản hồi hay cookie."""

from __future__ import annotations

import json
import re
from typing import Any

STAGES = {
    "create project": "Khởi tạo lượt đăng",
    "upload auth": "Xin quyền tải tệp",
    "apply upload": "Xin địa chỉ tải tệp",
    "upload part": "Tải dữ liệu video",
    "finish upload": "Ghép các phần đã tải",
    "commit upload": "Xác nhận tệp đã tải",
    "tiktok.com": "Chuẩn bị gửi bài",
    "browser": "Chuẩn bị trình duyệt",
    "publish": "Gửi yêu cầu đăng",
    "session": "Đọc phiên đăng nhập",
    "validation": "Kiểm tra dữ liệu đầu vào",
    "upload": "Tải tệp lên TikTok",
    "unknown": "Xử lý trong bộ đăng TikTok",
}

# Nhãn công đoạn của autotok 2.1.0, chỉ đọc tiền tố lỗi có cấu trúc.
_ERRORS = {
    "PublishError": "publish",
    "PublishUncertainError": "publish",
    "NotLoggedInError": "upload auth",
    "AccountNotFoundError": "session",
    "SigningError": "browser",
    "BrowserNotInstalledError": "browser",
    "MissingDependencyError": "browser",
    "RemoteBrowserError": "browser",
    "ValidationError": "validation",
    "UploadError": "upload",
}


class BridgeError(RuntimeError):
    """Giữ mã lỗi của Bridge để dùng chung bộ phân loại với SDK."""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        http_status: int | None = None,
        status_code: int | None = None,
        status_msg: str = "",
    ) -> None:
        super().__init__(message)
        self.kind = kind if kind in _ERRORS else "UploadError"
        self.status = http_status
        self.status_code = status_code
        self.status_msg = status_msg


def _number(value: object) -> int | None:
    if isinstance(value, (str, int)) and re.fullmatch(r"-?[0-9]{1,10}", str(value)):
        return int(value)
    return None


def _error_data(exc: Exception) -> dict[str, Any]:
    obj = getattr(exc, "response", None)
    if isinstance(obj, dict) and obj:
        return obj
    for field in ("body", "status_msg"):
        val = getattr(exc, field, None)
        if isinstance(val, str) and val.lstrip().startswith("{"):
            try:
                parsed = json.loads(val[:4096])
            except (ValueError, RecursionError):
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


def _reason(detail: str, status: int | None, kind: str) -> tuple[str, str]:
    if kind == "PublishUncertainError":
        return "uncertain", "Chưa rõ TikTok đã nhận bài chưa. Kiểm tra kênh trước khi thử lại."
    if "captcha" in detail or "challenge" in detail or "verify identity" in detail:
        return "verification", "TikTok yêu cầu xác minh. Hãy hoàn tất xác minh trên TikTok."
    if kind in {"NotLoggedInError", "AccountNotFoundError"} or any(
        x in detail
        for x in (
            "session expired",
            "cookie expired",
            "login expired",
            "not logged in",
            "session is invalid",
            "login required",
            "log in again to continue",
        )
    ):
        return "session", "Phiên hết hạn hoặc không hợp lệ. Kiểm tra sessionid và tt-target-idc."
    if status == 429 or "too many requests" in detail or "too frequently" in detail:
        return "rate_limit", "TikTok giới hạn tần suất. Hãy chờ trước khi thử lại."
    if status == 413 or "file too large" in detail:
        return "size", "Máy chủ từ chối vì tệp quá lớn. Hãy giảm dung lượng video."
    if status is not None and status >= 500:
        return "server", "Máy chủ gặp lỗi. Kiểm tra kênh trước khi thử lại sau."
    if "duplicate" in detail or "already posted" in detail:
        return "duplicate", "TikTok báo nội dung trùng. Hãy kiểm tra các bài đã đăng trên kênh."
    if "copyright" in detail or "community guidelines" in detail:
        return "content", "Hãy xem thông báo về bản quyền hoặc chính sách nội dung trong TikTok."
    if "duration" in detail or "video too long" in detail:
        return "duration", "TikTok báo lỗi thời lượng. Kiểm tra giới hạn video của tài khoản."
    if "privacy" in detail or "visibility" in detail:
        return "visibility", "TikTok báo lỗi quyền hiển thị. Kiểm tra tùy chọn của tài khoản."
    if "caption" in detail or "hashtag" in detail:
        return "caption", "TikTok báo lỗi mô tả hoặc hashtag. Hãy kiểm tra lại nội dung."
    if "invalid param" in detail:
        return (
            "parameter",
            "TikTok từ chối tham số yêu cầu đăng (mã 5). "
            "Hãy kiểm tra phiên đăng nhập hoặc thử đăng lại.",
        )
    if status in (401, 403):
        return "access", "Máy chủ từ chối truy cập. Hãy kiểm tra phiên và thông báo trong TikTok."
    if "non-json" in detail or "unexpected response" in detail:
        return "invalid_response", "Máy chủ trả về dữ liệu không đúng định dạng dự kiến."
    if kind in ("BrowserNotInstalledError", "MissingDependencyError"):
        return "runtime", "Thiếu môi trường Chromium. Hãy kiểm tra image của lab."
    if kind == "SigningError":
        return "browser", "Trình duyệt không hoàn tất bước chuẩn bị. Yêu cầu đăng chưa được gửi."
    if kind == "PublishError":
        return "rejected", "TikTok từ chối yêu cầu đăng. Hãy xem thông báo trên tài khoản."
    if any(
        x in detail for x in ("proxyerror", "timeout", "timed out", "connection", "network error")
    ):
        return "network", "Kết nối bị gián đoạn. Kiểm tra mạng và proxy nếu có."
    if kind == "UploadError":
        return "transfer", "Không tải xong tệp. Chưa đến bước gửi yêu cầu đăng."
    return "unknown", "Chưa xác định kết quả. Kiểm tra kênh trước khi thử lại."


class DirectUploadError(ValueError):
    """Thông tin đã lọc để lưu vào lịch sử lượt đăng."""

    def __init__(self, exc: Exception) -> None:
        kind = exc.kind if isinstance(exc, BridgeError) else type(exc).__name__
        text = str(exc)
        stage = _ERRORS.get(kind, "unknown")
        part = None
        if kind == "UploadError":
            prefix = text.partition(":")[0]
            match = re.fullmatch(r"upload part (\d{1,6})", prefix)
            if match:
                stage = "upload part"
                part = int(match[1])
            elif prefix in STAGES:
                stage = prefix
        http = _number(getattr(exc, "status", None))
        match = re.match(r"^publish: HTTP (\d{3})\b", text)
        if match and kind == "PublishError":
            http = int(match[1])
        if http is not None and not 100 <= http <= 599:
            http = None
        response = _error_data(exc)
        code = _number(getattr(exc, "status_code", None))
        if code is None:
            code = _number(response.get("status_code"))
        detail = " ".join(
            [text, str(getattr(exc, "status_msg", "")), str(response.get("status_msg", ""))]
        ).lower()
        reason, message = _reason(detail, http, kind)
        label = STAGES[stage]
        if part is not None:
            label += f" (phần {part})"
        self.diagnostic = {
            "stage": stage,
            "stage_label": label,
            "reason": reason,
            "error_type": kind if kind in _ERRORS else "OtherError",
            "http_status": http,
            "tiktok_code": code,
            "part": part,
        }
        super().__init__(message)
