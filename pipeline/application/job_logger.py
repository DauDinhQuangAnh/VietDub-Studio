"""Per-stage real-time execution logger cho moi Job (ghi JSONL ben vung).

Moi dong log luu:
  - ts: ISO timestamp (UTC)
  - stage: ma cong doan (starting, download, extract_audio, ..., dub, done)
  - stage_label: ten tieng Viet de doc
  - level: info | success | warn | error
  - message: noi dung chi tiet dang lam gi
"""

from __future__ import annotations

import json
import re
import sys
import threading
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

JOB_LOGS_FILENAME = "job_logs.jsonl"

STAGE_LABELS_VI: dict[str, str] = {
    "starting": "Khởi động",
    "download": "Tải video",
    "hook": "Dựng hook 3 giây",
    "extract_audio": "Tách âm thanh",
    "denoise": "Khử ồn",
    "transcribe": "Nhận diện lời nói",
    "align": "Căn thời gian",
    "diarize": "Tách người nói",
    "merge": "Ghép kết quả",
    "translate": "Dịch",
    "dub": "Lồng tiếng",
    "bgm": "Chèn nhạc nền",
    "tiktok": "Đăng TikTok",
    "done": "Hoàn thành",
    "failed": "Thất bại",
}

_WRITE_LOCK = threading.Lock()
_DOWNLOAD_PCT_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def stage_label_vi(stage: str | None) -> str:
    if not stage:
        return "Hệ thống"
    return STAGE_LABELS_VI.get(stage, stage)


def log_path_for_job_dir(job_dir: Path) -> Path:
    return job_dir / JOB_LOGS_FILENAME


def append_job_log(
    job_dir: Path,
    stage: str,
    message: str,
    level: str = "info",
) -> dict:
    """Ghi them 1 dong log co cau truc vao storage/<job_id>/job_logs.jsonl."""
    clean_msg = " ".join(str(message).strip().splitlines())
    if not clean_msg:
        return {}
    entry = {
        "ts": _now_iso(),
        "stage": stage or "system",
        "stage_label": stage_label_vi(stage),
        "level": level,
        "message": clean_msg,
    }
    path = log_path_for_job_dir(job_dir)
    with _WRITE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_job_logs(job_dir: Path, limit: int = 400) -> dict:
    """Doc log va tong hop thoi gian tung cong doan cua 1 job."""
    path = log_path_for_job_dir(job_dir)
    if not path.is_file():
        return {"entries": [], "stages": []}

    entries: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return {"entries": [], "stages": []}

    # Tong hop thoi gian theo tung khoi lien tuc (khong cong don khoang nghi giua 2 lan bam/chay)
    stage_order: list[str] = []
    stage_meta: dict[str, dict] = {}
    stage_durations: dict[str, float] = {}
    prev_stage: str | None = None
    span_start: datetime | None = None
    span_end: datetime | None = None

    def _flush_span() -> None:
        if prev_stage is not None and span_start is not None and span_end is not None:
            stage_durations[prev_stage] = stage_durations.get(prev_stage, 0.0) + max(
                0.0, (span_end - span_start).total_seconds()
            )

    for item in entries:
        st = str(item.get("stage") or "system")
        ts = item.get("ts")
        parsed_ts: datetime | None = None
        if ts:
            try:
                parsed_ts = datetime.fromisoformat(ts)
            except ValueError:
                parsed_ts = None

        if st not in stage_meta:
            stage_order.append(st)
            stage_meta[st] = {
                "stage": st,
                "label": item.get("stage_label") or stage_label_vi(st),
                "started_at": ts,
                "ended_at": ts,
                "count": 0,
                "has_error": False,
            }
        meta = stage_meta[st]
        meta["ended_at"] = ts
        meta["count"] += 1
        if item.get("level") == "error":
            meta["has_error"] = True

        if st != prev_stage:
            _flush_span()
            prev_stage = st
            span_start = parsed_ts
            span_end = parsed_ts
        elif parsed_ts is not None:
            if span_start is None:
                span_start = parsed_ts
            span_end = parsed_ts
    _flush_span()

    stages: list[dict] = []
    for st in stage_order:
        meta = stage_meta[st]
        dur = stage_durations.get(st)
        duration_sec = round(dur, 1) if dur is not None else None
        stages.append({**meta, "duration_sec": duration_sec})

    return {
        "entries": entries[-limit:] if limit > 0 else entries,
        "stages": stages,
    }


def _classify_level(line: str) -> str:
    lower = line.lower()
    if "thất bại" in lower or "error" in lower or "lỗi" in lower or "cảnh báo" in lower:
        return "warn"
    if "hoàn tất" in lower or "thành công" in lower or "score=" in lower:
        return "success"
    return "info"


class _JobLogTeeStream:
    """Tee stdout/stderr cua worker vao job_logs.jsonl (co loc spam % tai video)."""

    def __init__(self, wrapped, job_dir: Path, get_stage: Callable[[], str]) -> None:
        self._wrapped = wrapped
        self._job_dir = job_dir
        self._get_stage = get_stage
        self._buf = ""
        self._last_dl_bucket = -1

    def write(self, data: str) -> int:
        written = self._wrapped.write(data)
        if not data:
            return written
        # yt-dlp dung '\r' de cap nhat % tren cung 1 dong
        normalized = data.replace("\r", "\n")
        self._buf += normalized
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._handle_line(line.strip())
        return written

    def _handle_line(self, line: str) -> None:
        if not line:
            return
        match = _DOWNLOAD_PCT_RE.search(line)
        if match:
            pct = float(match.group(1))
            bucket = int(pct // 10)
            if pct < 100.0 and bucket == self._last_dl_bucket:
                return
            self._last_dl_bucket = bucket if pct < 100.0 else -1
        append_job_log(
            self._job_dir,
            stage=self._get_stage(),
            message=line,
            level=_classify_level(line),
        )

    def flush(self) -> None:
        if self._buf.strip():
            self._handle_line(self._buf.strip())
            self._buf = ""
        self._wrapped.flush()

    def __getattr__(self, name: str):
        return getattr(self._wrapped, name)


@contextmanager
def capture_job_stdout(job_dir: Path, get_stage: Callable[[], str]):
    """Context manager bat toan bo print() cua pipeline ghi song song vao job_logs.jsonl."""
    orig_stdout = sys.stdout
    tee = _JobLogTeeStream(orig_stdout, job_dir, get_stage)
    sys.stdout = tee
    try:
        yield
    finally:
        tee.flush()
        sys.stdout = orig_stdout
