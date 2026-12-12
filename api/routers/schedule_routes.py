"""API routes quan ly lich dang video tu dong va chia video dai thanh nhieu phan."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.database import job_repo
from api.routers.tiktok_routes import _find_job_dubbed_video
from pipeline.application.schedule_manager import (
    delete_schedule,
    list_schedules,
    run_due_schedules,
    schedule_video_parts,
)
from pipeline.domain.subtitle_types import SubtitleSegment

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleJobPartsIn(BaseModel):
    first_publish_at: str  # ISO datetime, e.g. "2026-12-12T23:00:00+07:00"
    num_parts: int = Field(default=1, ge=1, le=5)
    interval_minutes: float = Field(default=120.0, ge=1.0, le=10080.0)
    mode: str = "inbox"  # "inbox" | "direct"
    privacy_level: str = "SELF_ONLY"
    convert_vertical: bool = True
    content_style: str = "general"  # "general" | "lifestyle" | "info" | "tech"


def _load_job_vi_segments(job_id: str) -> list[SubtitleSegment]:
    job = job_repo().get(job_id)
    if job is None:
        return []
    out_dir = Path(job.output_dir)
    stem = Path(job.input_path).stem
    for candidate in [out_dir / f"{stem}.vi.json", out_dir / f"{stem}.json"]:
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


@router.post("/job/{job_id}")
def create_job_schedule(job_id: str, body: ScheduleJobPartsIn) -> dict:
    video_path, stem = _find_job_dubbed_video(job_id)
    segments = _load_job_vi_segments(job_id)
    parts_dir = video_path.parent / "scheduled_parts"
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
        )
        return {"created": created, "count": len(created)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/run-due")
def trigger_due_schedules(dry_run: bool = Query(default=False)) -> dict:
    executed = run_due_schedules(dry_run=dry_run)
    return {"executed": executed, "count": len(executed)}


@router.delete("/{schedule_id}")
def remove_schedule(schedule_id: str) -> dict:
    if not delete_schedule(schedule_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy lịch đăng.")
    return {"deleted": True}
