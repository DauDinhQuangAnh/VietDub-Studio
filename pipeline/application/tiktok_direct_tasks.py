"""Nhật ký đăng ngay, độc lập với lịch đăng OAuth."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from time import monotonic
from typing import Any

from pipeline.infrastructure import tiktok_web_uploader as web
from pipeline.infrastructure.tiktok_diagnostics import DirectUploadError

Task = dict[str, Any]


def _rows() -> list[Task]:
    return web.read_json(web.web_root() / "direct_tasks.json", [])


def _save(rows: list[Task]) -> None:
    web.write_json(web.web_root() / "direct_tasks.json", rows[:50])


def history() -> list[Task]:
    rows = _rows()
    if rows and rows[0]["status"] in ("pending", "running"):
        # Sau khi API khởi động lại, không phát lại yêu cầu có kết quả chưa rõ.
        try:
            with web.exclusive(web.web_root(), queue=True):
                rows = _rows()
                if rows and rows[0]["status"] in ("pending", "running"):
                    rows[0].update(
                        status="failed",
                        finished_at=web.now(),
                        message=web.UNCERTAIN,
                        error=web.UNCERTAIN,
                    )
                    _save(rows)
        except web.WebBusyError:
            pass
    return rows


def prepare(
    job_id: str,
    version: int,
    video: Path,
    caption: Callable[[], str],
    options: dict[str, Any],
    *,
    expected_session: str | None = None,
    on_reserved: Callable[[str], None] | None = None,
) -> tuple[Task, Callable[[], Task]]:
    """Đặt chỗ trước khi FastAPI trả về, giữ khóa đến khi hoàn tất cả luồng nền."""
    history()
    with ExitStack() as stack:
        stack.enter_context(web.exclusive(web.web_root(), queue=True))
        session = web.get_web_session_status()
        if not session["connected"]:
            raise ValueError(web.NO_SESSION)
        if expected_session and session["updated_at"] != expected_session:
            raise ValueError("Phiên TikTok đã thay đổi. Hãy kiểm tra tài khoản trước khi đăng.")
        if not session["available"]:
            raise ValueError(web.UNAVAILABLE)
        rows = _rows()
        row = {
            "task_id": uuid.uuid4().hex,
            "job_id": job_id,
            "version": version,
            "filename": video.name,
            "status": "pending",
            "progress": 5,
            "message": "Đang chuẩn bị đăng lên TikTok...",
            "visibility": options["visibility"],
            "created_at": web.now(),
            "finished_at": None,
            "video_id": None,
            "error": None,
            "provider": session.get("provider", "autotok"),
            "account_name": session["account_name"],
        }
        rows.insert(0, row)
        initial = row.copy()
        original = video.stat()
        if on_reserved:
            on_reserved(row["task_id"])
        _save(rows)
        lease = stack.pop_all()

    def progress(message: str, percent: int) -> None:
        row.update(status="running", message=message, progress=percent)
        _save(rows)

    def run() -> Task:
        with lease:
            started = monotonic()
            try:
                progress("Đang chuẩn bị mô tả video...", 10)
                text = caption()
                current = video.stat()
                if (current.st_ino, current.st_size, current.st_mtime_ns) != (
                    original.st_ino,
                    original.st_size,
                    original.st_mtime_ns,
                ):
                    raise ValueError("Video đã thay đổi. Hãy chọn lại đúng phiên bản.")
                result = web.publish_video_direct_web(
                    video,
                    text,
                    on_progress=progress,
                    expected_session=session["updated_at"],
                    **options,
                )
                row.update(result)
                row.update(
                    status="done",
                    progress=100,
                    message="Hoàn tất kiểm tra Dry-Run (chưa gửi lên TikTok)."
                    if result.get("dry_run")
                    else "TikTok đã nhận bài đăng.",
                )
            except DirectUploadError as exc:
                row.update(
                    status="failed", message=str(exc), error=str(exc), diagnostic=exc.diagnostic
                )
                print(
                    "[tiktok-direct] "
                    + json.dumps(
                        {
                            "task_id": row["task_id"],
                            "elapsed_s": round(monotonic() - started, 2),
                            **exc.diagnostic,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
            except (ValueError, web.WebBusyError) as exc:
                row.update(status="failed", message=str(exc), error=str(exc))
            except Exception:
                row.update(status="failed", message=web.UNCERTAIN, error=web.UNCERTAIN)
            row.update(finished_at=web.now())
            _save(rows)
            return row

    return initial, run
