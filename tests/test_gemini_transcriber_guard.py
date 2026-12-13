"""Unit tests cho co che chong mat doan STT (empty chunk guard & recursive half-split)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from pipeline.infrastructure.gemini_transcriber import (
    GeminiTranscriber,
    _build_transcribe_prompt,
    _estimate_active_speech_seconds,
)


def _write_speech_like_wav(path: Path, duration_sec: float = 30.0, sr: int = 16000) -> None:
    t = np.linspace(0.0, duration_sec, int(sr * duration_sec), endpoint=False, dtype=np.float32)
    # 440Hz tone modulated as active speech across the full clip
    signal = 0.15 * np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
    sf.write(str(path), signal, sr)


def test_estimate_active_speech_seconds_detects_speech_vs_silence(tmp_path: Path) -> None:
    speech_wav = tmp_path / "speech.wav"
    silent_wav = tmp_path / "silent.wav"
    _write_speech_like_wav(speech_wav, duration_sec=10.0)
    sf.write(str(silent_wav), np.zeros(16000 * 10, dtype=np.float32), 16000)

    assert _estimate_active_speech_seconds(speech_wav, 0.0, 10.0) > 9.0
    assert _estimate_active_speech_seconds(silent_wav, 0.0, 10.0) == 0.0


def test_auto_detect_prompt_preserves_tech_terms() -> None:
    prompt = _build_transcribe_prompt(None, 60.0)
    assert "AI Agent" in prompt
    assert "LLM" in prompt
    assert "do not skip the opening seconds" in prompt


def test_empty_chunk_response_retries_with_next_model(tmp_path: Path) -> None:
    tr = GeminiTranscriber(language=None, api_key="key1", model="gemini-3-flash-preview")
    calls: list[str] = []

    def fake_call(_prompt: str, _mp3: bytes, *, api_key=None, model=None) -> str:
        calls.append(str(model))
        if len(calls) == 1:
            return json.dumps({"language": "zh", "segments": []})
        return json.dumps(
            {
                "language": "zh",
                "segments": [
                    {"start": 0.2, "end": 12.0, "text": "AI Agent 是什么？"},
                    {"start": 12.2, "end": 28.5, "text": "今天我们用五分钟讲清楚。"},
                ],
            }
        )

    with patch.object(tr, "_call_api", side_effect=fake_call):
        segs, lang = tr._transcribe_chunk(
            b"fake-mp3", offset_sec=0.0, chunk_duration=30.0, active_speech_sec=25.0
        )

    assert len(calls) == 2
    assert calls[0] != calls[1]
    assert len(segs) == 2
    assert segs[0].start == 0.2
    assert lang == "zh"


def test_under_covered_chunk_splits_in_half_and_recovers(tmp_path: Path) -> None:
    wav = tmp_path / "full.wav"
    _write_speech_like_wav(wav, duration_sec=40.0)
    tr = GeminiTranscriber(language="zh", api_key="key1", model="gemini-3-flash-preview")

    def fake_extract(_src: Path, out_mp3: Path, _start: float, _dur: float) -> None:
        out_mp3.write_bytes(b"mp3")

    def fake_chunk(
        _mp3: bytes, offset_sec: float, chunk_duration: float, active_speech_sec: float = 0.0
    ):
        # Simulate full 40s chunk returning empty, while 20s sub-chunks succeed
        if chunk_duration > 25.0:
            return [], "zh"
        from pipeline.domain.subtitle_types import TranscriptSegment

        return (
            [
                TranscriptSegment(
                    start=offset_sec + 0.5,
                    end=offset_sec + chunk_duration - 0.5,
                    text=f"Chunk at {offset_sec:.0f}s",
                )
            ],
            "zh",
        )

    with (
        patch(
            "pipeline.infrastructure.gemini_transcriber._extract_mp3_chunk",
            side_effect=fake_extract,
        ),
        patch.object(tr, "_transcribe_chunk", side_effect=fake_chunk),
    ):
        segs, lang = tr._transcribe_range(wav, 0.0, 40.0, "000", allow_split=True)

    assert len(segs) == 2
    assert segs[0].start == 0.5
    assert segs[1].start == 20.5
    assert lang == "zh"
