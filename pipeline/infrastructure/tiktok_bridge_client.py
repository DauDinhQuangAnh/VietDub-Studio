"""Giao tiếp HTTP với Host Chrome Bridge và theo dõi tác vụ đăng trên Windows."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pipeline.infrastructure.tiktok_diagnostics import BridgeError
from pipeline.infrastructure.tiktok_web_storage import BUSY, WebBusyError, storage_root

Progress = Callable[[str, int], None]
BRIDGE_OFFLINE = (
    "Host Chrome Bridge trên Windows chưa chạy. Hãy chạy .\\scripts\\bridge.ps1 rồi thử lại."
)
UNCERTAIN = "Chưa xác định bài đã đăng chưa. Hãy kiểm tra kênh TikTok trước khi thử lại."

_MAX_POLL_ERRORS = 6
_POLL_INTERVAL_S = 1.8
_RETRY_INTERVAL_S = 2.0
_PUBLISH_THRESHOLD = 85
_POLL_GRACE_S = 150.0


class HostChromeBridgeUploader:
    """Giao tiếp với Host Chrome Bridge cục bộ (Windows 127.0.0.1:5175)."""

    _supports_progress = True
    _supports_dry_run = True

    def __init__(self, root: Path, base_url: str, storage_dir: Path | None = None) -> None:
        self.root = root
        self.base_url = base_url.rstrip("/")
        self.storage_dir = storage_root(storage_dir)
        self.last_dry_run_report: dict[str, Any] | None = None

    def _token(self) -> str:
        token_path = self.root / ".bridge_token"
        if not token_path.is_file():
            raise ValueError(BRIDGE_OFFLINE)
        token = token_path.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError(BRIDGE_OFFLINE)
        return token

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float = 20.0,
        auth: bool = True,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self._token()}"
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                body = json.loads(exc.read().decode("utf-8"))
                if isinstance(body, dict) and isinstance(body.get("detail"), str):
                    detail = body["detail"]
            except Exception:
                pass
            if exc.code == 409:
                raise WebBusyError(detail or BUSY) from None
            if exc.code in (401, 403):
                raise ValueError(
                    "Không xác thực được Host Chrome Bridge. Hãy khởi động lại bridge.ps1."
                ) from None
            raise ValueError(detail or f"Host Chrome Bridge báo lỗi (HTTP {exc.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ValueError(BRIDGE_OFFLINE) from None

    def is_online(self) -> bool:
        try:
            data = self._request("GET", "/health", timeout=2.0, auth=False)
            return data.get("status") == "ok" and bool(data.get("chrome_found", True))
        except Exception:
            return False

    def save(self, name: str, token: str, dc: str, proxy: str) -> None:
        raise ValueError("Chế độ Chrome riêng dùng đăng nhập mã QR, không cần dán sessionid.")

    def open_login(self, account_name: str = "default", timeout_s: int = 180) -> dict[str, Any]:
        return self._request(
            "POST",
            "/session/login",
            {"account_name": account_name, "timeout_s": timeout_s},
            timeout=float(timeout_s + 25),
        )

    def check(self, name: str) -> bool:
        data = self._request("POST", "/session/check", {}, timeout=50.0)
        return bool(data.get("connected"))

    def disconnect(self) -> None:
        self._request("POST", "/session/disconnect", {}, timeout=15.0)

    def upload(
        self,
        name: str,
        video: Path,
        caption: str,
        *,
        on_progress: Progress | None = None,
        dry_run: bool = False,
        **options: Any,
    ) -> str | None:
        self.last_dry_run_report = None
        resolved = video.resolve()
        try:
            rel_path = resolved.relative_to(self.storage_dir).as_posix()
        except ValueError:
            raise ValueError("Tệp video nằm ngoài thư mục lưu trữ.") from None

        payload = {
            "video_rel_path": rel_path,
            "caption": caption,
            "visibility": options.get("visibility", "private"),
            "ai_label": bool(options.get("ai_label", False)),
            "allow_comment": bool(options.get("allow_comment", True)),
            "allow_duet": bool(options.get("allow_duet", True)),
            "allow_stitch": bool(options.get("allow_stitch", True)),
            "upload_timeout_s": float(options.get("upload_timeout_s", 420.0)),
            "dry_run": bool(dry_run),
        }
        started = self._request("POST", "/publish", payload, timeout=20.0)
        task_id = str(started.get("task_id") or "")
        if not task_id:
            raise BridgeError("PublishUncertainError", UNCERTAIN)

        return self._wait_for_task(task_id, float(payload["upload_timeout_s"]), on_progress)

    def _wait_for_task(
        self, task_id: str, upload_timeout_s: float, on_progress: Progress | None
    ) -> str | None:
        last_msg = ""
        last_pct = -1
        consecutive_poll_errors = 0
        deadline = time.monotonic() + upload_timeout_s + _POLL_GRACE_S
        while time.monotonic() < deadline:
            try:
                state = self._request("GET", f"/tasks/{task_id}", timeout=20.0)
                consecutive_poll_errors = 0
            except ValueError:
                consecutive_poll_errors += 1
                print(
                    "[tiktok-direct] bridge poll retry "
                    f"{consecutive_poll_errors}/{_MAX_POLL_ERRORS} "
                    f"(last_pct={last_pct})",
                    flush=True,
                )
                if consecutive_poll_errors >= _MAX_POLL_ERRORS:
                    if last_pct >= _PUBLISH_THRESHOLD:
                        raise BridgeError(
                            "PublishUncertainError",
                            "publish request failed; lost contact with Host Chrome Bridge.",
                        ) from None
                    raise BridgeError(
                        "UploadError",
                        "upload: network error contacting Host Chrome Bridge.",
                    ) from None
                time.sleep(_RETRY_INTERVAL_S)
                continue
            msg = str(state.get("message") or "")
            pct = int(state.get("progress") or 0)
            if on_progress and (msg != last_msg or pct != last_pct):
                on_progress(msg, pct)
                last_msg, last_pct = msg, pct
            status = state.get("status")
            if status == "done":
                report = state.get("dry_run_report")
                if isinstance(report, dict):
                    self.last_dry_run_report = report
                vid = state.get("video_id")
                return str(vid) if vid is not None else None
            if status == "failed":
                raise BridgeError(
                    str(state.get("error_kind") or "UploadError"),
                    str(state.get("error_detail") or state.get("message") or "upload failed"),
                    http_status=state.get("http_status"),
                    status_code=state.get("status_code"),
                    status_msg=str(state.get("status_msg") or ""),
                )
            time.sleep(_POLL_INTERVAL_S)
        raise BridgeError(
            "PublishUncertainError",
            "publish request failed; timed out waiting for Host Chrome Bridge.",
        )
