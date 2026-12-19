import numpy as np
import pytest
import soundfile as sf

from pipeline.application import speech_synthesis
from pipeline.application.dubbing_workflow import _build_speaker_voice_map
from pipeline.domain.job_options import normalize_options
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.domain.voice_profiles import HTX_CLEAR_VOICE
from pipeline.infrastructure import edge_tts, gtts_tts
from pipeline.infrastructure.htx_clear import SR, apply_clear_voice


def _tone(path):
    t = np.arange(SR * 2) / SR
    sf.write(path, 0.2 * np.sin(2 * np.pi * 190 * t), SR)


def _frequency(path):
    x, sr = sf.read(path)
    assert len(x) == sr * 2 and sr == SR
    return np.argmax(np.abs(np.fft.rfft(x * np.hanning(len(x))))) / 2


def test_clear_is_deterministic_and_opt_in_for_legacy_jobs(monkeypatch):
    monkeypatch.setenv("TTS_ENGINE", "edge")
    segments = [SubtitleSegment(0, 1, "A", "alice"), SubtitleSegment(1, 2, "B", "bob")]
    voices = _build_speaker_voice_map(segments, "vi", HTX_CLEAR_VOICE)
    assert set(voices.values()) == {HTX_CLEAR_VOICE}
    assert speech_synthesis.engine_order(False, voices, segments, prefer_quality=True) == ["gtts"]
    assert speech_synthesis.engine_order(True, voices, segments) == ["clone"]
    old = normalize_options({"dubbing": {"voice": "vi-preset:tiktok_review", "pitch_hz": 20}})
    assert old["dubbing"]["pitch_hz"] == 20
    assert old["dubbing"]["voice"] == "vi-preset:tiktok_review"
    assert normalize_options({"dubbing": {"target_language": "en"}})["dubbing"]["voice"] is None
    assert HTX_CLEAR_VOICE not in _build_speaker_voice_map(segments, "vi", None).values()


@pytest.mark.parametrize("offset", [-10, 0, 10])
def test_clear_tracks_target_and_keeps_timing(tmp_path, offset):
    path = tmp_path / "voice.wav"
    _tone(path)
    assert apply_clear_voice(path, offset) == pytest.approx(250 + offset, abs=1)
    assert _frequency(path) == pytest.approx(250 + offset, abs=1)


def test_clear_does_not_replace_original_on_cancellation_or_silence(tmp_path):
    path = tmp_path / "silence.wav"
    sf.write(path, np.zeros(SR), SR)
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match="hủy"):
        apply_clear_voice(path, cancel_check=lambda: True)
    assert apply_clear_voice(path) is None
    assert path.read_bytes() == original


def test_preview_uses_the_same_pitch_and_mastering(monkeypatch):
    from pipeline.infrastructure.audio_mixer import HTX_VOICE_FILTER

    def synthesize(self, text, path):
        assert self._pitch_scale == 0.915
        assert self._speed_scale == 1.123
        _tone(path)

    def encode(path, voice_filter):
        assert voice_filter == HTX_VOICE_FILTER
        assert _frequency(path) == pytest.approx(250, abs=1)
        return b"audio"

    monkeypatch.setattr(gtts_tts.GoogleTranslateTTSSynthesizer, "synthesize", synthesize)
    monkeypatch.setattr(edge_tts, "_wav_to_mp3_bytes", encode)
    assert edge_tts.synthesize_sample_with_engine("vi", HTX_CLEAR_VOICE, 8) == (b"audio", "gtts")
