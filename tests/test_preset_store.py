"""Unit tests cho pipeline/application/preset_store.py."""

from pathlib import Path

import pytest

from pipeline.application.preset_store import delete_preset, list_presets, save_preset
from pipeline.domain.job_options import normalize_options
from pipeline.infrastructure.edge_tts import resolve_voice_profile


def test_list_presets_seeds_htx_default_and_persists(tmp_path: Path):
    presets = list_presets(storage_dir=tmp_path)
    assert len(presets) >= 2
    htx = next(p for p in presets if p["id"] == "htx_tech_review")
    assert htx["name"] == "Bộ lưu Review Công nghệ HTX"
    assert htx["options"]["execution_mode"] == "GPU_LOCAL"
    assert htx["options"]["audio"]["preserve_original_music"] is True
    assert htx["options"]["audio"]["original_volume"] == 0.1
    assert htx["options"]["audio"]["original_music_volume"] == 1.0
    assert htx["options"]["subtitle"]["burn_in"] is False
    defaults = normalize_options({})["dubbing"]
    assert defaults["pitch_hz"] == htx["options"]["dubbing"]["pitch_hz"] == 0
    assert "HTX 250 Hz Clear" in htx["description"]
    assert defaults["voice"] == htx["options"]["dubbing"]["voice"] == "vi-preset:htx_clear_250"
    profile = resolve_voice_profile(
        defaults["voice"], defaults["rate_percent"], defaults["pitch_hz"]
    )
    assert profile[3:] == (0.915, 1.123)
    for previous in (10, 14, 20):
        assert (
            normalize_options({"dubbing": {"pitch_hz": previous}})["dubbing"]["pitch_hz"]
            == previous
        )
    assert htx["options"]["dubbing"]["rate_percent"] == 8
    assert htx["options"]["subtitle"]["style"]["animation"] == "classic"
    assert htx["options"]["subtitle"]["style"]["box_width_pct"] == 94
    assert (tmp_path / "presets.json").is_file()


def test_save_and_delete_custom_preset(tmp_path: Path):
    created = save_preset(
        name="Review AI Tin Tức",
        description="Cấu hình tin tức AI nhanh",
        options={
            "execution_mode": "CLOUD_FREE_API",
            "source": {"input_mode": "download", "download": {"url": "https://example.com"}},
            "meta": {"parent_job_id": "abc"},
        },
        storage_dir=tmp_path,
    )
    assert created["builtin"] is False
    # Phai tu dong xoa URL/meta dac thu cua job
    assert "meta" not in created["options"]
    assert "download" not in created["options"]["source"]

    all_presets = list_presets(storage_dir=tmp_path)
    assert any(p["id"] == created["id"] for p in all_presets)

    assert delete_preset(created["id"], storage_dir=tmp_path) is True
    assert delete_preset(created["id"], storage_dir=tmp_path) is False

    with pytest.raises(ValueError):
        delete_preset("htx_tech_review", storage_dir=tmp_path)


def test_list_presets_refreshes_builtin_over_stale_presets_json(tmp_path: Path):
    import json

    stale = [
        {
            "id": "htx_tech_review",
            "name": "Old HTX",
            "builtin": True,
            "options": {
                "audio": {"original_volume": 0.0, "original_music_volume": 0.95},
                "subtitle": {"burn_in": True},
            },
        },
        {
            "id": "my_custom",
            "name": "My Custom",
            "description": "",
            "badge": "Tự lưu",
            "builtin": False,
            "created_at": "2026-12-20T00:00:00+00:00",
            "options": {},
        },
    ]
    (tmp_path / "presets.json").write_text(json.dumps(stale), encoding="utf-8")
    presets = list_presets(storage_dir=tmp_path)
    htx = next(p for p in presets if p["id"] == "htx_tech_review")
    assert htx["options"]["audio"]["original_volume"] == 0.1
    assert htx["options"]["audio"]["original_music_volume"] == 1.0
    assert htx["options"]["subtitle"]["burn_in"] is False
    assert any(p["id"] == "my_custom" for p in presets)
