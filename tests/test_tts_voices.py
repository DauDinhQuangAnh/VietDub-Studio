"""Test danh sach giong doc (VOICE_OPTIONS) - khong goi mang/edge-tts that,
chi kiem tra tinh nhat quan cua bang cau hinh giong.
"""

import pytest

from pipeline.infrastructure.edge_tts import (
    VOICE_OPTIONS,
    EdgeTTSSynthesizer,
    default_voice,
)
from pipeline.infrastructure.nllb_translator import SUPPORTED_LANGUAGES


def test_voice_options_cover_all_supported_languages():
    assert set(VOICE_OPTIONS.keys()) == set(SUPPORTED_LANGUAGES)


def test_every_language_has_multiple_voices():
    for language, voices in VOICE_OPTIONS.items():
        assert len(voices) >= 2, f"Ngon ngu '{language}' chi co {len(voices)} giong"


def test_vietnamese_has_male_native_voice_only():
    vi_voices = set(VOICE_OPTIONS["vi"].values())

    assert "vi-VN-NamMinhNeural" in vi_voices
    assert "vi-VN-HoaiMyNeural" not in vi_voices


def test_default_voice_is_first_option():
    assert default_voice("vi") == "vi-VN-NamMinhNeural"


def test_default_voice_unknown_language_raises():
    with pytest.raises(ValueError):
        default_voice("xx")


def test_synthesizer_uses_default_when_voice_not_given():
    tts = EdgeTTSSynthesizer("vi")

    assert tts._voice == "vi-VN-NamMinhNeural"


def test_synthesizer_accepts_explicit_voice():
    tts = EdgeTTSSynthesizer("vi", voice="vi-VN-NamMinhNeural")

    assert tts._voice == "vi-VN-NamMinhNeural"


def test_voice_catalog_marks_native_voices_recommended_first():
    from pipeline.infrastructure.edge_tts import voice_catalog

    # Tieng Viet khoa cung: UI chi con 1 giong NamMinh preset HTX.
    assert [v["id"] for v in voice_catalog("vi")] == ["vi-preset:tiktok_review"]
    assert voice_catalog("vi")[0]["recommended"] is True

    catalog = voice_catalog("en")
    assert catalog[0]["recommended"] is True
    assert catalog[0]["id"].startswith("en-US")
    # Multilingual (khong phai ban dia) khong duoc danh dau recommended.
    multilingual = [v for v in catalog if "Multilingual" in v["id"]]
    assert multilingual and all(not v["recommended"] for v in multilingual)


def test_voice_catalog_has_gender_and_style():
    from pipeline.infrastructure.edge_tts import voice_catalog

    for entry in voice_catalog("vi"):
        assert entry["gender"] in ("nam", "nữ")
        assert entry["style"]


def test_synthesizer_formats_rate_and_pitch_with_sign():
    tts = EdgeTTSSynthesizer("vi", rate_percent=25, pitch_hz=-5)

    assert tts._rate == "+25%"
    assert tts._pitch == "-5Hz"


def test_synthesizer_defaults_to_neutral_rate_pitch():
    tts = EdgeTTSSynthesizer("vi")

    assert tts._rate == "+0%"
    assert tts._pitch == "+0Hz"
