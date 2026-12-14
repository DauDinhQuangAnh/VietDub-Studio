"""Bo quan ly lich dang video tu dong (Persistent Schedule Queue) cho VietDub Studio.

Ho tro:
- Len lich dang 1 video hoac tu dong chia video dai thanh nhieu phan (vd. 10p -> 2 phan x 5p)
  va rai deu thoi gian dang cach nhau N phut/gio/ngay.
- Production uses an injected DB store. Explicit queue files support offline tools.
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
_store = None


def set_store(store):
    global _store
    _store = store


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
    if queue_file is None and _store:
        items = _store.list()
    else:
        with _LOCK:
            items = _load_items(queue_file or default_schedule_file())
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
    version: int | None = None,
    kind: str = "schedule",
    persist=True,
) -> dict[str, Any]:
    qf = queue_file or default_schedule_file()
    dt = parse_iso_datetime(scheduled_at) if isinstance(scheduled_at, str) else scheduled_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_now_local().tzinfo)

    item: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "job_id": job_id,
        "version": version,
        "kind": kind,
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
    if not persist:
        return item
    if queue_file is None and _store:
        _store.insert(item)
        return item
    with _LOCK:
        items = _load_items(qf)
        items.append(item)
        _save_items(qf, items)
    return item


def delete_schedule(schedule_id: str, queue_file: Path | None = None) -> bool:
    if queue_file is None and _store:
        return _store.delete(schedule_id)
    qf = queue_file or default_schedule_file()
    with _LOCK:
        items = _load_items(qf)
        if any(i["id"] == schedule_id and i["status"] in {"running", "processing"} for i in items):
            raise ValueError("Không thể hủy một lượt đã gửi.")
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
    version: int | None = None,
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
            version=version,
            content_style=content_style,
            queue_file=queue_file,
        )
        created.append(item)
    return created


def publish_state(mode: str, remote: str) -> str:
    if remote == "FAILED":
        return "failed"
    if (mode, remote) in {("inbox", "SEND_TO_USER_INBOX"), ("direct", "PUBLISH_COMPLETE")}:
        return "done"
    if remote in {"PROCESSING_UPLOAD", "PROCESSING_DOWNLOAD"}:
        return "processing"
    return "unknown"


def _update(qf, item_id, fields, lease):
    if lease:
        return _store.update(item_id, lease, fields)
    with _LOCK:
        items = _load_items(qf)
        for row in items:
            if row["id"] == item_id:
                row.update(fields)
                _save_items(qf, items)
                return dict(row)
    raise ValueError("Không còn lịch tương ứng.")


def run_due_schedules(now=None, dry_run=False, queue_file=None, poll_status=True, only_id=None):
    """Claim one item at a time. A remote ID is only polled, never uploaded twice."""
    qf = queue_file or default_schedule_file()
    current = now or _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)
    executed = []
    store = _store if queue_file is None else None
    if store:
        store.recover()
    for row in list_schedules(queue_file):
        if only_id and row["id"] != only_id:
            continue
        if row["status"] not in ("pending", "processing", "unknown"):
            continue
        due = parse_iso_datetime(row["scheduled_at"])
        if due > current:
            continue
        pid = row.get("publish_id")
        if row["status"] != "pending" and (not pid or dry_run):
            continue
        sid = row["id"]
        lease = None
        if store:
            lease = store.claim(row)
            if not lease:
                continue
        else:
            with _LOCK:
                items = _load_items(qf)
                target = next((r for r in items if r["id"] == sid), None)
                if not target or target["status"] != row["status"]:
                    continue
                target["status"] = "running"
                _save_items(qf, items)
        fields = {
            "executed_at": row.get("executed_at") or current.isoformat(timespec="seconds"),
            "lag_seconds": row.get("lag_seconds")
            if row.get("executed_at")
            else round((current - due).total_seconds(), 2),
            "error": None,
        }
        mode = row["mode"]
        sending = False
        try:
            path = Path(row["video_path"])
            if not pid and (mode != "inbox" or row.get("privacy_level") == "PUBLIC_TO_EVERYONE"):
                raise ValueError("Sandbox chỉ hỗ trợ gửi vào hộp thư. Hãy xác nhận lại lịch.")
            if not pid and not path.is_file():
                raise FileNotFoundError(f"Không tìm thấy video: {path.name}")
            if dry_run:
                fields.update(status="done", tiktok_status="DRY_RUN_OK")
            else:
                if not pid:
                    sending = True

                    def record_id(value, item_id=sid, lease=lease):
                        _update(qf, item_id, {"publish_id": value}, lease)

                    result = publish_video_to_tiktok(
                        video_path=path,
                        title=row.get("caption") or path.stem,
                        mode=mode,
                        privacy_level="SELF_ONLY",
                        convert_vertical=bool(row.get("convert_vertical")),
                        on_initialized=record_id,
                    )
                    pid = result["publish_id"]
                    _update(qf, sid, {"publish_id": pid}, lease)
                info = fetch_publish_status(pid) if poll_status else {}
                remote = str(info.get("status") or "")
                fields.update(
                    status=publish_state(mode, remote),
                    tiktok_status=remote,
                    error=info.get("fail_reason"),
                )
        except Exception as exc:
            fields.update(status="unknown" if sending or pid else "failed", error=str(exc))
        executed.append(_update(qf, sid, fields, lease))
    return executed
