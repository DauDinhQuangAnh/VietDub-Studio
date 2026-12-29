"""API routes ket noi OAuth 2.0 TikTok va dang video da long tieng len TikTok."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from api.database import job_repo
from pipeline.application import tiktok_auto_publish as auto
from pipeline.application import tiktok_direct_tasks as direct_tasks
from pipeline.application.job_versioning import resolve_version_paths
from pipeline.application.schedule_manager import create_schedule, list_schedules, run_due_schedules
from pipeline.application.tiktok_caption_text import caption_text, job_credit
from pipeline.infrastructure import tiktok_web_uploader as web
from pipeline.infrastructure.tiktok_publisher import (
    build_auth_url,
    disconnect_tiktok,
    exchange_code_for_token,
    fetch_publish_status,
    generate_tiktok_caption,
    get_connection_status,
)
from pipeline.infrastructure.tiktok_safety import assess_tiktok_safety

router = APIRouter(prefix="/tiktok", tags=["tiktok"])


class VideoSelection(BaseModel):
    version: int
    filename: str


class CaptionGenerateIn(VideoSelection):
    credit: str = Field(default="", max_length=255)


class TikTokPublishIn(VideoSelection):
    title: str = ""
    mode: Literal["inbox"] = "inbox"
    privacy_level: Literal["SELF_ONLY"] = "SELF_ONLY"
    convert_vertical: bool = False


def selected_video(job_id: str, body: VideoSelection) -> tuple[Path, Path]:
    video, prefix, _ = _video_with_config(job_id, body)
    return video, prefix


def _video_with_config(job_id: str, body: VideoSelection) -> tuple[Path, Path, Path]:
    job = job_repo().get(job_id)
    if not job:
        raise HTTPException(404, "Không tìm thấy tác vụ.")
    output = Path(job.output_dir)
    try:
        _, root, folder, _ = resolve_version_paths(output.parent, output, body.version)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    video = next(
        (f for f in folder.glob("*.dubbed.mp4") if f.is_file() and f.name == body.filename), None
    )
    if video is None:
        raise HTTPException(404, "Không tìm thấy đúng video MP4 đã chọn.")
    return video, folder / video.name.removesuffix(".dubbed.mp4"), root


@router.get("/status")
def tiktok_status() -> dict:
    return get_connection_status()


@router.get("/auth-url")
def tiktok_auth_url() -> dict:
    try:
        return {"url": build_auth_url()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/callback")
def tiktok_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
) -> RedirectResponse:
    if error:
        msg = urllib.parse.quote(error_description or error)
        return RedirectResponse(url=f"/admin?tiktok_error={msg}")
    if not code or not state:
        msg = urllib.parse.quote("Thiếu mã xác thực code/state từ TikTok.")
        return RedirectResponse(url=f"/admin?tiktok_error={msg}")
    try:
        exchange_code_for_token(code=code, state=state)
        return RedirectResponse(url="/admin?tiktok=connected")
    except Exception as exc:
        msg = urllib.parse.quote(str(exc))
        return RedirectResponse(url=f"/admin?tiktok_error={msg}")


@router.post("/disconnect")
def tiktok_disconnect() -> dict:
    disconnect_tiktok()
    return {"connected": False}


@router.post("/jobs/{job_id}/caption")
def tiktok_generate_caption(job_id: str, body: CaptionGenerateIn):
    video, prefix, config_root = _video_with_config(job_id, body)
    text = caption_text(prefix, job_dir=video.parent.parent)
    caption = generate_tiktok_caption(
        text, fallback_title=prefix.stem, credit=body.credit.strip() or job_credit(config_root)
    )
    safety = assess_tiktok_safety(caption=caption, title=prefix.stem, transcript=text)
    return {"caption": caption, "safety": safety}


def task_view(row):
    labels = {
        "pending": "Đang chờ gửi",
        "running": "Đang gửi",
        "processing": "TikTok đang xử lý",
        "unknown": "Đang chờ đối soát",
        "failed": "Gửi thất bại",
        "done": "Đã gửi vào hộp thư",
    }
    status = row["status"]
    return {
        "task_id": row["id"],
        "status": status,
        "publish_id": row.get("publish_id"),
        "mode": row["mode"],
        "privacy_level": row["privacy_level"],
        "error": row.get("error"),
        "progress": 100 if status == "done" else 80 if row.get("publish_id") else 5,
        "message": row.get("error") or labels[status],
    }


@router.post("/jobs/{job_id}/publish")
def tiktok_publish_job(
    job_id: str,
    body: TikTokPublishIn,
    background: BackgroundTasks,
    sync: bool = Query(default=False),
):
    video, prefix, config_root = _video_with_config(job_id, body)
    title = body.title.strip() or generate_tiktok_caption(
        caption_text(prefix, job_dir=video.parent.parent),
        fallback_title=prefix.stem,
        credit=job_credit(config_root),
    )
    row = create_schedule(
        video,
        datetime.now(UTC),
        caption=title,
        job_id=job_id,
        version=body.version,
        kind="manual",
        convert_vertical=body.convert_vertical,
    )
    if sync:
        run_due_schedules(only_id=row["id"])
        return tiktok_publish_task_status(row["id"])
    background.add_task(run_due_schedules, only_id=row["id"])
    return task_view(row)


@router.get("/tasks/{task_id}")
def tiktok_publish_task_status(task_id: str):
    for row in list_schedules():
        if row["id"] == task_id:
            return task_view(row)
    raise HTTPException(404, "Không tìm thấy tiến trình đăng.")


@router.get("/publish-status/{publish_id}")
def tiktok_publish_status(publish_id: str) -> dict:
    try:
        return fetch_publish_status(publish_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class TikTokWebSessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sessionid: SecretStr
    datacenter: str = ""
    account_name: str = "default"
    proxy: SecretStr = SecretStr("")


class TikTokWebLoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_name: str = "default"
    timeout_s: int = 180


class TikTokDirectPublishIn(VideoSelection):
    model_config = ConfigDict(extra="forbid")
    title: str = ""
    credit: str = Field(default="", max_length=255)
    visibility: Literal["public", "private"] = "public"
    session_updated_at: str | None = None
    ai_label: bool = False
    allow_comment: bool = True
    allow_duet: bool = True
    allow_stitch: bool = True
    convert_vertical: bool = True


_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
_LOCAL_ORIGINS = frozenset(
    {
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:5174",
        "http://localhost:5174",
    }
)


def _is_local_request(request: Request) -> bool:
    origin = request.headers.get("origin")
    return request.url.hostname in _LOCAL_HOSTS and (not origin or origin in _LOCAL_ORIGINS)


def _is_allowed_read_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin or origin in _LOCAL_ORIGINS:
        return True
    origin_host = urllib.parse.urlparse(origin).hostname
    return bool(origin_host and origin_host == request.url.hostname)


class _LocalRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def local(request: Request) -> Response:
            if not _is_local_request(request):
                raise HTTPException(403, "Chỉ dùng tính năng này trong Studio trên máy.")
            try:
                return await handle(request)
            except RequestValidationError:
                # FastAPI mặc định có thể trả nguyên giá trị input trong lỗi 422.
                if request.url.path.endswith("/web-session/import"):
                    raise HTTPException(400, "Thông tin phiên TikTok không hợp lệ.") from None
                if "/auto-publish/" in request.url.path:
                    raise HTTPException(422, "Dữ liệu hàng đợi không hợp lệ.") from None
                raise
            except auto.Conflict as exc:
                raise HTTPException(409, str(exc)) from None
            except web.WebBusyError:
                raise HTTPException(409, web.BUSY) from None
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            except OSError:
                raise HTTPException(500, "Không truy cập được dữ liệu TikTok trên máy.") from None

        return local


direct = APIRouter(route_class=_LocalRoute)


@direct.get("/web-session/status")
def web_status() -> dict[str, Any]:
    return web.get_web_session_status()


@direct.post("/web-session/import")
def web_import(body: TikTokWebSessionIn) -> dict[str, Any]:
    return web.import_web_session(
        body.sessionid.get_secret_value(),
        body.datacenter,
        body.account_name,
        body.proxy.get_secret_value(),
    )


@direct.post("/web-session/open-login")
def web_open_login(body: TikTokWebLoginIn | None = None) -> dict[str, Any]:
    req = body or TikTokWebLoginIn()
    return web.open_web_session_login(
        account_name=req.account_name,
        timeout_s=req.timeout_s,
    )


@direct.post("/web-session/check")
def web_check() -> dict[str, Any]:
    return web.check_web_session()


@direct.post("/web-session/disconnect")
def web_disconnect() -> dict[str, Any]:
    return web.clear_web_session()


@direct.post("/jobs/{job_id}/publish-direct")
def publish_direct(
    job_id: str,
    body: TikTokDirectPublishIn,
    background: BackgroundTasks,
    sync: bool = Query(default=False),
    dry_run: bool = Query(default=False),
) -> dict[str, Any]:
    video, prefix, config_root = _video_with_config(job_id, body)
    if video.is_symlink() or body.version < 1:
        raise HTTPException(404, "Không tìm thấy đúng phiên bản video.")

    def caption() -> str:
        if body.title.strip():
            return body.title.strip()
        try:
            return generate_tiktok_caption(
                caption_text(prefix, job_dir=video.parent.parent),
                fallback_title=prefix.stem,
                credit=body.credit.strip() or job_credit(config_root),
            )
        except Exception:
            raise ValueError("Không tạo được mô tả. Hãy nhập nội dung và thử lại.") from None

    options = body.model_dump(
        exclude={"version", "filename", "title", "credit", "session_updated_at"}
    )
    if dry_run:
        options["dry_run"] = True

    task, run = direct_tasks.prepare(
        job_id,
        body.version,
        video,
        caption,
        options,
        expected_session=body.session_updated_at,
    )
    if sync:
        return run()
    background.add_task(run)
    return task


@direct.get("/direct-tasks/{task_id}")
def direct_task_status(task_id: str) -> dict[str, Any]:
    for row in direct_tasks.history():
        if row["task_id"] == task_id:
            return row
    raise HTTPException(404, "Không tìm thấy lượt đăng này.")


@direct.get("/jobs/{job_id}/direct-tasks")
def direct_history(job_id: str) -> list[dict[str, Any]]:
    return [row for row in direct_tasks.history() if row["job_id"] == job_id]


class EnqueueIn(auto.Model):
    items: list[auto.Selection] = Field(min_length=1)
    config: auto.Config | None = None


class ReorderIn(auto.Model):
    item_ids: list[str]


class RetryIn(auto.Model):
    caption: str | None = Field(None, max_length=2200)


def _auto_queue_snapshot(*, can_manage: bool = True) -> dict[str, Any]:
    data = auto.view(auto.load(), job_repo().get)
    data["can_manage"] = can_manage
    return data


@router.get("/auto-publish/queue")
def auto_queue(request: Request) -> dict[str, Any]:
    if not _is_allowed_read_origin(request):
        raise HTTPException(403, "Không cho phép truy cập từ nguồn khác.")
    try:
        return _auto_queue_snapshot(can_manage=_is_local_request(request))
    except OSError:
        raise HTTPException(500, "Không truy cập được dữ liệu TikTok trên máy.") from None


@direct.post("/auto-publish/queue")
def add_auto_items(body: EnqueueIn) -> dict[str, Any]:
    with auto.edit() as queue:
        if body.config:
            queue.configure(body.config)
        try:
            auto.enqueue(queue, body.items, job_repo().get)
        except LookupError:
            raise HTTPException(404, "Không tìm thấy tác vụ.") from None
    return _auto_queue_snapshot()


@direct.patch("/auto-publish/config")
def configure_auto(body: auto.Config) -> dict[str, Any]:
    with auto.edit() as queue:
        queue.configure(body)
    return _auto_queue_snapshot()


@direct.post("/auto-publish/pause")
def pause_auto() -> dict[str, Any]:
    with auto.edit() as queue:
        queue.pause("Bạn đã tạm dừng hàng đợi.")
    return _auto_queue_snapshot()


@direct.post("/auto-publish/resume")
def resume_auto() -> dict[str, Any]:
    with auto.edit() as queue:
        queue.resume()
    return _auto_queue_snapshot()


@direct.post("/auto-publish/reorder")
def reorder_auto(body: ReorderIn) -> dict[str, Any]:
    with auto.edit() as queue:
        queue.reorder(body.item_ids)
    return _auto_queue_snapshot()


@direct.post("/auto-publish/clear-finished")
def clear_auto() -> dict[str, Any]:
    with auto.edit() as queue:
        queue.items = queue.open_items()
    return _auto_queue_snapshot()


def _change_auto_item(item_id: str, action: str, caption: str | None = None) -> dict[str, Any]:
    with auto.edit() as queue:
        try:
            queue.change(item_id, action, caption)
        except LookupError:
            raise HTTPException(404, "Không tìm thấy mục trong hàng đợi.") from None
    return _auto_queue_snapshot()


@direct.post("/auto-publish/items/{item_id}/retry")
def retry_auto(item_id: str, body: RetryIn | None = None) -> dict:
    return _change_auto_item(item_id, "retry", body.caption if body else None)


@direct.post("/auto-publish/items/{item_id}/skip")
def skip_auto(item_id: str) -> dict:
    return _change_auto_item(item_id, "skip")


@direct.post("/auto-publish/items/{item_id}/mark-done")
def confirm_auto(item_id: str) -> dict:
    return _change_auto_item(item_id, "mark-done")


@direct.delete("/auto-publish/items/{item_id}")
def delete_auto(item_id: str) -> dict:
    return _change_auto_item(item_id, "delete")


router.include_router(direct)
