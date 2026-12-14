"""API quan ly Bo luu cau hinh (Saved Presets) luu trong storage/presets.json."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from pipeline.application.preset_store import delete_preset, list_presets, save_preset

router = APIRouter(prefix="/presets", tags=["presets"])


class SavePresetIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    preset_id: str | None = Field(default=None, max_length=64)
    badge: str = Field(default="Tự lưu", max_length=40)
    options: dict[str, Any]


@router.get("")
def get_presets() -> list[dict[str, Any]]:
    return list_presets()


@router.post("")
def create_or_update_preset(body: SavePresetIn) -> dict[str, Any]:
    try:
        return save_preset(
            name=body.name,
            description=body.description,
            preset_id=body.preset_id,
            badge=body.badge,
            options=body.options,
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
