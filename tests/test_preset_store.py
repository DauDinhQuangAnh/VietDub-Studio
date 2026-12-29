"""Unit tests cho pipeline/application/preset_store.py."""

import json
from pathlib import Path

import pytest

from pipeline.application.preset_store import delete_preset, list_presets, save_preset
from pipeline.domain.job_options import normalize_options


def test_list_presets_seeds_offline_gpu_defaults_and_persists(tmp_path: Path):
    presets = list_presets(storage_dir=tmp_path)
    assert [p["id"] for p in presets] == ["vi_offline_tiendat", "vi_offline_thaison"]
    primary = presets[0]
    assert primary["options"]["execution_mode"] == "GPU_LOCAL"
    assert primary["options"]["audio"]["preserve_original_music"] is True
    assert primary["options"]["audio"]["original_volume"] == 0.1
    assert primary["options"]["audio"]["original_music_volume"] == 1.0
    assert primary["options"]["subtitle"]["burn_in"] is False

    defaults = normalize_options({})["dubbing"]
    assert defaults["voice"] == primary["options"]["dubbing"]["voice"] == "local:tien-dat"
    assert defaults["rate_percent"] == primary["options"]["dubbing"]["rate_percent"] == 5
    assert defaults["pitch_hz"] == primary["options"]["dubbing"]["pitch_hz"] == 0
    assert primary["options"]["subtitle"]["style"]["animation"] == "classic"
    assert primary["options"]["subtitle"]["style"]["box_width_pct"] == 94
    assert (tmp_path / "presets.json").is_file()


def test_save_and_delete_custom_preset(tmp_path: Path):
    created = save_preset(
        name="Review AI Tin Tức",
        description="Cấu hình tin tức AI nhanh",
        options={
            "execution_mode": "GPU_LOCAL",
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
        delete_preset("vi_offline_tiendat", storage_dir=tmp_path)


def test_list_presets_drops_removed_builtins_and_keeps_custom_presets(tmp_path: Path):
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
            "id": "vi_offline_tiendat",
            "name": "Stale Tien Dat",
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
    ids = [p["id"] for p in presets]
    assert "htx_tech_review" not in ids
    assert "vi_offline_tiendat" in ids
    assert "my_custom" in ids
    tiendat = next(p for p in presets if p["id"] == "vi_offline_tiendat")
    assert tiendat["options"]["audio"]["original_volume"] == 0.1
    assert tiendat["options"]["audio"]["original_music_volume"] == 1.0
    assert tiendat["options"]["subtitle"]["burn_in"] is False
