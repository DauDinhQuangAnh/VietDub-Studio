"""API routes ket noi OAuth 2.0 TikTok va dang video da long tieng len TikTok."""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from api.database import job_repo
from pipeline.application.job_versioning import resolve_version_paths
from pipeline.application.schedule_manager import create_schedule, list_schedules, run_due_schedules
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
