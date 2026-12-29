"""Tests for local offline Vietnamese TTS (VieNeu v3 Turbo ONNX & ZeroTTS ONNX) and StageCache."""

from __future__ import annotations

import numpy as np
import pytest

from pipeline.application.cached_subtitles import recognition_key
from pipeline.application.dubbing_workflow import DubRenderOptions, _build_speaker_voice_map
from pipeline.application.preset_store import list_presets
from pipeline.application.speech_synthesis import (
    Providers,
    engine_order,
    rendered_voice_label,
    synthesize_pass,
    valid_audio,
)
from pipeline.application.stage_cache import StageCache, file_hash, key
from pipeline.domain.job_options import normalize_options
from pipeline.domain.local_voices import (
    LOCAL_VOICES,
    default_voice,
    is_local_voice,
    local_voice_engine,
    normalize_local_voice_id,
    voice_catalog,
)
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.local_vi_tts import (
    LocalViTTSSynthesizer,
    detect_audio_anomaly,
    prepare_vietnamese_tts_text,
)
from pipeline.pipeline_settings import PipelineConfig
from worker.jobs.run_orchestrator import resolve_stage_cache_source_key


def _tone(duration_sec: float, sample_rate: int = 48_000, amp: float = 0.25) -> np.ndarray:
    t = np.linspace(0.0, duration_sec, int(round(duration_sec * sample_rate)), endpoint=False)
    return (amp * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)


def test_local_voice_catalog_and_normalization():
    assert PipelineConfig.from_env().execution_mode == "GPU_LOCAL"
    assert len(LOCAL_VOICES) == 8
    assert default_voice("vi") == "local:tien-dat"
    assert normalize_local_voice_id("lab:tien-dat") == "local:tien-dat"
    assert normalize_local_voice_id("lab:thai-son") == "local:thai-son"
    assert local_voice_engine("local:tien-dat") == "zerotts"
    assert local_voice_engine("local:thai-son") == "vieneu"

    vi_catalog = {item["id"]: item for item in voice_catalog("vi")}
    for voice_id in LOCAL_VOICES:
        assert voice_id in vi_catalog
        assert vi_catalog[voice_id]["gender"] == "nam"
        assert vi_catalog[voice_id]["recommended"] is True

    opts = normalize_options({"dubbing": {"voice": "lab:tien-dat", "rate_percent": 8}})
    assert opts["execution_mode"] == "GPU_LOCAL"
    assert opts["dubbing"]["voice"] == "local:tien-dat"
    assert opts["dubbing"]["pitch_hz"] == 0
    assert opts["dubbing"]["prefer_quality"] is False

    # Legacy cloud mode & HTX/Edge/Gemini voices coerce to GPU Local + default offline voice
    legacy = normalize_options(
        {
            "execution_mode": "CLOUD_FREE_API",
            "dubbing": {"voice": "vi-preset:htx_clear_250", "pitch_hz": 12, "prefer_quality": True},
        }
    )
    assert legacy["execution_mode"] == "GPU_LOCAL"
    assert legacy["dubbing"]["voice"] == "local:tien-dat"
    assert legacy["dubbing"]["pitch_hz"] == 0
    assert legacy["dubbing"]["prefer_quality"] is False


def test_prepare_vietnamese_tts_text_normalizes_symbols_and_units():
    raw = (
        "Giảm 12,5% nhiệt độ từ 80°C xuống 35°C, giá chỉ $299 "
        "(tỷ lệ 9:16, hoạt động 24/7)\n*rất tốt*!"
    )
    cleaned = prepare_vietnamese_tts_text(raw)
    assert "12 phẩy 5 phần trăm" in cleaned
    assert "80 độ C" in cleaned
    assert "35 độ C" in cleaned
    assert "299 đô la" in cleaned
    assert "9 16" in cleaned
    assert "24 trên 7" in cleaned
    assert "*" not in cleaned
    assert "\n" not in cleaned


def test_detect_audio_anomaly_flags_bad_and_echo_takes():
    sr = 48_000
    assert (
        detect_audio_anomaly(np.zeros(0, dtype=np.float32), sr, "Xin chào") == "empty_or_non_finite"
    )
    assert detect_audio_anomaly(np.zeros(sr, dtype=np.float32), sr, "Xin chào") == "silent"
    assert detect_audio_anomaly(_tone(0.05, sr), sr, "Một câu dài hơn nhiều từ") == "too_short"
    assert detect_audio_anomaly(_tone(10.0, sr), sr, "Cùng xem nha") == "too_long"

    # Clean 1.1s clip for a 3-word phrase -> OK
    assert detect_audio_anomaly(_tone(1.1, sr), sr, "Cùng xem nha!") is None

    # Trailing post-silence echo repetition ("Cùng xem nha! [0.4s silence] Công xem nha!")
    echo = np.concatenate(
        [_tone(0.9, sr), np.zeros(int(0.45 * sr), dtype=np.float32), _tone(0.9, sr)]
    )
    assert detect_audio_anomaly(echo, sr, "Cùng xem nha!") == "trailing_repetition"

    # Two explicit sentences with an expected mid pause should NOT be falsely flagged
    assert detect_audio_anomaly(echo, sr, "Xin chào. Cùng xem nha!") is None


def test_local_synthesizer_retries_on_trailing_repetition_and_writes_pcm16(tmp_path):
    sr = 48_000
    echo = np.concatenate(
        [_tone(0.9, sr), np.zeros(int(0.45 * sr), dtype=np.float32), _tone(0.9, sr)]
    )
    clean = _tone(1.0, sr)

    class FlakyBackend:
        sample_rate = sr

        def __init__(self):
            self.calls: list[tuple[str, str, int | None]] = []

        def synthesize_waveform(self, text: str, voice_name: str, *, seed: int | None = None):
            self.calls.append((text, voice_name, seed))
            return (echo if len(self.calls) == 1 else clean), sr

    backend = FlakyBackend()
    out = tmp_path / "line.wav"
    with LocalViTTSSynthesizer("local:tien-dat", backend=backend) as synth:
        synth.synthesize("Cùng xem nha!", out)

    assert len(backend.calls) == 2
    assert backend.calls[0][1] == "tiendat"
    assert backend.calls[0][2] != backend.calls[1][2]
    assert valid_audio(out)


def test_speech_synthesis_routes_local_engine_and_applies_pronunciation(tmp_path):
    sr = 48_000
    seen_texts: list[str] = []

    class FakeLocalSynth:
        _handles_own_retries = True

        def __init__(self, voice, language="vi", rate_percent=0, pitch_hz=0):
            self.voice = voice
            self.language = language

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def synthesize(self, text: str, output_path):
            seen_texts.append(text)
            import soundfile as sf

            output_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(output_path), _tone(0.8, sr), sr, subtype="PCM_16")
            return output_path

    segments = [
        SubtitleSegment(
            start=0.0, end=2.0, text="Chiếc PCB của HTX rất gọn.", speaker="SPEAKER_00"
        ),
        SubtitleSegment(start=2.1, end=4.0, text="Chạy cực kỳ ổn định.", speaker="SPEAKER_01"),
    ]
    voice_map = _build_speaker_voice_map(segments, "vi", "local:thai-son")
    assert voice_map == {"SPEAKER_00": "local:thai-son", "SPEAKER_01": "local:thai-son"}

    # Legacy non-local voice IDs map safely to default local offline voice
    legacy_map = _build_speaker_voice_map(segments, "vi", "vi-VN-NamMinhNeural")
    assert all(is_local_voice(v) for v in legacy_map.values())
    assert set(legacy_map.values()) == {"local:tien-dat"}

    chain = engine_order(False, voice_map, segments)
    assert chain == ["vieneu"]
    assert (
        rendered_voice_label("vieneu", voice_map.values(), "vi", 8, 0)
        == "Thái Sơn (VieNeu v3 Turbo)"
    )
    assert rendered_voice_label("zerotts", ["local:tien-dat"], "vi", 8, 0) == "Tiến Đạt (ZeroTTS)"

    opts = DubRenderOptions(
        voice="local:thai-son",
        pronunciation={"PCB": "pi xi bi", "HTX": "hát tê ích"},
    )
    clips, ok = synthesize_pass(
        Providers(local=FakeLocalSynth),
        engine="vieneu",
        segments=segments,
        target_language="vi",
        options=opts,
        voice_by_speaker=voice_map,
        segment_dir=tmp_path / "segs",
        cache_dir=tmp_path / "cache",
        abort_on_failure=False,
    )
    assert ok is True
    assert len(clips) == 2
    assert "pi xi bi" in seen_texts[0]
    assert "hát tê ích" in seen_texts[0]


def test_engine_order_rejects_mixed_local_and_cloud_speakers():
    with pytest.raises(ValueError, match="cùng một nhóm giọng offline"):
        engine_order(
            False,
            {"SPEAKER_00": "local:tien-dat", "SPEAKER_01": "vi-VN-NamMinhNeural"},
            [],
        )


def test_builtin_presets_include_offline_voices(tmp_path):
    presets = {item["id"]: item for item in list_presets(tmp_path)}
    assert "htx_tech_review" not in presets
    assert "zh_tech" not in presets
    assert "vi_offline_tiendat" in presets
    assert "vi_offline_thaison" in presets
    assert presets["vi_offline_tiendat"]["options"]["dubbing"]["voice"] == "local:tien-dat"
    assert presets["vi_offline_tiendat"]["options"]["dubbing"]["rate_percent"] == 5
    assert presets["vi_offline_thaison"]["options"]["dubbing"]["voice"] == "local:thai-son"
    assert presets["vi_offline_thaison"]["options"]["dubbing"]["rate_percent"] == 5
    assert presets["vi_offline_tiendat"]["options"]["audio"]["original_volume"] == 0.1
    assert presets["vi_offline_tiendat"]["options"]["audio"]["original_music_volume"] == 1.0
    assert presets["vi_offline_tiendat"]["options"]["subtitle"]["burn_in"] is False


def test_stage_cache_source_key_ignores_download_title_and_keeps_v1_compat(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video-bytes-for-hash")
    cache_root = tmp_path / "stage_cache"
    config = PipelineConfig()
    options_a = normalize_options(
        {
            "execution_mode": "GPU_LOCAL",
            "source": {
                "trim_seconds": None,
                "download": {
                    "url": "https://youtu.be/abc123?si=first",
                    "quality": "1080p",
                    "title": "Old Title’s Mojibake",
                },
            },
        }
    )
    options_b = normalize_options(
        {
            "execution_mode": "GPU_LOCAL",
            "source": {
                "trim_seconds": None,
                "download": {
                    "url": "https://youtu.be/abc123?si=second",
                    "quality": "best",
                    "title": "Clean New Title",
                },
            },
        }
    )

    k1 = resolve_stage_cache_source_key(
        cache_root, video, options_a["source"], config=config, options=options_a
    )
    k2 = resolve_stage_cache_source_key(
        cache_root, video, options_b["source"], config=config, options=options_b
    )
    assert k1 == k2

    # Different trim_seconds still produces a distinct cache key
    options_trim = normalize_options(
        {"execution_mode": "GPU_LOCAL", "source": {"trim_seconds": 60}}
    )
    k_trim = resolve_stage_cache_source_key(
        cache_root, video, options_trim["source"], config=config, options=options_trim
    )
    assert k_trim != k1

    # Backward compatibility: existing legacy source-v1 transcript on disk is reused
    legacy_root = tmp_path / "legacy_cache"
    legacy_source = key("source-v1", file_hash(video), None, options_a["source"]["download"])
    legacy_rec = recognition_key(legacy_source, config, options_a)
    StageCache(legacy_root, legacy_source).save(
        "transcript.json", legacy_rec, {"segments": [], "language": "en"}
    )
    resolved_legacy = resolve_stage_cache_source_key(
        legacy_root, video, options_a["source"], config=config, options=options_a
    )
    assert resolved_legacy == legacy_source
    for uploader in ("Mark Rober", "HTX Studio", None):
        source = {
            **options_a["source"],
            "download": {**options_a["source"]["download"], "uploader": uploader},
        }
        options = {**options_a, "source": source}
        for root, expected in ((cache_root, k1), (legacy_root, legacy_source)):
            assert (
                resolve_stage_cache_source_key(root, video, source, config=config, options=options)
                == expected
            )
        assert source["download"]["uploader"] == uploader
