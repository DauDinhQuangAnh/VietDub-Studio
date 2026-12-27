"""Điều khiển trang TikTok Studio cho Chrome Bridge và phiên cookie cũ."""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pipeline.infrastructure.tiktok_studio_caption import set_caption
from pipeline.infrastructure.tiktok_studio_caption import (
    tokenize_caption_line as tokenize_caption_line,
)
from pipeline.infrastructure.tiktok_studio_post import (
    POST_FETCH_TIMEOUT_MS,
    StudioError,
    StudioPost,
)

if TYPE_CHECKING:
    from autotok.accounts import Account
    from autotok.proxy import Proxy

ProgressCallback = Callable[[str, int], None]

STUDIO_UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload"
PASSPORT_INFO_URL = "https://www.tiktok.com/passport/web/account/info/?aid=1988"
HOME_URL = "https://www.tiktok.com/"

_OVERLAY_SELECTOR = "#react-joyride-portal"
_POST_BTN_SELECTOR = "button[data-e2e='post_video_button']"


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
    """Đóng hộp thoại hướng dẫn và giữ nguyên menu chọn quyền hiển thị."""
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
    """Chờ TikTok Studio cho phép bấm nút đăng sau khi tải video."""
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


def _wait_for_post(page: Any, post: StudioPost) -> None:
    """Xử lý hộp thoại trước khi gửi, sau đó chờ yêu cầu đăng hoàn tất."""
    for _ in range(35):
        if post.done or post.report is not None:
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

    if post.done or post.report is None:
        return

    # Yêu cầu đã gửi. Tiếp tục chạy vòng sự kiện Playwright, không bấm đăng lại.
    # Dành thêm 5 giây cho việc đọc JSON và trả phản hồi về trình duyệt.
    for _ in range(0, POST_FETCH_TIMEOUT_MS + 5_000, 250):
        if post.done:
            return
        page.wait_for_timeout(250)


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
    """Đăng video trên trang đã đăng nhập, hoặc kiểm tra yêu cầu trước khi xuất bản."""
    post = StudioPost(visibility, dry_run)
    page.route("**/project/post/**", post.handle)

    if on_progress:
        on_progress("Đang mở TikTok Studio và tải video lên...", 45)
    page.goto(STUDIO_UPLOAD_URL, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(3000)
    if "/login" in (page.url or ""):
        raise StudioError("session expired: redirected to TikTok login", kind="NotLoggedInError")

    try:
        post.webdriver_flag = page.evaluate("() => navigator.webdriver")
    except Exception:
        post.webdriver_flag = None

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
    set_caption(page, caption.strip()[:2200])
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

    _wait_for_post(page, post)
    return post.result()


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
    """Đăng bằng phiên cookie cũ khi không dùng Host Chrome Bridge."""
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
