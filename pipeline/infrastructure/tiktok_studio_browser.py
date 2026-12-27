"""Dang video truc tiep qua giao dien web TikTok Studio bang Playwright Chrome/Chromium.

Ho tro 2 che do:
1. `publish_on_studio_page()` (khuyen nghi, dung trong Host Chrome Bridge):
   Chay tren cua so Google Chrome that da dang nhap QR trong ho so persistent rieng
   (`launch_persistent_context(channel="chrome")`), giu nguyen `IndexedDB`
   (`tt-ticket-guard` ECDSA keypair), mui gio `Asia/Ho_Chi_Minh`, ngon ngu `vi-VN`,
   khong goi `/passport/web/account/info/` va khong nhan ban `sessionid`.
2. `upload_via_tiktok_studio()` (du phong cho moi truong unit test / cookie cu).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from autotok.accounts import Account
    from autotok.proxy import Proxy

ProgressCallback = Callable[[str, int], None]

STUDIO_UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload"
PASSPORT_INFO_URL = "https://www.tiktok.com/passport/web/account/info/?aid=1988"
HOME_URL = "https://www.tiktok.com/"

_OVERLAY_SELECTOR = "#react-joyride-portal"
_POST_BTN_SELECTOR = "button[data-e2e='post_video_button']"
_CAPTION_SELECTORS = (
    "[data-e2e='caption_container'] [contenteditable='true']",
    ".public-DraftEditor-content[contenteditable='true']",
    "div[contenteditable='true'][role='combobox']",
    "div[contenteditable='true']",
)
_HASHTAG_RE = re.compile(r"(#[0-9A-Za-z_\u00C0-\u024F\u1E00-\u1EFF]+)")
_HASHTAG_SUGGESTION_SELECTORS = (
    ".mention-list-popover .hashtag-suggestion-item[role='option']",
    ".hashtag-suggestion-item[role='option']",
    "[data-e2e='hashtag_suggestion_item']",
    "[class*='hashtag-suggestion'] [role='option']",
    "[class*='mention-list'] [role='option']",
)


class StudioError(RuntimeError):
    """Loi co cau truc khong phu thuoc autotok."""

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


def tokenize_caption_line(line: str) -> list[tuple[str, bool]]:
    """Tach mot dong caption thanh cac doan (text, is_hashtag) giu nguyen UTF-8."""
    parts: list[tuple[str, bool]] = []
    pos = 0
    for match in _HASHTAG_RE.finditer(line):
        if match.start() > pos:
            parts.append((line[pos : match.start()], False))
        parts.append((match.group(1), True))
        pos = match.end()
    if pos < len(line):
        parts.append((line[pos:], False))
    return parts


def _playwright_proxy(proxy: Proxy | None) -> dict[str, str] | None:
    if proxy is None:
        return None
    server = f"{proxy.scheme}://{proxy.host}:{proxy.port}"
    cfg: dict[str, str] = {"server": server}
    if proxy.username:
        cfg["username"] = proxy.username
    if proxy.password:
        cfg["password"] = proxy.password
    return cfg


def _account_cookies(account: Account) -> list[dict[str, Any]]:
    cookies: list[dict[str, Any]] = []
    for raw in account.cookies:
        name = str(raw.get("name") or "").strip()
        value = str(raw.get("value") or "")
        if not name or not value:
            continue
        cookies.append(
            {
                "name": name,
                "value": value,
                "domain": raw.get("domain") or ".tiktok.com",
                "path": raw.get("path") or "/",
                "secure": True,
            }
        )
    if account.datacenter and not any(c["name"] == "tt-target-idc" for c in cookies):
        cookies.append(
            {
                "name": "tt-target-idc",
                "value": account.datacenter,
                "domain": ".tiktok.com",
                "path": "/",
                "secure": True,
            }
        )
    return cookies


def _clear_overlays(page: Any) -> None:
    """Dong hop thoai huong dan/thong bao ma KHONG xoa [data-floating-ui-portal] cua dropdown."""
    try:
        modal = page.locator(".TUXModal-overlay")
        if modal.count() > 0:
            for lbl in ("Hủy", "Cancel", "Not now", "Để sau", "Got it", "Đã hiểu"):
                btn = page.locator(f".TUXModal-overlay button:has-text('{lbl}')").first
                if btn.count() > 0:
                    try:
                        btn.click(force=True, timeout=2000)
                        page.wait_for_timeout(300)
                        break
                    except Exception:
                        pass
    except Exception:
        pass
    page.evaluate(
        """(sel) => {
            document.querySelectorAll(sel).forEach(el => el.remove());
        }""",
        _OVERLAY_SELECTOR,
    )


def _select_hashtag_suggestion(page: Any, tag_without_hash: str) -> bool:
    """Chon goi y hashtag cua Draft.js neu danh sach goi y hien thi."""
    target_lower = tag_without_hash.lower()
    for sel in _HASHTAG_SUGGESTION_SELECTORS:
        try:
            items = page.locator(sel)
            count = min(items.count(), 8)
        except Exception:
            continue
        if count <= 0:
            continue
        fallback_item = None
        for idx in range(count):
            item = items.nth(idx)
            try:
                if hasattr(item, "is_visible") and not item.is_visible():
                    continue
                txt = (item.inner_text() or "").strip()
            except Exception:
                continue
            if not txt:
                continue
            first_token = txt.splitlines()[0].strip().lstrip("#").lower()
            if first_token == target_lower:
                item.click(force=True, timeout=3000)
                page.wait_for_timeout(200)
                return True
            if fallback_item is None:
                fallback_item = item
        if fallback_item is not None:
            try:
                fallback_item.click(force=True, timeout=3000)
                page.wait_for_timeout(200)
                return True
            except Exception:
                pass
    return False


def _set_caption(page: Any, caption: str) -> None:
    """Dien mo ta tieng Viet UTF-8 va chuyen #Hashtag thanh the Draft.js bam duoc."""
    editor = None
    for sel in _CAPTION_SELECTORS:
        loc = page.locator(sel).first
        if loc.count() > 0:
            editor = loc
            break
    if editor is None:
        return
    editor.click(force=True, timeout=5000)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.wait_for_timeout(150)

    lines = caption.splitlines()
    for line_idx, line in enumerate(lines):
        tokens = tokenize_caption_line(line)
        for tok_idx, (chunk, is_hashtag) in enumerate(tokens):
            if not is_hashtag:
                if chunk:
                    page.keyboard.insert_text(chunk)
                continue
            tag_body = chunk[1:]
            # Go '#' bang key event de Draft.js kich hoat menu hashtag
            if hasattr(page.keyboard, "type"):
                page.keyboard.type("#", delay=35)
                if tag_body:
                    page.keyboard.type(tag_body, delay=25)
            else:
                page.keyboard.insert_text(chunk)
            page.wait_for_timeout(900)
            picked = _select_hashtag_suggestion(page, tag_body)
            if not picked:
                # Neu khong hien goi y, dong popup va chen khoang trang neu can
                page.keyboard.press("Escape")
                next_is_space = (
                    tok_idx + 1 < len(tokens)
                    and not tokens[tok_idx + 1][1]
                    and tokens[tok_idx + 1][0].startswith(" ")
                )
                if not next_is_space and tok_idx + 1 < len(tokens):
                    page.keyboard.insert_text(" ")
        if line_idx < len(lines) - 1:
            page.keyboard.press("Enter")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)


def _set_visibility(page: Any, visibility: str) -> None:
    target_labels = (
        ("Only you", "Chỉ mình bạn", "Chỉ mình tôi")
        if visibility == "private"
        else ("Everyone", "Mọi người")
    )
    trigger_selectors = (
        "[data-e2e='privacy_dropdown']",
        "button.Select__trigger:has-text('Everyone')",
        "button.Select__trigger:has-text('Only you')",
        "button.Select__trigger:has-text('Friends')",
        "button.Select__trigger:has-text('Mọi người')",
        "button.Select__trigger:has-text('Chỉ mình bạn')",
        "button.Select__trigger:has-text('Chỉ mình tôi')",
        "button.Select__trigger:has-text('Bạn bè')",
        "button:has-text('Everyone')",
        "button:has-text('Only you')",
        "button:has-text('Mọi người')",
        "button:has-text('Chỉ mình bạn')",
        "button:has-text('Chỉ mình tôi')",
    )
    trigger = None
    for sel in trigger_selectors:
        loc = page.locator(sel).first
        if loc.count() > 0:
            trigger = loc
            break
    if trigger is None:
        if visibility == "private":
            raise StudioError(
                "validation: không tìm thấy mục chọn quyền riêng tư trên TikTok Studio.",
                kind="UploadError",
            )
        return

    current_text = (trigger.inner_text() or "").strip()
    if any(lbl.lower() in current_text.lower() for lbl in target_labels):
        return

    if hasattr(trigger, "scroll_into_view_if_needed"):
        with contextlib.suppress(Exception):
            trigger.scroll_into_view_if_needed(timeout=3000)
    trigger.click(timeout=5000)
    page.wait_for_timeout(700)
    for lbl in target_labels:
        for opt_sel in (
            f".Select__item[role='option']:has-text('{lbl}')",
            f"[role='option']:has-text('{lbl}')",
            f"li:has-text('{lbl}')",
            f"text='{lbl}'",
        ):
            opt = page.locator(opt_sel).last
            if opt.count() > 0:
                opt.click(force=True, timeout=5000)
                page.wait_for_timeout(500)
                return
    if visibility == "private":
        raise StudioError(
            "validation: không chọn được chế độ Chỉ mình tôi trên TikTok Studio.",
            kind="UploadError",
        )


def _set_checkbox_by_labels(page: Any, labels: tuple[str, ...], desired: bool) -> None:
    for label in labels:
        loc = page.locator(f"label:has-text('{label}') input[type='checkbox']").first
        if loc.count() == 0:
            continue
        try:
            checked = bool(loc.is_checked())
            if checked != desired:
                loc.click(force=True, timeout=3000)
                page.wait_for_timeout(200)
            return
        except Exception:
            continue


def _set_ai_label(page: Any, enabled: bool) -> None:
    if not enabled:
        return
    for label in ("Show more", "Xem thêm"):
        btn = page.locator(
            f"button:has-text('{label}'), div[role='button']:has-text('{label}')"
        ).first
        if btn.count() > 0:
            try:
                btn.click(force=True, timeout=3000)
                page.wait_for_timeout(400)
                break
            except Exception:
                pass
    for sel in (
        "input[type='checkbox'][aria-label*='AI']",
        "[data-e2e*='aigc'] input[type='checkbox']",
        "[data-e2e*='aigc'] [role='switch']",
    ):
        loc = page.locator(sel).first
        if loc.count() > 0:
            try:
                is_on = (
                    loc.is_checked()
                    if loc.get_attribute("type") == "checkbox"
                    else loc.get_attribute("aria-checked") == "true"
                )
                if not is_on:
                    loc.click(force=True, timeout=3000)
                    page.wait_for_timeout(300)
                return
            except Exception:
                continue


def _wait_upload_ready(
    page: Any,
    *,
    timeout_ms: int,
    on_progress: ProgressCallback | None = None,
) -> None:
    """Cho den khi nut Post tren TikTok Studio da san sang (video tai & CommitUpload xong)."""
    check_js = """(sel) => {
        const btn = document.querySelector(sel);
        if (!btn) return false;
        if (btn.disabled) return false;
        if (btn.getAttribute('aria-disabled') === 'true') return false;
        if (btn.getAttribute('data-disabled') === 'true') return false;
        return true;
    }"""
    if on_progress is None:
        page.wait_for_function(check_js, arg=_POST_BTN_SELECTOR, timeout=timeout_ms)
        return

    deadline = time.monotonic() + (timeout_ms / 1000.0)
    last_reported = -1
    while True:
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            raise StudioError(
                "upload: quá thời gian chờ TikTok Studio xử lý video.",
                kind="UploadError",
            )
        slice_ms = min(10_000, remaining_ms)
        try:
            page.wait_for_function(check_js, arg=_POST_BTN_SELECTOR, timeout=slice_ms)
            return
        except Exception as exc:
            if "timeout" not in str(exc).lower():
                raise
            if "/login" in (getattr(page, "url", "") or ""):
                raise StudioError(
                    "session expired: redirected to TikTok login",
                    kind="NotLoggedInError",
                ) from None
            try:
                pct_val = page.evaluate(
                    """() => {
                        const txt = document.body ? (document.body.innerText || '') : '';
                        const m = txt.match(/(\\d{1,3})%/);
                        return m ? parseInt(m[1], 10) : null;
                    }"""
                )
            except Exception:
                pct_val = None
            if isinstance(pct_val, int) and 0 <= pct_val <= 100 and pct_val != last_reported:
                mapped = 60 + int(pct_val * 0.14)
                on_progress(f"Đang tải video lên TikTok Studio ({pct_val}%)...", mapped)
                last_reported = pct_val


def _extract_item_id(data: dict[str, Any], fallback_vid: str | None) -> str | None:
    items = data.get("single_post_resp_list")
    if isinstance(items, list) and items:
        first = items[0]
        if isinstance(first, dict) and first.get("item_id"):
            return str(first["item_id"])
    if data.get("project_id"):
        return str(data["project_id"])
    return fallback_vid


def _build_redacted_report(req: Any, body: dict[str, Any], webdriver_flag: Any) -> dict[str, Any]:
    """Trich xuat thong tin kiem chung an toan (TUYET DOI khong chua cookie hay token)."""
    headers = {str(k).lower(): str(v) for k, v in (getattr(req, "headers", None) or {}).items()}
    parsed = urllib.parse.urlparse(str(getattr(req, "url", "") or ""))
    query = urllib.parse.parse_qs(parsed.query)
    features = body.get("feature_common_info_list") or []
    feat0 = features[0] if features and isinstance(features[0], dict) else {}
    privacy = feat0.get("privacy_setting_info") or {}
    single_list = body.get("single_post_req_list") or []
    post0 = single_list[0] if single_list and isinstance(single_list[0], dict) else {}
    raw_common = body.get("post_common_info")
    post_common = raw_common if isinstance(raw_common, dict) else {}

    def _find_field(name: str) -> Any:
        for src in (post0, post_common, feat0, body):
            if isinstance(src, dict) and src.get(name):
                return src[name]
        # Tim them trong cac dict con 1 tang (vi du text_info / caption_info)
        for src in (post0, post_common, feat0):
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
        "visibility_type": privacy.get("visibility_type"),
        "caption_text": caption_val,
        "markup_text": markup_val,
        "text_extra_hashtags": hashtags,
    }


def publish_on_studio_page(
    page: Any,
    video_path: Path,
    caption: str,
    *,
    visibility: str = "public",
    ai_label: bool = False,
    allow_comment: bool = True,
    allow_duet: bool = True,
    allow_stitch: bool = True,
    on_progress: ProgressCallback | None = None,
    upload_timeout_s: float = 300.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Thuc hien quy trinh tai video + dien caption/hashtag + xac nhan tren TikTok Studio.

    Khong goi `/passport/web/account/info/` va khong ghi log cookie/token.
    Neu `dry_run=True`, chan goi tin `POST /project/post/v1/` ngay truoc khi gui ra mang
    va tra ve `dry_run_report` da an sach bi mat de kiem chung.
    """
    expected_vis = 1 if visibility == "private" else 0
    captured: dict[str, Any] = {}
    guard_error: list[str] = []
    webdriver_flag: Any = None

    def _handle_post(route: Any) -> None:
        req = route.request
        raw_body = req.post_data or "{}"
        try:
            body = json.loads(raw_body)
        except ValueError:
            body = {}
        features = body.get("feature_common_info_list") or []
        privacy = (
            features[0].get("privacy_setting_info", {})
            if features and isinstance(features[0], dict)
            else {}
        )
        actual_vis = privacy.get("visibility_type")
        single_list = body.get("single_post_req_list") or []
        req_vid = (
            single_list[0].get("video_id")
            if single_list and isinstance(single_list[0], dict)
            else None
        )
        captured["report"] = _build_redacted_report(req, body, webdriver_flag)
        if actual_vis is not None and actual_vis != expected_vis:
            guard_error.append(
                "validation: quyền hiển thị trên TikTok Studio không khớp tùy chọn đã chọn."
            )
            route.abort()
            return
        if dry_run:
            captured["dry_run"] = True
            captured["req_video_id"] = req_vid
            route.abort()
            return
        try:
            upstream = route.fetch(timeout=60_000)
        except Exception as exc:
            captured["uncertain"] = str(exc)
            route.abort()
            return
        captured["http_status"] = upstream.status
        captured["req_video_id"] = req_vid
        try:
            captured["json"] = upstream.json()
        except Exception:
            captured["non_json"] = True
        route.fulfill(response=upstream)

    page.route("**/project/post/**", _handle_post)

    if on_progress:
        on_progress("Đang mở TikTok Studio và tải video lên...", 45)
    page.goto(STUDIO_UPLOAD_URL, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(3000)
    if "/login" in (page.url or ""):
        raise StudioError("session expired: redirected to TikTok login", kind="NotLoggedInError")

    try:
        webdriver_flag = page.evaluate("() => navigator.webdriver")
    except Exception:
        webdriver_flag = None

    file_input = page.locator("input[type='file']").first
    file_input.wait_for(state="attached", timeout=25_000)
    file_input.set_input_files(str(video_path.resolve()))

    if on_progress:
        on_progress("Đang chờ TikTok Studio xử lý tệp video...", 60)
    _wait_upload_ready(page, timeout_ms=int(upload_timeout_s * 1000), on_progress=on_progress)
    page.wait_for_timeout(1500)

    if on_progress:
        on_progress("Đang điền mô tả, hashtag và tùy chọn đăng...", 78)
    _clear_overlays(page)
    page.wait_for_timeout(300)
    _set_caption(page, caption.strip()[:2200])
    _set_visibility(page, visibility)
    _set_checkbox_by_labels(page, ("Comment", "Bình luận"), bool(allow_comment))
    _set_checkbox_by_labels(
        page,
        ("Reuse of content", "Tái sử dụng nội dung"),
        bool(allow_duet or allow_stitch),
    )
    _set_checkbox_by_labels(page, ("Duet",), bool(allow_duet))
    _set_checkbox_by_labels(page, ("Stitch", "Ghép nối"), bool(allow_stitch))
    _set_ai_label(page, bool(ai_label))

    if on_progress:
        on_progress(
            "Đang kiểm tra gói tin (Dry-Run)..."
            if dry_run
            else "Đang gửi yêu cầu đăng và chờ TikTok xác nhận...",
            90,
        )
    _clear_overlays(page)
    page.locator(_POST_BTN_SELECTOR).first.click(force=True, timeout=10_000)

    for _ in range(35):
        if captured or guard_error:
            break
        if page.locator(".TUXModal-overlay").count() > 0:
            for btn in page.locator(".TUXModal-overlay button").all():
                txt = (btn.inner_text() or "").strip()
                if txt in ("Post now", "Post", "Continue", "Đăng ngay", "Tiếp tục"):
                    try:
                        btn.click(force=True, timeout=3000)
                        break
                    except Exception:
                        pass
        page.wait_for_timeout(1000)

    if guard_error:
        raise StudioError(guard_error[0], kind="UploadError")
    if captured.get("dry_run"):
        return {
            "dry_run": True,
            "video_id": None,
            "dry_run_report": captured.get("report") or {},
        }
    if captured.get("uncertain"):
        raise StudioError(
            "publish request failed; check the account before retrying.",
            kind="PublishUncertainError",
        )
    if not captured:
        raise StudioError(
            "publish: không nhận được phản hồi xác nhận từ TikTok Studio.",
            kind="PublishUncertainError",
        )

    http_status = captured.get("http_status")
    if http_status != 200:
        raise StudioError(
            f"publish: HTTP {http_status}",
            kind="PublishError",
            http_status=http_status,
        )
    if captured.get("non_json"):
        raise StudioError(
            "publish: TikTok returned a non-JSON response.",
            kind="PublishUncertainError",
        )

    data = captured.get("json") or {}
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
        "video_id": _extract_item_id(data, captured.get("req_video_id")),
        "report": captured.get("report") or {},
    }


def _raise_autotok_error(err: StudioError) -> None:
    from autotok.errors import (
        NotLoggedInError,
        PublishError,
        PublishUncertainError,
        SigningError,
        UploadError,
    )

    if err.kind == "NotLoggedInError":
        raise NotLoggedInError(str(err)) from None
    if err.kind == "PublishError":
        raise PublishError(
            str(err),
            status_code=err.status_code,
            status_msg=err.status_msg,
            response=err.response,
        ) from None
    if err.kind == "PublishUncertainError":
        raise PublishUncertainError(str(err)) from None
    if err.kind == "SigningError":
        raise SigningError(str(err)) from None
    raise UploadError(str(err)) from None


def upload_via_tiktok_studio(
    account: Account,
    video_path: Path,
    caption: str,
    *,
    visibility: str = "public",
    ai_label: bool = False,
    allow_comment: bool = True,
    allow_duet: bool = True,
    allow_stitch: bool = True,
    on_progress: ProgressCallback | None = None,
    upload_timeout_s: float = 300.0,
) -> str | None:
    """Du phong dang bang cookie cu (dung cho unit test / khi khong bat Host Bridge)."""
    from autotok import settings as autotok_settings
    from autotok.errors import (
        NotLoggedInError,
        PublishError,
        PublishUncertainError,
        SigningError,
        UploadError,
    )
    from playwright.sync_api import sync_playwright

    cookies = _account_cookies(account)
    if not any(c["name"] == "sessionid" for c in cookies):
        raise NotLoggedInError("session expired: account has no sessionid cookie")

    user_agent = account.user_agent or autotok_settings.DEFAULT_USER_AGENT
    proxy = _playwright_proxy(account.get_proxy())
    browser_path = os.getenv("AUTOTOK_BROWSER_PATH") or None

    if on_progress:
        on_progress("Đang khởi tạo phiên trình duyệt TikTok Studio...", 35)

    try:
        with sync_playwright() as pw:
            launch_kwargs: dict[str, Any] = {"headless": True, "timeout": 30_000}
            if proxy is not None:
                launch_kwargs["proxy"] = proxy
            if browser_path:
                launch_kwargs["executable_path"] = browser_path

            browser = pw.chromium.launch(**launch_kwargs)
            try:
                ctx = browser.new_context(
                    user_agent=user_agent,
                    viewport={"width": 1440, "height": 900},
                    locale="vi-VN",
                    timezone_id="Asia/Ho_Chi_Minh",
                )
                ctx.add_cookies(cookies)
                page = ctx.new_page()

                resp_pass = page.goto(
                    PASSPORT_INFO_URL, wait_until="domcontentloaded", timeout=25_000
                )
                if resp_pass is None or resp_pass.status >= 400:
                    raise UploadError("upload auth: không kết nối được máy chủ xác thực TikTok.")
                try:
                    pass_data = resp_pass.json()
                except Exception:
                    pass_data = {}
                if pass_data.get("message") != "success":
                    raise NotLoggedInError("session expired: TikTok rejected sessionid")

                page.goto(HOME_URL, wait_until="domcontentloaded", timeout=25_000)
                page.wait_for_timeout(1200)

                result = publish_on_studio_page(
                    page,
                    video_path,
                    caption,
                    visibility=visibility,
                    ai_label=ai_label,
                    allow_comment=allow_comment,
                    allow_duet=allow_duet,
                    allow_stitch=allow_stitch,
                    on_progress=on_progress,
                    upload_timeout_s=upload_timeout_s,
                    dry_run=False,
                )
                return result.get("video_id")
            finally:
                browser.close()
    except StudioError as err:
        _raise_autotok_error(err)
        return None
    except (NotLoggedInError, PublishError, PublishUncertainError, UploadError, SigningError):
        raise
    except Exception as exc:
        detail = str(exc).lower()
        if "timeout" in detail:
            raise UploadError("upload: quá thời gian chờ TikTok Studio xử lý video.") from None
        raise SigningError("browser: trình duyệt không hoàn tất phiên TikTok Studio.") from None
