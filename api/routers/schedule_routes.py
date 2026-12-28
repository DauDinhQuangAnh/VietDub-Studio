"""API routes quan ly lich dang video tu dong va chia video dai thanh nhieu phan."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from api.routers.tiktok_routes import TikTokPublishIn, selected_video
from pipeline.application.schedule_manager import (
    delete_schedule,
    list_schedules,
    run_due_schedules,
    schedule_video_parts,
)
from pipeline.domain.subtitle_types import SubtitleSegment
from worker.config import AppConfig

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleJobPartsIn(TikTokPublishIn):
    first_publish_at: str  # ISO datetime, e.g. "2026-12-12T23:00:00+07:00"
    num_parts: int = Field(default=1, ge=1, le=5)
    interval_minutes: float = Field(default=120.0, ge=1.0, le=10080.0)
    content_style: str = "general"  # "general" | "lifestyle" | "info" | "tech"


def _load_job_vi_segments(prefix: Path) -> list[SubtitleSegment]:
    for candidate in [Path(f"{prefix}.json")]:
        if candidate.exists():
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                items = raw["segments"] if isinstance(raw, dict) else raw
                return [
                    SubtitleSegment(
                        start=float(s["start"]),
                        end=float(s["end"]),
                        text=str(s["text"]),
                        speaker=s.get("speaker"),
                    )
                    for s in items
                ]
            except Exception:
                return []
    return []


@router.get("")
def get_schedules(job_id: str | None = Query(default=None)) -> list[dict]:
    items = list_schedules()
    if job_id:
        items = [it for it in items if it.get("job_id") == job_id]
    return items


@router.post("/job/{job_id}", deprecated=True)
def create_job_schedule(job_id: str, body: ScheduleJobPartsIn) -> dict:
    video_path, prefix = selected_video(job_id, body)
    stem = prefix.stem
    segments = _load_job_vi_segments(prefix)
    parts_dir = AppConfig.from_env().storage_dir / "schedules" / uuid.uuid4().hex
    try:
        created = schedule_video_parts(
            video_path=video_path,
            parts_out_dir=parts_dir,
            segments=segments,
            first_publish_at=body.first_publish_at,
            interval_minutes=body.interval_minutes,
            num_parts=body.num_parts,
            mode=body.mode,
            privacy_level=body.privacy_level,
            convert_vertical=body.convert_vertical,
            content_style=body.content_style,
            fallback_title=stem,
            job_id=job_id,
            version=body.version,
        )
        return {"created": created, "count": len(created)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/run-due")
def trigger_due_schedules(dry_run: bool = Query(default=False)) -> dict:
    if dry_run:
        return {
            "executed": [],
            "count": 0,
            "pending": sum(r["status"] == "pending" for r in list_schedules()),
        }
    executed = run_due_schedules()
    return {"executed": executed, "count": len(executed)}


@router.delete("/{schedule_id}")
def remove_schedule(schedule_id: str) -> dict:
    try:
        deleted = delete_schedule(schedule_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy lịch đăng.")
    return {"deleted": True}
