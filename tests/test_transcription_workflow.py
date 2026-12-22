"""Test orchestration logic cua TranscriptionPipeline bang fake adapter (khong
can torch/faster-whisper/whisperx/pyannote/deepfilternet cai that)."""

from pathlib import Path

import pytest

from pipeline.application.transcription_workflow import PipelineStageError, TranscriptionPipeline
from pipeline.pipeline_settings import PipelineConfig
from tests.fakes import FakeAligner, FakeDenoiser, FakeDiarizer, FakeTranscriber


def _fake_extract_audio(input_path: Path, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(b"fake-raw-audio")


def _make_pipeline(tmp_path: Path, transcriber_factory=None) -> TranscriptionPipeline:
    return TranscriptionPipeline(
        # hf_token can duoc set de pipeline.run() thuc su goi diarizer_factory
        # (xem application/pipeline.py) - thieu no se am tham bo qua diarization
        # va lam FakeDiarizer ben duoi khong bao gio duoc goi.
        config=PipelineConfig(hf_token="fake-token"),
        work_dir=tmp_path / "work",
        denoiser_factory=lambda: FakeDenoiser(),
        transcriber_factory=transcriber_factory or (lambda: FakeTranscriber()),
        aligner_factory=lambda language: FakeAligner(),
        diarizer_factory=lambda: FakeDiarizer(),
    )


def test_run_merges_speaker_into_segments(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.extract_audio", _fake_extract_audio
    )
    pipeline = _make_pipeline(tmp_path)

    result, detected_language = pipeline.run(tmp_path / "input.mp4")

    assert [seg.speaker for seg in result] == ["SPEAKER_00", "SPEAKER_01"]
    assert result[0].text == "Xin chao"
    assert detected_language == "vi"


def test_run_without_hf_token_skips_diarization(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.extract_audio", _fake_extract_audio
    )
    pipeline = TranscriptionPipeline(
        config=PipelineConfig(hf_token=None),
        work_dir=tmp_path / "work",
        denoiser_factory=lambda: FakeDenoiser(),
        transcriber_factory=lambda: FakeTranscriber(),
        aligner_factory=lambda language: FakeAligner(),
    )

    result, _detected_language = pipeline.run(tmp_path / "input.mp4")

    assert [seg.speaker for seg in result] == [None, None]


def test_stage_failure_wrapped_in_pipeline_stage_error(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.extract_audio", _fake_extract_audio
    )

    class BrokenTranscriber(FakeTranscriber):
        def transcribe(self, audio_path):
            raise RuntimeError("model download failed")

    pipeline = _make_pipeline(tmp_path, transcriber_factory=lambda: BrokenTranscriber())

    with pytest.raises(PipelineStageError) as exc_info:
        pipeline.run(tmp_path / "input.mp4")

    assert exc_info.value.stage == "transcribe"


def test_run_invokes_on_stage_callback_in_order(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.extract_audio", _fake_extract_audio
    )
    pipeline = _make_pipeline(tmp_path)
    stages: list[str] = []

    pipeline.run(tmp_path / "input.mp4", on_stage=stages.append)

    assert stages == ["extract_audio", "denoise", "transcribe", "align", "diarize", "merge"]


def test_skips_optional_denoise_and_align_when_packages_unavailable(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.extract_audio", _fake_extract_audio
    )
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.DeepFilterNetDenoiser.is_available",
        staticmethod(lambda: False),
    )
    monkeypatch.setattr(
        "pipeline.application.transcription_workflow.WhisperXAligner.is_available",
        staticmethod(lambda: False),
    )
    pipeline = TranscriptionPipeline(
        config=PipelineConfig(hf_token=None),
        work_dir=tmp_path / "work",
        transcriber_factory=lambda: FakeTranscriber(),
    )
    stages: list[str] = []
    result, detected = pipeline.run(tmp_path / "input.mp4", on_stage=stages.append)

    assert detected == "vi"
    assert len(result) == 2
    assert "denoise" not in stages
    assert "align_fallback_no_model" not in stages
    assert (tmp_path / "work" / "audio_denoised.wav").read_bytes() == b"fake-raw-audio"
    out = capsys.readouterr().out
    assert "thất bại" not in out
    assert "Bỏ qua khử ồn DeepFilterNet" in out
