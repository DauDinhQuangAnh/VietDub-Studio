"""API routes ket noi OAuth 2.0 TikTok va dang video da long tieng len TikTok."""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, SecretStr

from api.database import job_repo
from pipeline.application import tiktok_direct_tasks as direct_tasks
from pipeline.application.job_versioning import resolve_version_paths
from pipeline.application.schedule_manager import create_schedule, list_schedules, run_due_schedules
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


class TikTokPublishIn(VideoSelection):
    title: str = ""
    mode: Literal["inbox"] = "inbox"
    privacy_level: Literal["SELF_ONLY"] = "SELF_ONLY"
    convert_vertical: bool = False


def selected_video(job_id: str, body: VideoSelection) -> tuple[Path, Path]:
    job = job_repo().get(job_id)
    if not job:
        raise HTTPException(404, "Không tìm thấy tác vụ.")
    output = Path(job.output_dir)
    try:
        _, _, folder, _ = resolve_version_paths(output.parent, output, body.version)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    video = next(
        (f for f in folder.glob("*.dubbed.mp4") if f.is_file() and f.name == body.filename), None
    )
    if video is None:
        raise HTTPException(404, "Không tìm thấy đúng video MP4 đã chọn.")
    return video, folder / video.name.removesuffix(".dubbed.mp4")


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


def _extract_segments_text(rows: object) -> str:
    if not isinstance(rows, list):
        return ""
    lines = [
        str(row.get("text") or "").strip()
        for row in rows
        if isinstance(row, dict) and str(row.get("text") or "").strip()
    ]
    return "\n".join(lines)


def caption_text(prefix: Path, job_dir: Path | None = None) -> str:
    """Doc noi dung ban dich tieng Viet cho AI viet caption TikTok.

    Uu tien `{prefix}.txt`, sau do `{prefix}.json`, va cuoi cung lay `translated.json`
    moi nhat trong `stage_cache/` (van hoat dong ngay ca khi `burn_in=False` khong xuat
    tep phu de ra thu muc output).
    """
    txt_path = Path(f"{prefix}.txt")
    if txt_path.is_file():
        return txt_path.read_text(encoding="utf-8", errors="ignore")

    json_path = Path(f"{prefix}.json")
    if json_path.is_file():
        try:
            text = _extract_segments_text(json.loads(json_path.read_text(encoding="utf-8")))
            if text:
                return text
        except (OSError, ValueError):
            pass

    resolved_job_dir = job_dir or Path(prefix).parent.parent
    cache_root = resolved_job_dir / "stage_cache"
    if cache_root.is_dir():
        candidates = sorted(
            cache_root.glob("*/translated.json"),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
        for cand in candidates:
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
                text = _extract_segments_text(doc.get("data") if isinstance(doc, dict) else doc)
                if text:
                    return text
            except (OSError, ValueError):
                continue
    return ""


@router.post("/jobs/{job_id}/caption")
def tiktok_generate_caption(job_id: str, body: VideoSelection):
    video, prefix = selected_video(job_id, body)
    text = caption_text(prefix, job_dir=video.parent.parent)
    caption = generate_tiktok_caption(text, fallback_title=prefix.stem)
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
    video, prefix = selected_video(job_id, body)
    title = body.title.strip() or generate_tiktok_caption(
        caption_text(prefix, job_dir=video.parent.parent), fallback_title=prefix.stem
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
    visibility: Literal["public", "private"] = "public"
    session_updated_at: str | None = None
    ai_label: bool = False
    allow_comment: bool = True
    allow_duet: bool = True
    allow_stitch: bool = True
    convert_vertical: bool = True


class _LocalRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def local(request: Request) -> Response:
            origin = request.headers.get("origin")
            if request.url.hostname not in {"127.0.0.1", "localhost", "::1", "testserver"} or (
                origin
                and origin
                not in {
                    "http://127.0.0.1:5173",
                    "http://localhost:5173",
                    "http://127.0.0.1:5174",
                    "http://localhost:5174",
                }
            ):
                raise HTTPException(403, "Chỉ dùng tính năng này trong Studio trên máy.")
            try:
                return await handle(request)
            except RequestValidationError:
                # FastAPI mặc định có thể trả nguyên giá trị input trong lỗi 422.
                if request.url.path.endswith("/web-session/import"):
                    raise HTTPException(400, "Thông tin phiên TikTok không hợp lệ.") from None
                raise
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
    video, prefix = selected_video(job_id, body)
    if video.is_symlink() or body.version < 1:
        raise HTTPException(404, "Không tìm thấy đúng phiên bản video.")

    def caption() -> str:
        if body.title.strip():
            return body.title.strip()
        try:
            return generate_tiktok_caption(
                caption_text(prefix, job_dir=video.parent.parent), fallback_title=prefix.stem
            )
        except Exception:
            raise ValueError("Không tạo được mô tả. Hãy nhập nội dung và thử lại.") from None

    options = body.model_dump(exclude={"version", "filename", "title", "session_updated_at"})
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


router.include_router(direct)
