"""Quan ly phien ban in-place (v1, v2, v3...) trong CUNG 1 Job duy nhat.

Khi nguoi dung chinh sua cau hinh va tao lai 1 video:
- Phien ban hien tai (vd. v1) duoc luu nguyen ven vao `storage/<job_id>/versions/v1/`
  (gom `job_config.json`, `job_logs.jsonl`, va toan bo `output/*` tru `tts_cache/`).
- Cung `job_id` do se chay lai voi cau hinh moi thanh `v2` (khong sinh job rac trung
  lap tren Bang dieu khien), dong thoi ghi lich su cac diem khac biet (diff) giua cac
  phien ban de nguoi dung doi chieu, nghe/xem lai v1 va v2 ngay trong 1 man hinh.
"""

from __future__ import annotations

import copy
import json
import shutil
import threading
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from api.job_helpers import (
    JOB_CONFIG_FILENAME,
    _read_cached_json,
    read_job_config,
    read_quality_report,
    summarize_job_config,
)
from pipeline.application.job_logger import JOB_LOGS_FILENAME

VERSIONS_DIRNAME = "versions"
VERSIONS_MANIFEST_FILENAME = "versions.json"
_SKIP_OUTPUT_ENTRIES = {"tts_cache", "_work"}
_LOCK = threading.Lock()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _versions_dir(job_dir: Path) -> Path:
    return job_dir / VERSIONS_DIRNAME


def _manifest_path(job_dir: Path) -> Path:
    return _versions_dir(job_dir) / VERSIONS_MANIFEST_FILENAME


def version_dir(job_dir: Path, version: int) -> Path:
    return _versions_dir(job_dir) / f"v{version}"


def _read_manifest(job_dir: Path) -> list[dict[str, Any]]:
    raw = _read_cached_json(_manifest_path(job_dir))
    return raw if isinstance(raw, list) else []


def _write_manifest(job_dir: Path, items: list[dict[str, Any]]) -> None:
    path = _manifest_path(job_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_active_version_number(job_dir: Path) -> int:
    """Tra ve so phien ban hien tai (moi nhat) cua job (mac dinh 1)."""
    manifest = _read_manifest(job_dir)
    if manifest:
        return max(int(item.get("version") or 1) for item in manifest)
    cfg = read_job_config(job_dir)
    if isinstance(cfg, dict) and isinstance(cfg.get("meta"), dict):
        return max(1, int(cfg["meta"].get("version") or 1))
    return 1


def get_version_count(job_dir: Path) -> int:
    manifest = _read_manifest(job_dir)
    if manifest:
        return len(manifest)
    return 1


def _has_output_video(output_dir: Path) -> bool:
    if not output_dir.is_dir():
        return False
    return any(
        p.is_file() and p.suffix.lower() in {".mp4", ".mkv", ".mov"} for p in output_dir.iterdir()
    )


def _copy_output_files(src_output: Path, dst_output: Path) -> None:
    """Copy cac tep ket qua (mp4, phu de, quality_report...) tru thu muc tam/cache."""
    dst_output.mkdir(parents=True, exist_ok=True)
    if not src_output.is_dir():
        return
    for item in src_output.iterdir():
        if item.name in _SKIP_OUTPUT_ENTRIES:
            continue
        target = dst_output / item.name
        if item.is_file():
            shutil.copy2(item, target)
        elif item.is_dir():
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(item, target)


def _clear_active_outputs(output_dir: Path) -> None:
    """Xoa ket qua cu trong output/ truoc khi chay phien ban moi, nhung giu lai tts_cache/."""
    if not output_dir.is_dir():
        return
    for item in output_dir.iterdir():
        if item.name == "tts_cache":
            continue
        if item.is_file():
            with suppress(OSError):
                item.unlink()
        elif item.is_dir():
            shutil.rmtree(item, ignore_errors=True)


def _snapshot_active_to_version(job_dir: Path, output_dir: Path, version: int) -> None:
    """Sao luu cau hinh, log va tep dau ra cua phien ban hien tai vao versions/v{version}/."""
    vdir = version_dir(job_dir, version)
    vdir.mkdir(parents=True, exist_ok=True)
    cfg_src = job_dir / JOB_CONFIG_FILENAME
    if cfg_src.is_file():
        shutil.copy2(cfg_src, vdir / JOB_CONFIG_FILENAME)
    log_src = job_dir / JOB_LOGS_FILENAME
    if log_src.is_file():
        shutil.copy2(log_src, vdir / JOB_LOGS_FILENAME)
    _copy_output_files(output_dir, vdir / "output")


def compute_config_changes(
    prev_opts: dict[str, Any] | None, curr_opts: dict[str, Any] | None
) -> list[str]:
    """So sanh 2 cau hinh va tra ve danh sach thay doi de doc bang tieng Viet."""
    if not isinstance(prev_opts, dict) or not isinstance(curr_opts, dict):
        return []

    p = summarize_job_config(prev_opts) or {}
    c = summarize_job_config(curr_opts) or {}
    changes: list[str] = []

    if p.get("execution_mode") != c.get("execution_mode"):
        changes.append(f"Động cơ: {p.get('execution_mode')} → {c.get('execution_mode')}")
    if p.get("source_language") != c.get("source_language"):
        changes.append(
            f"Ngôn ngữ nguồn: {p.get('source_language') or 'Tự nhận'} → "
            f"{c.get('source_language') or 'Tự nhận'}"
        )
    if p.get("trim_seconds") != c.get("trim_seconds"):
        changes.append(
            f"Cắt thử: {p.get('trim_seconds') or 'Toàn bộ'} → {c.get('trim_seconds') or 'Toàn bộ'}"
        )
    if p.get("voice") != c.get("voice") or p.get("custom_voice_id") != c.get("custom_voice_id"):
        changes.append(
            f"Giọng đọc: {p.get('custom_voice_id') or p.get('voice') or 'mặc định'} → "
            f"{c.get('custom_voice_id') or c.get('voice') or 'mặc định'}"
        )
    if p.get("rate_percent") != c.get("rate_percent"):
        changes.append(f"Tốc độ: {p.get('rate_percent', 0):+d}% → {c.get('rate_percent', 0):+d}%")
    if p.get("pitch_hz") != c.get("pitch_hz"):
        changes.append(f"Cao độ: {p.get('pitch_hz', 0):+d}Hz → {c.get('pitch_hz', 0):+d}Hz")
    if p.get("burn_in") != c.get("burn_in"):
        p_burn = "Bật" if p.get("burn_in") else "Tắt"
        c_burn = "Bật" if c.get("burn_in") else "Tắt"
        changes.append(f"Phụ đề cứng: {p_burn} → {c_burn}")
    if p.get("subtitle_animation") != c.get("subtitle_animation"):
        changes.append(
            f"Hiệu ứng chữ: {p.get('subtitle_animation')} → {c.get('subtitle_animation')}"
        )
    if p.get("subtitle_font") != c.get("subtitle_font") or p.get("subtitle_font_size") != c.get(
        "subtitle_font_size"
    ):
        changes.append(
            f"Phông chữ: {p.get('subtitle_font')} {p.get('subtitle_font_size')}px → "
            f"{c.get('subtitle_font')} {c.get('subtitle_font_size')}px"
        )
    if p.get("subtitle_box_width_pct") != c.get("subtitle_box_width_pct"):
        changes.append(
            f"Chiều ngang phụ đề: {int(p.get('subtitle_box_width_pct', 84))}% → "
            f"{int(c.get('subtitle_box_width_pct', 84))}%"
        )
    if p.get("original_volume") != c.get("original_volume"):
        changes.append(
            f"Âm gốc: {round(float(p.get('original_volume', 0)) * 100)}% → "
            f"{round(float(c.get('original_volume', 0)) * 100)}%"
        )
    if p.get("broadcast_mastering") != c.get("broadcast_mastering"):
        changes.append(
            f"Broadcast -14 LUFS: {'Bật' if p.get('broadcast_mastering') else 'Tắt'} → "
            f"{'Bật' if c.get('broadcast_mastering') else 'Tắt'}"
        )
    if p.get("bgm_enabled") != c.get("bgm_enabled"):
        changes.append(
            f"Nhạc nền: {'Bật' if p.get('bgm_enabled') else 'Tắt'} → "
            f"{'Bật' if c.get('bgm_enabled') else 'Tắt'}"
        )
    elif c.get("bgm_enabled"):
        if p.get("bgm_filename") != c.get("bgm_filename"):
            changes.append(
                f"Bài nhạc nền: {p.get('bgm_filename') or '—'} → {c.get('bgm_filename') or '—'}"
            )
        if p.get("bgm_volume") != c.get("bgm_volume"):
            changes.append(
                f"Âm lượng nhạc nền: {round(float(p.get('bgm_volume', 0.22)) * 100)}% → "
                f"{round(float(c.get('bgm_volume', 0.22)) * 100)}%"
            )
        if p.get("bgm_trim_start_sec") != c.get("bgm_trim_start_sec") or p.get(
            "bgm_trim_end_sec"
        ) != c.get("bgm_trim_end_sec"):
            changes.append("Cắt đoạn nhạc nền: đã thay đổi")
        if p.get("bgm_ducking") != c.get("bgm_ducking") or p.get("bgm_ducking_strength") != c.get(
            "bgm_ducking_strength"
        ):
            duck_label = (
                f"Bật ({c.get('bgm_ducking_strength', 'medium')})"
                if c.get("bgm_ducking")
                else "Tắt"
            )
            changes.append(f"Tự giảm nhạc khi nói: {duck_label}")
    if p.get("output_format") != c.get("output_format") or p.get("render_quality") != c.get(
        "render_quality"
    ):
        changes.append(
            f"Xuất: {str(p.get('output_format', 'mp4')).upper()} ({p.get('render_quality')}) → "
            f"{str(c.get('output_format', 'mp4')).upper()} ({c.get('render_quality')})"
        )
    return changes


def prepare_new_job_version(
    job_dir: Path,
    output_dir: Path,
    *,
    current_status: str,
    current_created_at: datetime,
    filename: str,
    new_options: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Luu phien ban hien tai thanh snapshot v{N} va kich hoat v{N+1} trong cung job."""
    with _LOCK:
        manifest = _read_manifest(job_dir)
        cur_cfg = read_job_config(job_dir)
        cur_ver = get_active_version_number(job_dir)

        # 1. Luu snapshot ban hien tai truoc khi ghi de
        _snapshot_active_to_version(job_dir, output_dir, cur_ver)
        cur_quality = read_quality_report(output_dir)

        existing_cur = next((m for m in manifest if int(m.get("version") or 0) == cur_ver), None)
        cur_entry = {
            "version": cur_ver,
            "filename": filename,
            "status": current_status,
            "created_at": (
                existing_cur.get("created_at")
                if existing_cur and existing_cur.get("created_at")
                else current_created_at.isoformat()
            ),
            "has_video": _has_output_video(version_dir(job_dir, cur_ver) / "output"),
            "quality_score": cur_quality.get("overall_score")
            if cur_quality.get("available")
            else None,
            "quality_grade": cur_quality.get("grade") if cur_quality.get("available") else None,
            "config_summary": summarize_job_config(cur_cfg),
            "changes": existing_cur.get("changes", []) if existing_cur else [],
        }
        if existing_cur is not None:
            manifest = [cur_entry if int(m.get("version") or 0) == cur_ver else m for m in manifest]
        else:
            manifest.append(cur_entry)

        # 2. Chuan bi phien ban moi v{cur_ver + 1}
        next_ver = cur_ver + 1
        updated_options = copy.deepcopy(new_options)
        updated_options["meta"] = {
            **(
                updated_options.get("meta") if isinstance(updated_options.get("meta"), dict) else {}
            ),
            "version": next_ver,
            "previous_version": cur_ver,
            "recreated_at": _now_iso(),
        }

        changes = compute_config_changes(cur_cfg, updated_options)
        next_entry = {
            "version": next_ver,
            "filename": filename,
            "status": "queued",
            "created_at": _now_iso(),
            "has_video": False,
            "quality_score": None,
            "quality_grade": None,
            "config_summary": summarize_job_config(updated_options),
            "changes": changes,
        }
        manifest.append(next_entry)
        manifest.sort(key=lambda item: int(item.get("version") or 1))
        _write_manifest(job_dir, manifest)

        # 3. Don output active (giu tts_cache) & xoa log cu cua ban truoc (da luu trong versions/vN)
        _clear_active_outputs(output_dir)
        active_log = job_dir / JOB_LOGS_FILENAME
        if active_log.is_file():
            with suppress(OSError):
                active_log.unlink()

        (job_dir / JOB_CONFIG_FILENAME).write_text(
            json.dumps(updated_options, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return next_ver, updated_options


def finalize_active_version(job_dir: Path, output_dir: Path, *, status: str) -> None:
    """Cap nhat trang thai & luu snapshot phien ban moi nhat sau khi worker xu ly xong."""
    with _LOCK:
        manifest = _read_manifest(job_dir)
        active_ver = get_active_version_number(job_dir)
        if not manifest and active_ver <= 1:
            # Job chi co v1: chua can tao ban sao thua trong versions/, se snapshot khi co v2
            return
        _snapshot_active_to_version(job_dir, output_dir, active_ver)
        quality = read_quality_report(output_dir)
        cfg = read_job_config(job_dir)
        for item in manifest:
            if int(item.get("version") or 0) == active_ver:
                item["status"] = status
                item["has_video"] = _has_output_video(output_dir)
                item["quality_score"] = (
                    quality.get("overall_score") if quality.get("available") else None
                )
                item["quality_grade"] = quality.get("grade") if quality.get("available") else None
                item["config_summary"] = summarize_job_config(cfg)
                break
        _write_manifest(job_dir, manifest)


def resolve_version_paths(
    job_dir: Path, output_dir: Path, version: int | None
) -> tuple[int, Path, Path, Path]:
    """Tra ve (resolved_version, root_dir, out_dir, config_path) cho version duoc yeu cau."""
    active_ver = get_active_version_number(job_dir)
    if version is None or version == active_ver:
        return active_ver, job_dir, output_dir, job_dir / JOB_CONFIG_FILENAME
    vdir = version_dir(job_dir, version)
    if not vdir.is_dir():
        raise FileNotFoundError(f"Không tìm thấy phiên bản v{version}.")
    return version, vdir, vdir / "output", vdir / JOB_CONFIG_FILENAME


def list_job_versions(
    job_dir: Path,
    output_dir: Path,
    *,
    job_id: str,
    filename: str,
    active_status: str,
    active_created_at: datetime,
    selected_version: int | None = None,
) -> list[dict[str, Any]]:
    """Tra ve danh sach day du cac phien ban [v1, v2, ...] cua cung 1 job."""
    manifest = _read_manifest(job_dir)
    active_ver = get_active_version_number(job_dir)
    selected = selected_version if selected_version is not None else active_ver

    if not manifest:
        cfg = read_job_config(job_dir)
        quality = read_quality_report(output_dir)
        return [
            {
                "version": 1,
                "job_id": job_id,
                "filename": filename,
                "status": active_status,
                "created_at": active_created_at,
                "is_current": selected == 1,
                "is_latest": True,
                "has_video": _has_output_video(output_dir),
                "quality_score": (
                    quality.get("overall_score") if quality.get("available") else None
                ),
                "quality_grade": quality.get("grade") if quality.get("available") else None,
                "changes": [],
                "config_summary": summarize_job_config(cfg),
            }
        ]

    result: list[dict[str, Any]] = []
    for item in sorted(manifest, key=lambda x: int(x.get("version") or 1)):
        v_num = int(item.get("version") or 1)
        is_latest = v_num == active_ver
        if is_latest:
            quality = read_quality_report(output_dir)
            status = active_status
            has_video = _has_output_video(output_dir)
            q_score = (
                quality.get("overall_score")
                if quality.get("available")
                else item.get("quality_score")
            )
            q_grade = (
                quality.get("grade") if quality.get("available") else item.get("quality_grade")
            )
            summary = summarize_job_config(read_job_config(job_dir)) or item.get("config_summary")
        else:
            status = str(item.get("status") or "done")
            has_video = bool(
                item.get("has_video", _has_output_video(version_dir(job_dir, v_num) / "output"))
            )
            q_score = item.get("quality_score")
            q_grade = item.get("quality_grade")
            summary = item.get("config_summary")

        result.append(
            {
                "version": v_num,
                "job_id": job_id,
                "filename": str(item.get("filename") or filename),
                "status": status,
                "created_at": item.get("created_at") or active_created_at,
                "is_current": v_num == selected,
                "is_latest": is_latest,
                "has_video": has_video,
                "quality_score": q_score,
                "quality_grade": q_grade,
                "changes": list(item.get("changes") or []),
                "config_summary": summary,
            }
        )
    return result
