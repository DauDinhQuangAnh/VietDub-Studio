"""API quan ly Bo luu cau hinh (Saved Presets) luu trong storage/presets.json."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from pipeline.application.preset_store import delete_preset, list_presets, save_preset
from pipeline.domain.job_options import normalize_options

router = APIRouter(prefix="/presets", tags=["presets"])


class SavePresetIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    preset_id: str | None = Field(default=None, max_length=64)
    badge: str = Field(default="Tự lưu", max_length=40)
    options: dict[str, Any]


@router.get("")
def get_presets() -> list[dict[str, Any]]:
    result = list_presets()
    for row in result:
        opts = row.get("options") or {}
        style = (opts.get("subtitle") or {}).get("style") or {}
        if style.get("animation") == "pop_scale":
            style["animation"] = "karaoke_pop"
            row["description"] = row.get("description", "").replace("Pop Scale", "Karaoke Pop")
        if opts.get("tiktok"):
            opts["tiktok"].update(mode="inbox", privacy_level="SELF_ONLY", auto_publish=False)
    return result


@router.post("")
def create_or_update_preset(body: SavePresetIn) -> dict[str, Any]:
    try:
        return save_preset(
            name=body.name,
            description=body.description,
            preset_id=body.preset_id,
            badge=body.badge,
            options=normalize_options(body.options, disarm=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{preset_id}")
def remove_preset(preset_id: str) -> dict[str, Any]:
    try:
        deleted = delete_preset(preset_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy bộ lưu cấu hình.")
    return {"deleted": True, "id": preset_id}
