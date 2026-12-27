"""Host Chrome Bridge cuc bo (Windows 127.0.0.1:5175) cho VietDub Studio.

Muc dich:
- Dung chinh Google Chrome that cai tren Windows voi ho so persistent rieng
  (`storage/tiktok_web/chrome_profile/`).
- Khong bao gio copy/tiem `sessionid` tu trinh duyet khac -> giu nguyen cap khoa ECDSA
  `tt-ticket-guard` trong IndexedDB, dau van tay Windows/GPU/font that, mui gio
  `Asia/Ho_Chi_Minh`, ngon ngu `vi-VN`, khong co `HeadlessChrome`, `webdriver = false`.
- Nguoi dung chi quet ma QR 1 lan bang app TikTok dien thoai (dang nhap da thiet bi hop le).
- Chi lang nghe tren `127.0.0.1` va bat buoc xac thuc bang Bearer token ngau nhien luu trong
  `storage/tiktok_web/.bridge_token`. Khong ghi log cookie hay token.
"""

import contextlib
import hmac
import os
import secrets
import shutil
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

# Dam bao import duoc `pipeline.infrastructure.tiktok_studio_browser`
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.infrastructure.tiktok_studio_browser import (  # noqa: E402
    STUDIO_UPLOAD_URL,
    StudioError,
    publish_on_studio_page,
)

DEFAULT_PORT = 5175
DEFAULT_HOST = "127.0.0.1"
_CHROME_CANDIDATES = (
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
)


def _storage_root() -> Path:
    raw = os.environ.get("TIKTOK_BRIDGE_STORAGE_DIR", "").strip()
    if raw:
        return Path(raw).resolve()
    return (_REPO_ROOT / "storage").resolve()


def _web_root() -> Path:
    root = _storage_root() / "tiktok_web"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _profile_dir() -> Path:
    return _web_root() / "chrome_profile"


def _token_file() -> Path:
    return _web_root() / ".bridge_token"


def _ensure_token() -> str:
    path = _token_file()
    if path.is_file():
        existing = path.read_text(encoding="utf-8").strip()
        if len(existing) >= 32:
            return existing
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token, encoding="utf-8")
    return token


def _find_chrome_exe() -> Path | None:
    custom = os.environ.get("TIKTOK_BRIDGE_CHROME_PATH", "").strip()
    if custom and Path(custom).is_file():
        return Path(custom)
    for cand in _CHROME_CANDIDATES:
        if cand.is_file():
            return cand
    return None


def _launch_chrome(pw: Any, profile_dir: Path, *, visible: bool) -> Any:
    """Khoi chay Google Chrome that voi ho so persistent, khong co dau vet HeadlessChrome."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--window-size=1366,900",
    ]
    if not visible:
        # Day cua so ra ngoai man hinh thay vi headless de giu nguyen dau van tay GPU/Chrome that
        args.append("--window-position=-2400,-2400")
    launch_kwargs: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": False,
        "ignore_default_args": ["--enable-automation"],
        "args": args,
        "viewport": {"width": 1366, "height": 860},
        "locale": "vi-VN",
        "timezone_id": "Asia/Ho_Chi_Minh",
        "timeout": 45_000,
    }
    chrome_exe = _find_chrome_exe()
    if chrome_exe is not None:
        launch_kwargs["executable_path"] = str(chrome_exe)
    else:
        launch_kwargs["channel"] = "chrome"
    return pw.chromium.launch_persistent_context(**launch_kwargs)


def _resolve_video_path(rel_path: str) -> Path:
    """Giai quyet duong dan video tuong doi trong STORAGE_DIR, chan tuyet doi path traversal."""
    cleaned = rel_path.strip().replace("\\", "/")
    if not cleaned or cleaned.startswith("/") or ".." in Path(cleaned).parts:
        raise HTTPException(400, "Đường dẫn tệp video không hợp lệ.")
    base = _storage_root().resolve()
    candidate = (base / cleaned).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        raise HTTPException(403, "Đường dẫn video nằm ngoài thư mục lưu trữ cho phép.") from None
    if candidate.is_symlink() or not candidate.is_file() or candidate.suffix.lower() != ".mp4":
        raise HTTPException(404, "Không tìm thấy tệp MP4 hợp lệ trong thư mục dữ liệu thử nghiệm.")
    return candidate


def _extract_profile_handle(page: Any) -> str | None:
    """Thu doc ten kenh cong khai (neu hien thi tren TikTok Studio), tuyet doi khong doc cookie."""
    try:
        val = page.evaluate(
            """() => {
                const el = document.querySelector('[data-e2e="profile-icon"], [aria-label*="@"]');
                if (!el) return null;
                const txt = (el.getAttribute('aria-label') || el.textContent || '').trim();
                const m = txt.match(/@[A-Za-z0-9._-]+/);
                return m ? m[0].slice(1) : null;
            }"""
        )
        if isinstance(val, str) and val.strip():
            return val.strip()[:64]
    except Exception:
        pass
    return None


def _is_studio_logged_in(page: Any) -> bool:
    url = str(getattr(page, "url", "") or "")
    if "/login" in url:
        return False
    if "/tiktokstudio" not in url:
        return False
    try:
        return page.locator("input[type='file']").count() > 0
    except Exception:
        return False


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_name: str = "default"
    timeout_s: int = 180


class PublishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_rel_path: str
    caption: str
    visibility: Literal["public", "private"] = "private"
    ai_label: bool = False
    allow_comment: bool = True
    allow_duet: bool = True
    allow_stitch: bool = True
    upload_timeout_s: float = 420.0
    dry_run: bool = False


class BridgeRuntime:
    def __init__(self) -> None:
        self.token = _ensure_token()
        self.lock = threading.Lock()
        self.tasks_lock = threading.Lock()
        self.tasks: dict[str, dict[str, Any]] = {}

    def verify_auth(self, authorization: str | None) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Thiếu mã xác thực Host Chrome Bridge.")
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied, self.token):
            raise HTTPException(403, "Mã xác thực Host Chrome Bridge không khớp.")

    def set_task(self, task_id: str, **updates: Any) -> dict[str, Any]:
        with self.tasks_lock:
            row = self.tasks.setdefault(task_id, {"task_id": task_id})
            row.update(updates)
            return dict(row)

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self.tasks_lock:
            row = self.tasks.get(task_id)
            return dict(row) if row else None


runtime = BridgeRuntime()
app = FastAPI(title="VietDub TikTok Host Chrome Bridge")


@app.middleware("http")
async def _ensure_utf8_json(request: Request, call_next: Any) -> Response:
    response = await call_next(request)
    ctype = response.headers.get("content-type", "")
    if ctype.lower().startswith("application/json") and "charset=" not in ctype.lower():
        response.headers["content-type"] = "application/json; charset=utf-8"
    return response


@app.get("/health")
def health() -> dict[str, Any]:
    chrome = _find_chrome_exe()
    profile = _profile_dir()
    return {
        "status": "ok",
        "chrome_found": chrome is not None,
        "profile_exists": profile.is_dir(),
        "busy": runtime.lock.locked(),
    }


@app.post("/session/login")
def session_login(
    body: LoginIn,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    runtime.verify_auth(authorization)
    if not runtime.lock.acquire(blocking=False):
        raise HTTPException(409, "Chrome riêng đang bận xử lý một tác vụ TikTok khác.")
    timeout_s = max(30, min(int(body.timeout_s), 300))
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            ctx = _launch_chrome(pw, _profile_dir(), visible=True)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(STUDIO_UPLOAD_URL, wait_until="domcontentloaded", timeout=60_000)
                deadline = time.monotonic() + timeout_s
                logged_in = False
                while time.monotonic() < deadline:
                    if page.is_closed():
                        raise HTTPException(
                            400, "Bạn đã đóng cửa sổ Chrome trước khi hoàn tất đăng nhập TikTok."
                        )
                    if _is_studio_logged_in(page):
                        logged_in = True
                        break
                    page.wait_for_timeout(1000)
                if not logged_in:
                    raise HTTPException(
                        408,
                        "Hết thời gian chờ quét mã QR TikTok. Hãy bấm lại và quét mã trong 3 phút.",
                    )
                # Cho IndexedDB (tt-ticket-guard) & localStorage ghi on dinh truoc khi dong
                page.wait_for_timeout(2500)
                handle = _extract_profile_handle(page) or body.account_name.strip() or "default"
                return {
                    "connected": True,
                    "account_name": handle,
                    "auth_mode": "host_chrome",
                }
            finally:
                with contextlib.suppress(Exception):
                    ctx.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            500, "Không mở được Google Chrome riêng để đăng nhập TikTok. Kiểm tra Chrome trên máy."
        ) from None
    finally:
        runtime.lock.release()


@app.post("/session/check")
def session_check(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Kiem tra thu dong bang cach mo thang TikTok Studio Upload (KHONG goi /passport/)."""
    runtime.verify_auth(authorization)
    profile = _profile_dir()
    if not profile.is_dir():
        return {"connected": False, "reason": "no_profile"}
    if not runtime.lock.acquire(blocking=False):
        raise HTTPException(409, "Chrome riêng đang bận xử lý một tác vụ TikTok khác.")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            ctx = _launch_chrome(pw, profile, visible=False)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(STUDIO_UPLOAD_URL, wait_until="domcontentloaded", timeout=60_000)
                deadline = time.monotonic() + 20.0
                connected = False
                while time.monotonic() < deadline:
                    url = page.url or ""
                    if "/login" in url:
                        connected = False
                        break
                    if _is_studio_logged_in(page):
                        connected = True
                        break
                    page.wait_for_timeout(800)
                handle = _extract_profile_handle(page) if connected else None
                return {"connected": connected, "account_name": handle}
            finally:
                with contextlib.suppress(Exception):
                    ctx.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            500, "Không kiểm tra được phiên trong Chrome riêng."
        ) from None
    finally:
        runtime.lock.release()


@app.post("/session/disconnect")
def session_disconnect(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    runtime.verify_auth(authorization)
    if not runtime.lock.acquire(blocking=False):
        raise HTTPException(409, "Chrome riêng đang bận, chưa thể ngắt kết nối.")
    try:
        profile = _profile_dir()
        if profile.exists():
            for attempt in range(3):
                try:
                    shutil.rmtree(profile)
                    break
                except PermissionError:
                    if attempt == 2:
                        raise
                    time.sleep(0.5)
        return {"connected": False}
    except Exception:
        raise HTTPException(500, "Không xóa được thư mục hồ sơ Chrome riêng.") from None
    finally:
        runtime.lock.release()


@app.post("/publish")
def start_publish(
    body: PublishIn,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    runtime.verify_auth(authorization)
    video_path = _resolve_video_path(body.video_rel_path)
    profile = _profile_dir()
    if not profile.is_dir():
        raise HTTPException(
            400, "Chưa đăng nhập Chrome riêng. Vào Cài đặt và quét mã QR trước khi đăng."
        )
    if not runtime.lock.acquire(blocking=False):
        raise HTTPException(409, "Chrome riêng đang bận xử lý một lượt đăng khác.")

    task_id = uuid.uuid4().hex
    initial = runtime.set_task(
        task_id,
        status="running",
        progress=35,
        message="Đang mở Google Chrome riêng của bạn...",
        video_id=None,
        dry_run=body.dry_run,
        dry_run_report=None,
        error_kind=None,
        error_detail=None,
        http_status=None,
        status_code=None,
        status_msg="",
    )

    def _worker() -> None:
        started_at = time.monotonic()
        size_mb = round(video_path.stat().st_size / 1_048_576, 1)
        print(
            f"[tiktok-host-bridge] task={task_id[:8]} start "
            f"vis={body.visibility} dry_run={body.dry_run} size_mb={size_mb}",
            flush=True,
        )
        try:
            from playwright.sync_api import sync_playwright

            def _progress(msg: str, pct: int) -> None:
                runtime.set_task(task_id, status="running", message=msg, progress=pct)

            with sync_playwright() as pw:
                ctx = _launch_chrome(pw, profile, visible=False)
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    result = publish_on_studio_page(
                        page,
                        video_path,
                        body.caption,
                        visibility=body.visibility,
                        ai_label=body.ai_label,
                        allow_comment=body.allow_comment,
                        allow_duet=body.allow_duet,
                        allow_stitch=body.allow_stitch,
                        on_progress=_progress,
                        upload_timeout_s=body.upload_timeout_s,
                        dry_run=body.dry_run,
                    )
                finally:
                    with contextlib.suppress(Exception):
                        ctx.close()
            elapsed = round(time.monotonic() - started_at, 1)
            print(
                f"[tiktok-host-bridge] task={task_id[:8]} done "
                f"elapsed_s={elapsed} dry_run={result.get('dry_run')} "
                f"video_id={result.get('video_id')}",
                flush=True,
            )
            runtime.set_task(
                task_id,
                status="done",
                progress=100,
                message="Hoàn tất kiểm tra Dry-Run."
                if result.get("dry_run")
                else "TikTok đã nhận bài đăng.",
                video_id=result.get("video_id"),
                dry_run_report=result.get("dry_run_report") or result.get("report"),
            )
        except StudioError as err:
            elapsed = round(time.monotonic() - started_at, 1)
            print(
                f"[tiktok-host-bridge] task={task_id[:8]} studio_error "
                f"elapsed_s={elapsed} kind={err.kind} "
                f"http={err.status} code={err.status_code}",
                flush=True,
            )
            runtime.set_task(
                task_id,
                status="failed",
                error_kind=err.kind,
                error_detail=str(err),
                http_status=err.status,
                status_code=err.status_code,
                status_msg=err.status_msg,
                message=str(err),
            )
        except Exception as exc:
            elapsed = round(time.monotonic() - started_at, 1)
            tb = traceback.extract_tb(exc.__traceback__)
            loc = (
                f"{Path(tb[-1].filename).name}:{tb[-1].lineno} ({tb[-1].name})"
                if tb
                else "unknown"
            )
            first_line = str(exc).splitlines()[0][:200]
            print(
                f"[tiktok-host-bridge] task={task_id[:8]} elapsed_s={elapsed} "
                f"unexpected {type(exc).__name__} at {loc}: {first_line}",
                flush=True,
            )
            detail = str(exc).lower()
            kind = "UploadError" if "timeout" in detail else "SigningError"
            msg = (
                "upload: quá thời gian chờ TikTok Studio xử lý video."
                if kind == "UploadError"
                else "browser: trình duyệt Chrome riêng không hoàn tất phiên TikTok Studio."
            )
            runtime.set_task(
                task_id,
                status="failed",
                error_kind=kind,
                error_detail=msg,
                message=msg,
            )
        finally:
            runtime.lock.release()

    threading.Thread(target=_worker, daemon=True, name=f"tiktok-bridge-{task_id[:8]}").start()
    return initial


@app.get("/tasks")
def list_tasks(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
    runtime.verify_auth(authorization)
    with runtime.tasks_lock:
        rows = list(runtime.tasks.values())[-10:]
    return [
        {
            "task_id": r.get("task_id"),
            "status": r.get("status"),
            "progress": r.get("progress"),
            "message": r.get("message"),
            "video_id": r.get("video_id"),
            "dry_run": r.get("dry_run"),
            "error_kind": r.get("error_kind"),
            "http_status": r.get("http_status"),
            "status_code": r.get("status_code"),
        }
        for r in reversed(rows)
    ]


@app.get("/tasks/{task_id}")
def get_task(
    task_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    runtime.verify_auth(authorization)
    row = runtime.get_task(task_id)
    if row is None:
        raise HTTPException(404, "Không tìm thấy tiến trình trên Host Chrome Bridge.")
    return row


def main() -> None:
    import uvicorn

    port = int(os.environ.get("TIKTOK_BRIDGE_PORT", str(DEFAULT_PORT)))
    print(
        f"[tiktok-host-bridge] Lắng nghe cục bộ tại http://{DEFAULT_HOST}:{port} "
        f"(storage={_storage_root()})",
        flush=True,
    )
    uvicorn.run(app, host=DEFAULT_HOST, port=port, log_level="warning")


if __name__ == "__main__":
    main()
