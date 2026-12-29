"""Kiểm tra danh mục giọng đọc offline Tiếng Việt (ZeroTTS & VieNeu v3 Turbo ONNX)."""

import pytest

from pipeline.domain.local_voices import (
    DEFAULT_VOICE,
    LOCAL_VOICES,
    VOICE_OPTIONS,
    default_voice,
    is_local_voice,
    local_voice_engine,
    normalize_local_voice_id,
    voice_catalog,
)


def test_voice_options_expose_all_8_offline_vietnamese_voices():
    assert list(VOICE_OPTIONS.keys()) == ["vi"]
    assert len(VOICE_OPTIONS["vi"]) == 8
    assert set(VOICE_OPTIONS["vi"].values()) == set(LOCAL_VOICES.keys())


def test_default_voice_is_tien_dat_zerotts():
    assert DEFAULT_VOICE == "local:tien-dat"
    assert default_voice("vi") == "local:tien-dat"
    assert local_voice_engine(default_voice("vi")) == "zerotts"


def test_default_voice_unknown_language_raises():
    with pytest.raises(ValueError):
        default_voice("xx")


def test_voice_catalog_marks_recommended_and_all_male_offline():
    catalog = voice_catalog("vi")
    assert len(catalog) == 8
    assert catalog[0]["id"] == "local:tien-dat"
    assert catalog[0]["recommended"] is True
    for entry in catalog:
        assert is_local_voice(entry["id"])
        assert entry["gender"] == "nam"
        assert entry["style"]
        assert entry["label"]


def test_legacy_lab_prefix_normalizes_to_local():
    assert normalize_local_voice_id("lab:tien-dat") == "local:tien-dat"
    assert normalize_local_voice_id("lab:thai-son") == "local:thai-son"
    assert normalize_local_voice_id("vi-preset:htx_clear_250") == "vi-preset:htx_clear_250"
    assert not is_local_voice("vi-preset:htx_clear_250")
