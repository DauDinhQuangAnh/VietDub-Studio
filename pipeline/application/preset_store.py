"""Luu tru cac bo cau hinh mau (Saved Presets) trong storage/presets.json.

Tu dong khoi tao san bo luu mac dinh "Bo luu Review Cong nghe HTX" (cau hinh
da kiem chung dat Grade A/B voi GPU RTX, giong HTX 250 Hz Clear / +8%, tach nhac nen
goc AI UVR MDX-Net 95% + Auto-Ducking, phu de Be Vietnam Pro 46px pop_scale).
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.domain.job_options import DEFAULT_HTX_PITCH_HZ
from pipeline.domain.local_voices import (
    DEFAULT_LOCAL_VIENEU_VOICE,
    DEFAULT_LOCAL_ZEROTTS_VOICE,
)
from pipeline.domain.voice_profiles import HTX_CLEAR_VOICE

_PRESET_LOCK = threading.Lock()
PRESETS_FILENAME = "presets.json"

DEFAULT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "htx_tech_review",
        "name": "Bộ lưu Review Công nghệ HTX",
        "description": (
            "GPU RTX, giọng HTX 250 Hz Clear, tốc độ +8%, tách lời gốc AI giữ trọn nhạc nền "
            "& SFX gốc 100% đồng điệu với giọng, phối âm gốc 10%, khổ dọc 9:16 TikTok, "
            "không gắn phụ đề, chuẩn phát sóng -14 LUFS."
        ),
        "badge": "Khuyên dùng",
        "builtin": True,
        "created_at": "2026-12-14T00:00:00+00:00",
        "options": {
            "execution_mode": "GPU_LOCAL",
            "source": {
                "input_mode": "download",
                "source_language": None,
                "trim_seconds": None,
            },
            "dubbing": {
                "enabled": True,
                "target_language": "vi",
                "voice": HTX_CLEAR_VOICE,
                "rate_percent": 8,
                "pitch_hz": DEFAULT_HTX_PITCH_HZ,
                "custom_voice_id": None,
            },
            "translation": {
                "glossary": (
                    "HTX Studio=HTX Studio\n"
                    "CNC=máy CNC\n"
                    "3D printer=máy in 3D\n"
                    "servo=động cơ servo\n"
                    "stepper motor=động cơ bước\n"
                    "sensor=cảm biến\n"
                    "PCB=bảng mạch PCB\n"
                    "LED=đèn LED\n"
                    "Arduino=Arduino\n"
                    "LiDAR=cảm biến LiDAR\n"
                    "OpenCV=OpenCV"
                ),
                "pronunciation": (
                    "HTX=hát tê ích\n"
                    "CNC=xi en xi\n"
                    "PCB=pi xi bi\n"
                    "servo=sơ vô\n"
                    "LED=lét\n"
                    "Arduino=a đu i nô\n"
                    "LiDAR=lai đa\n"
                    "OpenCV=âu pần xi vi\n"
                    "Wi-Fi=oai phai\n"
                    "Bluetooth=bờ lu tút"
                ),
                "pronunciation_domains": ["it", "hardware"],
                "max_chars_per_line": 38,
                "max_lines": 2,
            },
            "audio": {
                "original_volume": 0.1,
                "dub_volume": 1.0,
                "ducking": False,
                "broadcast_mastering": True,
                "preserve_original_music": True,
                "original_music_volume": 1.0,
                "original_music_ducking": False,
            },
            "subtitle": {
                "burn_in": False,
                "style": {
                    "font": "Be Vietnam Pro",
                    "font_size": 48,
                    "font_weight": "bold",
                    "text_color": "#FFFFFF",
                    "highlight_color": "#FFFFFF",
                    "background_color": "#000000",
                    "outline_width": 3.5,
                    "position_x": 50,
                    "position_y": 70,
                    "box_width_pct": 94,
                    "opaque_box": False,
                    "animation": "classic",
                },
            },
            "output": {
                "format": "mp4",
                "quality": "balanced",
            },
            "tiktok": {
                "auto_publish": False,
                "mode": "inbox",
                "privacy_level": "SELF_ONLY",
                "convert_vertical": True,
            },
        },
    },
    {
        "id": "vi_offline_tiendat",
        "name": "Offline Tự Nhiên · Tiến Đạt (ZeroTTS)",
        "description": (
            "Giọng nam Tiến Đạt chạy offline hoàn toàn (ZeroTTS ONNX, không cần mạng/quota), "
            "tự nhiên rõ chữ, giữ trọn nhạc nền gốc 100% đồng điệu + 10% giọng gốc, "
            "khổ dọc 9:16 TikTok, không gắn phụ đề."
        ),
        "badge": "Offline Tự Nhiên",
        "builtin": True,
        "created_at": "2026-12-22T00:00:00+00:00",
        "options": {
            "execution_mode": "GPU_LOCAL",
            "source": {
                "input_mode": "download",
                "source_language": None,
                "trim_seconds": None,
            },
            "dubbing": {
                "enabled": True,
                "target_language": "vi",
                "voice": DEFAULT_LOCAL_ZEROTTS_VOICE,
                "rate_percent": 8,
                "pitch_hz": 0,
                "prefer_quality": False,
                "custom_voice_id": None,
            },
            "translation": {
                "glossary": (
                    "HTX Studio=HTX Studio\n"
                    "CNC=máy CNC\n"
                    "3D printer=máy in 3D\n"
                    "servo=động cơ servo\n"
                    "stepper motor=động cơ bước\n"
                    "sensor=cảm biến\n"
                    "PCB=bảng mạch PCB\n"
                    "LED=đèn LED\n"
                    "Arduino=Arduino\n"
                    "LiDAR=cảm biến LiDAR\n"
                    "OpenCV=OpenCV"
                ),
                "pronunciation": (
                    "HTX=hát tê ích\n"
                    "CNC=xi en xi\n"
                    "PCB=pi xi bi\n"
                    "servo=sơ vô\n"
                    "LED=lét\n"
                    "Arduino=a đu i nô\n"
                    "LiDAR=lai đa\n"
                    "OpenCV=âu pần xi vi\n"
                    "Wi-Fi=oai phai\n"
                    "Bluetooth=bờ lu tút"
                ),
                "pronunciation_domains": ["it", "hardware"],
                "max_chars_per_line": 38,
                "max_lines": 2,
            },
            "audio": {
                "original_volume": 0.1,
                "dub_volume": 1.0,
                "ducking": False,
                "broadcast_mastering": True,
                "preserve_original_music": True,
                "original_music_volume": 1.0,
                "original_music_ducking": False,
            },
            "subtitle": {
                "burn_in": False,
                "style": {
                    "font": "Be Vietnam Pro",
                    "font_size": 48,
                    "font_weight": "bold",
                    "text_color": "#FFFFFF",
                    "highlight_color": "#FFFFFF",
                    "background_color": "#000000",
                    "outline_width": 3.5,
                    "position_x": 50,
                    "position_y": 70,
                    "box_width_pct": 94,
                    "opaque_box": False,
                    "animation": "classic",
                },
            },
            "output": {
                "format": "mp4",
                "quality": "balanced",
            },
            "tiktok": {
                "auto_publish": False,
                "mode": "inbox",
                "privacy_level": "SELF_ONLY",
                "convert_vertical": True,
            },
        },
    },
    {
        "id": "vi_offline_thaison",
        "name": "Offline Nhanh · Thái Sơn (VieNeu v3)",
        "description": (
            "Giọng nam Thái Sơn chạy offline tốc độ cao (VieNeu v3 Turbo ONNX INT8), "
            "sáng và gọn nhịp, giữ trọn nhạc nền gốc 100% đồng điệu + 10% giọng gốc, "
            "khổ dọc 9:16 TikTok, không gắn phụ đề."
        ),
        "badge": "Offline Nhanh",
        "builtin": True,
        "created_at": "2026-12-22T00:00:00+00:00",
        "options": {
            "execution_mode": "GPU_LOCAL",
            "source": {
                "input_mode": "download",
                "source_language": None,
                "trim_seconds": None,
            },
            "dubbing": {
                "enabled": True,
                "target_language": "vi",
                "voice": DEFAULT_LOCAL_VIENEU_VOICE,
                "rate_percent": 8,
                "pitch_hz": 0,
                "prefer_quality": False,
                "custom_voice_id": None,
            },
            "translation": {
                "glossary": (
                    "HTX Studio=HTX Studio\n"
                    "CNC=máy CNC\n"
                    "3D printer=máy in 3D\n"
                    "servo=động cơ servo\n"
                    "stepper motor=động cơ bước\n"
                    "sensor=cảm biến\n"
                    "PCB=bảng mạch PCB\n"
                    "LED=đèn LED\n"
                    "Arduino=Arduino\n"
                    "LiDAR=cảm biến LiDAR\n"
                    "OpenCV=OpenCV"
                ),
                "pronunciation": (
                    "HTX=hát tê ích\n"
                    "CNC=xi en xi\n"
                    "PCB=pi xi bi\n"
                    "servo=sơ vô\n"
                    "LED=lét\n"
                    "Arduino=a đu i nô\n"
                    "LiDAR=lai đa\n"
                    "OpenCV=âu pần xi vi\n"
                    "Wi-Fi=oai phai\n"
                    "Bluetooth=bờ lu tút"
                ),
                "pronunciation_domains": ["it", "hardware"],
                "max_chars_per_line": 38,
                "max_lines": 2,
            },
            "audio": {
                "original_volume": 0.1,
                "dub_volume": 1.0,
                "ducking": False,
                "broadcast_mastering": True,
                "preserve_original_music": True,
                "original_music_volume": 1.0,
                "original_music_ducking": False,
            },
            "subtitle": {
                "burn_in": False,
                "style": {
                    "font": "Be Vietnam Pro",
                    "font_size": 48,
                    "font_weight": "bold",
                    "text_color": "#FFFFFF",
                    "highlight_color": "#FFFFFF",
                    "background_color": "#000000",
                    "outline_width": 3.5,
                    "position_x": 50,
                    "position_y": 70,
                    "box_width_pct": 94,
                    "opaque_box": False,
                    "animation": "classic",
                },
            },
            "output": {
                "format": "mp4",
                "quality": "balanced",
            },
            "tiktok": {
                "auto_publish": False,
                "mode": "inbox",
                "privacy_level": "SELF_ONLY",
                "convert_vertical": True,
            },
        },
    },
    {
        "id": "zh_tech",
        "name": "Công nghệ Trung → Việt (Cloud)",
        "description": (
            "Chạy trên Cloud Gemini/Groq (không dùng GPU), nguồn Tiếng Trung, "
            "giọng nam đồng nhất, từ điển IT + Phần cứng, giữ 10% âm nền + Ducking, không phụ đề."
        ),
        "badge": "Cloud Free",
        "builtin": True,
        "created_at": "2026-12-12T00:00:00+00:00",
        "options": {
            "execution_mode": "CLOUD_FREE_API",
            "source": {
                "input_mode": "download",
                "source_language": "zh",
                "trim_seconds": None,
            },
            "dubbing": {
                "enabled": True,
                "target_language": "vi",
                "voice": "vi-preset:tiktok_review",
                "rate_percent": 8,
                "pitch_hz": 10,
                "custom_voice_id": None,
            },
            "translation": {
                "glossary": "英伟达 = NVIDIA\n微软 = Microsoft\n大模型 = mô hình ngôn ngữ lớn",
                "pronunciation": "",
                "pronunciation_domains": ["it", "hardware"],
                "max_chars_per_line": 42,
                "max_lines": 2,
            },
            "audio": {
                "original_volume": 0.1,
                "dub_volume": 1.0,
                "ducking": True,
                "broadcast_mastering": True,
                "preserve_original_music": False,
                "original_music_volume": 1.0,
                "original_music_ducking": False,
            },
            "subtitle": {
                "burn_in": False,
                "style": {
                    "font": "Be Vietnam Pro",
                    "font_size": 48,
                    "font_weight": "bold",
                    "text_color": "#FFFFFF",
                    "highlight_color": "#FFFFFF",
                    "background_color": "#000000",
                    "outline_width": 3.5,
                    "position_x": 50,
                    "position_y": 70,
                    "box_width_pct": 94,
                    "opaque_box": False,
                    "animation": "classic",
                },
            },
            "output": {
                "format": "mp4",
                "quality": "balanced",
            },
            "tiktok": {
                "auto_publish": False,
                "mode": "inbox",
                "privacy_level": "SELF_ONLY",
                "convert_vertical": True,
            },
        },
    },
]


def _presets_file(storage_dir: Path | None = None) -> Path:
    root = storage_dir or Path(os.getenv("STORAGE_DIR", "storage"))
    return root / PRESETS_FILENAME


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug[:36] or f"preset_{uuid.uuid4().hex[:8]}"


def _sanitize_options(options: dict[str, Any]) -> dict[str, Any]:
    """Loai bo thong tin dac thu cua tung video (URL, ten tep, meta) truoc khi luu preset."""
    cleaned = copy.deepcopy(options) if isinstance(options, dict) else {}
    cleaned.pop("meta", None)
    src = cleaned.get("source")
    if isinstance(src, dict):
        src.pop("download", None)
    cleaned.pop("background_music", None)
    return cleaned


def _read_custom_presets(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [item for item in raw if isinstance(item, dict) and item.get("id")]
    except (OSError, json.JSONDecodeError):
        return []


def _write_custom_presets(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def list_presets(storage_dir: Path | None = None) -> list[dict[str, Any]]:
    """Tra ve danh sach bo luu (mac dinh + nguoi dung tu luu). Neu bo luu mac
    dinh da duoc nguoi dung chinh sua, dung ban da cap nhat.
    """
    path = _presets_file(storage_dir)
    with _PRESET_LOCK:
        saved = _read_custom_presets(path)
        # Ghi file lan dau de nguoi dung nhin thay ro trong storage/presets.json
        if not path.is_file():
            _write_custom_presets(path, copy.deepcopy(DEFAULT_PRESETS))
            return copy.deepcopy(DEFAULT_PRESETS)

        builtin_ids = {p["id"] for p in DEFAULT_PRESETS}
        by_id: dict[str, dict[str, Any]] = {p["id"]: copy.deepcopy(p) for p in DEFAULT_PRESETS}
        ordered_ids = [p["id"] for p in DEFAULT_PRESETS]
        for item in saved:
            pid = str(item["id"])
            if pid in builtin_ids:
                continue
            by_id[pid] = copy.deepcopy(item)
            if pid not in ordered_ids:
                ordered_ids.append(pid)
        return [by_id[pid] for pid in ordered_ids]


def save_preset(
    *,
    name: str,
    options: dict[str, Any],
    description: str = "",
    preset_id: str | None = None,
    badge: str = "Tự lưu",
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    """Tao moi hoac cap nhat 1 bo luu cau hinh."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Tên bộ lưu cấu hình không được để trống.")

    path = _presets_file(storage_dir)
    with _PRESET_LOCK:
        existing = _read_custom_presets(path)
        if not existing:
            existing = copy.deepcopy(DEFAULT_PRESETS)

        target_id = (preset_id or "").strip() or _slugify(clean_name)
        existing_ids = {str(p.get("id")) for p in existing}
        if not preset_id and target_id in existing_ids:
            # Neu trung ten thi tao ID duy nhat tranh ghi de ngoai y muon
            target_id = f"{target_id}_{uuid.uuid4().hex[:4]}"

        now_iso = datetime.now(UTC).isoformat()
        builtin_ids = {p["id"] for p in DEFAULT_PRESETS}
        record: dict[str, Any] = {
            "id": target_id,
            "name": clean_name,
            "description": description.strip(),
            "badge": badge.strip() or "Tự lưu",
            "builtin": target_id in builtin_ids,
            "created_at": now_iso,
            "options": _sanitize_options(options),
        }

        updated = False
        for idx, item in enumerate(existing):
            if str(item.get("id")) == target_id:
                record["created_at"] = item.get("created_at") or now_iso
                existing[idx] = record
                updated = True
                break
        if not updated:
            existing.append(record)

        _write_custom_presets(path, existing)
        return copy.deepcopy(record)


def delete_preset(preset_id: str, storage_dir: Path | None = None) -> bool:
    """Xoa bo luu do nguoi dung tao (khong xoa bo luu mac dinh cua he thong)."""
    builtin_ids = {p["id"] for p in DEFAULT_PRESETS}
    if preset_id in builtin_ids:
        raise ValueError("Không thể xóa bộ lưu mặc định của hệ thống.")
    path = _presets_file(storage_dir)
    with _PRESET_LOCK:
        existing = _read_custom_presets(path)
        filtered = [p for p in existing if str(p.get("id")) != preset_id]
        if len(filtered) == len(existing):
            return False
        _write_custom_presets(path, filtered)
        return True
