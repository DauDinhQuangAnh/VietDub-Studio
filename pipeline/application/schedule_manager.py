"""Bo quan ly lich dang video tu dong (Persistent Schedule Queue) cho VietDub Studio.

Ho tro:
- Len lich dang 1 video hoac tu dong chia video dai thanh nhieu phan (vd. 10p -> 2 phan x 5p)
  va rai deu thoi gian dang cach nhau N phut/gio/ngay.
- Luu ben vung vao `storage/schedule_queue.json` (an toan da luong, khong mat khi restart).
- Chay tu dong moi 15 giay trong background scheduler hoac goi truc tiep `run_due_schedules()`.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.tiktok_publisher import (
    fetch_publish_status,
    generate_tiktok_caption,
    publish_video_to_tiktok,
)
from pipeline.infrastructure.video_splitter import split_video_into_parts

_LOCK = threading.Lock()


def default_schedule_file() -> Path:
    storage_dir = Path(os.environ.get("STORAGE_DIR", "storage"))
    return storage_dir / "schedule_queue.json"


def _now_local() -> datetime:
    return datetime.now().astimezone()


def parse_iso_datetime(value: str) -> datetime:
    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_now_local().tzinfo)
    return dt


def _load_items(queue_file: Path) -> list[dict[str, Any]]:
    if not queue_file.exists():
        return []
    try:
        data = json.loads(queue_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_items(queue_file: Path, items: list[dict[str, Any]]) -> None:
    queue_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = queue_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(queue_file)


def list_schedules(queue_file: Path | None = None) -> list[dict[str, Any]]:
    qf = queue_file or default_schedule_file()
    with _LOCK:
        items = _load_items(qf)
    return sorted(items, key=lambda it: it.get("scheduled_at", ""))


def create_schedule(
    video_path: Path,
    scheduled_at: str | datetime,
    caption: str = "",
    mode: str = "inbox",
    privacy_level: str = "SELF_ONLY",
    convert_vertical: bool = True,
    part_label: str = "",
    job_id: str | None = None,
    content_style: str = "general",
    queue_file: Path | None = None,
) -> dict[str, Any]:
    qf = queue_file or default_schedule_file()
    dt = parse_iso_datetime(scheduled_at) if isinstance(scheduled_at, str) else scheduled_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_now_local().tzinfo)

    item: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "job_id": job_id,
        "video_path": str(video_path),
        "caption": caption.strip(),
        "part_label": part_label.strip(),
        "content_style": content_style,
        "mode": mode if mode in ("direct", "inbox") else "inbox",
        "privacy_level": privacy_level,
        "convert_vertical": bool(convert_vertical),
        "scheduled_at": dt.isoformat(timespec="seconds"),
        "created_at": _now_local().isoformat(timespec="seconds"),
        "status": "pending",
        "executed_at": None,
        "lag_seconds": None,
        "publish_id": None,
        "tiktok_status": None,
        "error": None,
    }
    with _LOCK:
        items = _load_items(qf)
        items.append(item)
        _save_items(qf, items)
    return item


def delete_schedule(schedule_id: str, queue_file: Path | None = None) -> bool:
    qf = queue_file or default_schedule_file()
    with _LOCK:
        items = _load_items(qf)
        new_items = [it for it in items if it.get("id") != schedule_id]
        if len(new_items) == len(items):
            return False
        _save_items(qf, new_items)
        return True


def schedule_video_parts(
    video_path: Path,
    parts_out_dir: Path,
    segments: list[SubtitleSegment] | None,
    first_publish_at: str | datetime,
    interval_minutes: float = 60.0,
    num_parts: int | None = 2,
    max_part_seconds: float | None = None,
    mode: str = "inbox",
    privacy_level: str = "SELF_ONLY",
    convert_vertical: bool = True,
    content_style: str = "general",
    fallback_title: str = "",
    job_id: str | None = None,
    queue_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Chia video dai thanh nhieu phan tai dung ranh gioi cau, sinh caption AI
    rieng cho tung phan ([Phần 1/N], [Phần 2/N]...) va dua vao lich dang tu dong.
    """
    first_dt = (
        parse_iso_datetime(first_publish_at)
        if isinstance(first_publish_at, str)
        else first_publish_at
    )
    if first_dt.tzinfo is None:
        first_dt = first_dt.replace(tzinfo=_now_local().tzinfo)

    parts = split_video_into_parts(
        video_path=video_path,
        out_dir=parts_out_dir,
        segments=segments,
        num_parts=num_parts,
        max_part_seconds=max_part_seconds,
    )

    created: list[dict[str, Any]] = []
    for idx, part in enumerate(parts):
        sub_text = (
            part.subtitle_txt_path.read_text(encoding="utf-8")
            if part.subtitle_txt_path and part.subtitle_txt_path.exists()
            else ""
        )
        caption = generate_tiktok_caption(
            subtitle_text=sub_text,
            fallback_title=fallback_title or video_path.stem,
            content_style=content_style,
            part_label=part.label if part.total_parts > 1 else "",
        )
        slot_dt = first_dt + timedelta(minutes=interval_minutes * idx)
        item = create_schedule(
            video_path=part.video_path,
            scheduled_at=slot_dt,
            caption=caption,
            mode=mode,
            privacy_level=privacy_level,
            convert_vertical=convert_vertical,
            part_label=part.label if part.total_parts > 1 else "",
            job_id=job_id,
            content_style=content_style,
            queue_file=queue_file,
        )
        created.append(item)
    return created


def run_due_schedules(
    now: datetime | None = None,
    dry_run: bool = False,
    queue_file: Path | None = None,
    poll_status: bool = True,
) -> list[dict[str, Any]]:
    """Kiem tra va thuc thi tat ca tac vu da den gio (`scheduled_at <= now`).
    Tra ve danh sach cac muc vua duoc thuc thi trong luot nay.
    """
    qf = queue_file or default_schedule_file()
    current = now or _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)

    due_ids: list[str] = []
    with _LOCK:
        items = _load_items(qf)
        for it in items:
            if it.get("status") != "pending":
                continue
            sched_dt = parse_iso_datetime(it["scheduled_at"])
            if sched_dt <= current:
                it["status"] = "running"
                due_ids.append(it["id"])
        if due_ids:
            _save_items(qf, items)

    executed: list[dict[str, Any]] = []
    for sched_id in due_ids:
        with _LOCK:
            items = _load_items(qf)
            target = next((it for it in items if it.get("id") == sched_id), None)
        if target is None:
            continue

        exec_dt = _now_local() if now is None else current
        sched_dt = parse_iso_datetime(target["scheduled_at"])
        lag_sec = round((exec_dt - sched_dt).total_seconds(), 2)

        try:
            video_p = Path(target["video_path"])
            if dry_run:
                if not video_p.exists():
                    raise FileNotFoundError(f"Không tìm thấy video: {video_p}")
                res = {
                    "publish_id": f"dry_run_{sched_id[:8]}",
                    "mode": target["mode"],
                    "privacy_level": target["privacy_level"],
                }
                tk_status = "DRY_RUN_OK"
            else:
                res = publish_video_to_tiktok(
                    video_path=video_p,
                    title=target.get("caption") or video_p.stem,
                    mode=target.get("mode", "inbox"),
                    privacy_level=target.get("privacy_level", "SELF_ONLY"),
                    convert_vertical=bool(target.get("convert_vertical", True)),
                )
                tk_status = "UPLOADED"
                if poll_status and res.get("publish_id"):
                    try:
                        st = fetch_publish_status(res["publish_id"])
                        tk_status = str(st.get("status") or tk_status)
                    except Exception:
                        pass

            update_fields = {
                "status": "done",
                "executed_at": exec_dt.isoformat(timespec="seconds"),
                "lag_seconds": lag_sec,
                "publish_id": res.get("publish_id"),
                "tiktok_status": tk_status,
                "error": None,
            }
        except Exception as exc:
            update_fields = {
                "status": "failed",
                "executed_at": exec_dt.isoformat(timespec="seconds"),
                "lag_seconds": lag_sec,
                "error": str(exc),
            }

        with _LOCK:
            items = _load_items(qf)
            for it in items:
                if it.get("id") == sched_id:
                    it.update(update_fields)
                    executed.append(dict(it))
                    break
            _save_items(qf, items)

    return executed
