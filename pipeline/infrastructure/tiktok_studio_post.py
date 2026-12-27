"""Đọc yêu cầu đăng và phân loại phản hồi của TikTok Studio."""

from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass
from typing import Any

POST_FETCH_TIMEOUT_MS = 60_000


class StudioError(RuntimeError):
    """Thông tin lỗi Studio dùng chung cho Bridge và SDK."""

    def __init__(
        self,
        message: str,
        *,
        kind: str = "UploadError",
        status_code: int | None = None,
        status_msg: str = "",
        http_status: int | None = None,
        response: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.status_msg = status_msg
        self.status = http_status
        self.response = response or {}


def _extract_item_id(data: dict[str, Any], fallback_vid: str | None) -> str | None:
    items = data.get("single_post_resp_list")
    if isinstance(items, list) and items:
        first = items[0]
        if isinstance(first, dict) and first.get("item_id"):
            return str(first["item_id"])
    if data.get("project_id"):
        return str(data["project_id"])
    return fallback_vid


def _first_entry(body: dict[str, Any], key: str) -> dict[str, Any]:
    entries = body.get(key) or []
    return entries[0] if entries and isinstance(entries[0], dict) else {}


def _build_redacted_report(
    req: Any,
    body: dict[str, Any],
    feature: dict[str, Any],
    post: dict[str, Any],
    visibility_type: int | None,
    webdriver_flag: bool | None,
) -> dict[str, Any]:
    """Trích các trường cần kiểm tra, không ghi cookie hay token."""
    headers = {str(k).lower(): str(v) for k, v in (getattr(req, "headers", None) or {}).items()}
    parsed = urllib.parse.urlparse(str(getattr(req, "url", "") or ""))
    query = urllib.parse.parse_qs(parsed.query)
    raw_common = body.get("post_common_info")
    post_common = raw_common if isinstance(raw_common, dict) else {}

    def _find_field(name: str) -> Any:
        for src in (post, post_common, feature, body):
            if isinstance(src, dict) and src.get(name):
                return src[name]
        # Kiểm tra thêm một cấp lồng nhau trong text_info hoặc caption_info.
        for src in (post, post_common, feature):
            if not isinstance(src, dict):
                continue
            for val in src.values():
                if isinstance(val, dict) and val.get(name):
                    return val[name]
        return None

    text_extra = _find_field("text_extra") or []
    hashtags = [
        str(item.get("hashtag_name") or item.get("hashtagName"))
        for item in text_extra
        if isinstance(item, dict) and (item.get("hashtag_name") or item.get("hashtagName"))
    ]
    caption_val = _find_field("caption") or _find_field("text") or ""
    markup_val = _find_field("markup_text") or ""
    return {
        "sec_ch_ua": headers.get("sec-ch-ua", ""),
        "sec_ch_ua_platform": headers.get("sec-ch-ua-platform", ""),
        "user_agent": headers.get("user-agent", ""),
        "has_headless_marker": "headless"
        in (headers.get("sec-ch-ua", "") + headers.get("user-agent", "")).lower(),
        "tz_name": (query.get("tz_name") or [""])[0],
        "has_ticket_guard_key": bool(headers.get("tt-ticket-guard-public-key")),
        "webdriver": bool(webdriver_flag),
        "visibility_type": visibility_type,
        "caption_text": caption_val,
        "markup_text": markup_val,
        "text_extra_hashtags": hashtags,
    }


@dataclass
class StudioPost:
    """Mỗi lần mở trang đăng có một bộ theo dõi riêng."""

    visibility: str
    dry_run: bool
    webdriver_flag: bool | None = None
    report: dict[str, Any] | None = None
    guard_error: str | None = None
    preview: bool = False
    request_video_id: str | None = None
    uncertain: bool = False
    http_status: int | None = None
    non_json: bool = False
    response: dict[str, Any] | None = None
    done: bool = False

    def handle(self, route: Any) -> None:
        req = route.request
        raw_body = req.post_data or "{}"
        try:
            body = json.loads(raw_body)
        except ValueError:
            body = {}
        feature = _first_entry(body, "feature_common_info_list")
        post = _first_entry(body, "single_post_req_list")
        req_vid = post.get("video_id")
        actual_vis = (feature.get("privacy_setting_info") or {}).get("visibility_type")
        self.report = _build_redacted_report(
            req, body, feature, post, actual_vis, self.webdriver_flag
        )
        expected_vis = 1 if self.visibility == "private" else 0
        if actual_vis is not None and actual_vis != expected_vis:
            self.guard_error = (
                "validation: quyền hiển thị trên TikTok Studio không khớp tùy chọn đã chọn."
            )
            route.abort()
        elif self.dry_run:
            self.preview = True
            self.request_video_id = req_vid
            route.abort()
        else:
            self._forward(route, req_vid)
        # Playwright có thể trả quyền điều khiển cho vòng chờ trong lúc fetch/fulfill.
        self.done = True

    def _forward(self, route: Any, req_vid: str | None) -> None:
        try:
            upstream = route.fetch(timeout=POST_FETCH_TIMEOUT_MS)
        except Exception:
            self.uncertain = True
            route.abort()
            return
        self.http_status = upstream.status
        self.request_video_id = req_vid
        try:
            self.response = upstream.json()
        except Exception:
            self.non_json = True
        route.fulfill(response=upstream)

    def result(self) -> dict[str, Any]:
        if not self.done:
            raise StudioError(
                "publish: không nhận được phản hồi xác nhận từ TikTok Studio.",
                kind="PublishUncertainError",
            )
        if self.guard_error:
            raise StudioError(self.guard_error, kind="UploadError")
        if self.preview:
            return {
                "dry_run": True,
                "video_id": None,
                "dry_run_report": self.report or {},
            }
        if self.uncertain:
            raise StudioError(
                "publish request failed; check the account before retrying.",
                kind="PublishUncertainError",
            )
        http_status = self.http_status
        if http_status != 200:
            raise StudioError(
                f"publish: HTTP {http_status}",
                kind="PublishError",
                http_status=http_status,
            )
        if self.non_json:
            raise StudioError(
                "publish: TikTok returned a non-JSON response.",
                kind="PublishUncertainError",
            )

        data = self.response or {}
        code = data.get("status_code")
        msg = str(data.get("status_msg") or "")
        if code != 0:
            raise StudioError(
                f"TikTok rejected the post: {msg or 'unknown error'} (status_code={code})",
                kind="PublishError",
                status_code=code,
                status_msg=msg,
                response=data,
            )
        return {
            "dry_run": False,
            "video_id": _extract_item_id(data, self.request_video_id),
            "report": self.report or {},
        }
