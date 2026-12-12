"""API routes ket noi OAuth 2.0 TikTok va dang video da long tieng len TikTok."""

from __future__ import annotations

import threading
import urllib.parse
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from api.database import job_repo
from pipeline.application.job_logger import append_job_log
from pipeline.infrastructure.tiktok_publisher import (
    build_auth_url,
    disconnect_tiktok,
    exchange_code_for_token,
    fetch_publish_status,
    generate_tiktok_caption,
    get_connection_status,
    publish_video_to_tiktok,
)

router = APIRouter(prefix="/tiktok", tags=["tiktok"])

_PUBLISH_TASKS_LOCK = threading.Lock()
_PUBLISH_TASKS: dict[str, dict] = {}


class TikTokPublishIn(BaseModel):
    title: str = ""
    mode: str = "direct"  # "direct" | "inbox"
    privacy_level: str = "SELF_ONLY"
    convert_vertical: bool = False


def _find_job_dubbed_video(job_id: str) -> tuple[Path, str]:
    job = job_repo().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    out_dir = Path(job.output_dir)
    if not out_dir.exists():
        raise HTTPException(status_code=404, detail="Tác vụ chưa có thư mục đầu ra.")

    videos = sorted(
        [p for p in out_dir.glob("*.dubbed.mp4") if p.is_file()],
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if not videos:
        videos = sorted(
            [p for p in out_dir.glob("*.mp4") if p.is_file()],
            key=lambda p: p.stat().st_size,
            reverse=True,
        )
    if not videos:
        raise HTTPException(status_code=400, detail="Chưa có video MP4 kết quả để đăng lên TikTok.")
    return videos[0], Path(job.input_path).stem


def _read_job_subtitle_text(job_id: str) -> tuple[str, str]:
    job = job_repo().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    out_dir = Path(job.output_dir)
    stem = Path(job.input_path).stem
    for candidate in [out_dir / f"{stem}.vi.txt", out_dir / f"{stem}.txt"]:
        if candidate.exists():
            return candidate.read_text(encoding="utf-8"), stem
    return "", stem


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
def tiktok_generate_caption(job_id: str) -> dict:
    text, stem = _read_job_subtitle_text(job_id)
    caption = generate_tiktok_caption(text, fallback_title=stem)
    return {"caption": caption}


@router.post("/jobs/{job_id}/publish")
def tiktok_publish_job(
    job_id: str,
    body: TikTokPublishIn,
    sync: bool = Query(default=False),
) -> dict:
    video_path, stem = _find_job_dubbed_video(job_id)
    job = job_repo().get(job_id)
    job_dir = Path(job.output_dir).parent if job is not None else video_path.parent
    sub_text, _ = _read_job_subtitle_text(job_id)

    if sync:
        title = body.title.strip() or generate_tiktok_caption(sub_text, fallback_title=stem)
        try:
            return publish_video_to_tiktok(
                video_path=video_path,
                title=title,
                mode=body.mode,
                privacy_level=body.privacy_level,
                convert_vertical=body.convert_vertical,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    task_id = str(uuid.uuid4())
    state = {
        "task_id": task_id,
        "job_id": job_id,
        "status": "running",
        "progress": 5,
        "message": "Đã nhận yêu cầu — đang chuẩn bị đăng TikTok...",
        "publish_id": None,
        "mode": body.mode,
        "privacy_level": body.privacy_level,
        "error": None,
    }
    with _PUBLISH_TASKS_LOCK:
        _PUBLISH_TASKS[task_id] = state

    def _update(msg: str, pct: int, **extra: object) -> None:
        with _PUBLISH_TASKS_LOCK:
            _PUBLISH_TASKS[task_id].update({"message": msg, "progress": pct, **extra})
        append_job_log(
            job_dir,
            stage="tiktok",
            message=msg,
            level="error"
            if extra.get("status") == "failed"
            else ("success" if extra.get("status") == "done" else "info"),
        )

    def _worker() -> None:
        try:
            title = body.title.strip()
            if not title:
                _update("Đang dùng AI viết caption & hashtag TikTok...", 10)
                title = generate_tiktok_caption(sub_text, fallback_title=stem)
            result = publish_video_to_tiktok(
                video_path=video_path,
                title=title,
                mode=body.mode,
                privacy_level=body.privacy_level,
                convert_vertical=body.convert_vertical,
                on_progress=lambda m, p: _update(m, p),
            )
            _update(
                f"Đã đẩy lên TikTok thành công! (ID: {result['publish_id']})",
                100,
                status="done",
                publish_id=result["publish_id"],
                mode=result["mode"],
                privacy_level=result["privacy_level"],
            )
        except Exception as exc:
            _update(f"Đăng lên TikTok thất bại: {exc}", 100, status="failed", error=str(exc))

    threading.Thread(target=_worker, name=f"tiktok-pub-{task_id[:8]}", daemon=True).start()
    return dict(state)


@router.get("/tasks/{task_id}")
def tiktok_publish_task_status(task_id: str) -> dict:
    with _PUBLISH_TASKS_LOCK:
        task = _PUBLISH_TASKS.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình đăng TikTok.")
    return dict(task)


@router.get("/publish-status/{publish_id}")
def tiktok_publish_status(publish_id: str) -> dict:
    try:
        return fetch_publish_status(publish_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
