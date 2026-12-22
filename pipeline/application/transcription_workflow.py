"""Orchestrator chinh cua AI pipeline: extract -> denoise -> transcribe -> align
-> diarize -> merge speaker. Moi adapter la context manager, load model khi
enter va giai phong VRAM khi exit (xem infrastructure/gpu.py) - phu hop rang
buoc VRAM han che cua may dev (docs/memory/dev-machine-rtx4050.md).

Pipeline chi phu thuoc vao Protocol (domain/ports.py), khong import truc tiep
thu vien AI o day - adapter that duoc tao qua factory (mac dinh) hoac inject khi
test (xem tests/fakes.py, tests/test_pipeline.py).

LUU Y RUI RO: Phase 1 feasibility spike chua co ket qua do tren may dev that khi
module nay duoc viet (nguoi dung chon lam Phase 2 truoc). Giai phong VRAM trong
CUNG 1 process (gc.collect + torch.cuda.empty_cache) it dam bao hon cach do
subprocess rieng cua Phase 1 - CAN chay thu CLI nay tren may dev that de xac
nhan khong OOM giua cac buoc, dac biet la buoc transcribe (large-v3) roi den
align/diarize. Xem HANDOFF.md muc "Van de dang mo".
"""

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pipeline.application.speaker_merging import merge_speakers
from pipeline.domain.pipeline_contracts import Aligner, Denoiser, Diarizer, Transcriber
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.deepfilternet_denoiser import DeepFilterNetDenoiser
from pipeline.infrastructure.faster_whisper_transcriber import FasterWhisperTranscriber
from pipeline.infrastructure.gpu_guard import gpu_slot
from pipeline.infrastructure.media_audio import extract_audio
from pipeline.infrastructure.pyannote_diarizer import PyannoteDiarizer
from pipeline.infrastructure.whisperx_aligner import WhisperXAligner
from pipeline.pipeline_settings import PipelineConfig


class PipelineStageError(RuntimeError):
    def __init__(self, stage: str, cause: Exception):
        super().__init__(f"Bước xử lý '{stage}' không hoàn tất: {cause}")
        self.stage = stage
        self.cause = cause


@dataclass
class TranscriptionPipeline:
    config: PipelineConfig
    work_dir: Path
    denoiser_factory: Callable[[], Denoiser] | None = None
    transcriber_factory: Callable[[], Transcriber] | None = None
    aligner_factory: Callable[[str], Aligner] | None = None
    diarizer_factory: Callable[[], Diarizer] | None = None

    def __post_init__(self) -> None:
        self._uses_default_denoiser = self.denoiser_factory is None
        self._uses_default_aligner = self.aligner_factory is None
        self.denoiser_factory = self.denoiser_factory or (lambda: DeepFilterNetDenoiser())
        self.transcriber_factory = self.transcriber_factory or (
            lambda: FasterWhisperTranscriber(
                self.config.whisper_model, self.config.whisper_compute_type, self.config.device
            )
        )
        # Nhan ngon ngu luc goi (khong dung config.language tinh) - phai doi
        # den khi transcribe xong moi biet ngon ngu THAT cua audio (xem
        # run() ben duoi va HANDOFF.md).
        self.aligner_factory = self.aligner_factory or (
            lambda language: WhisperXAligner(language, self.config.device)
        )
        self.diarizer_factory = self.diarizer_factory or (
            lambda: PyannoteDiarizer(self.config.hf_token, self.config.device)
        )

    def run(
        self, input_path: Path, on_stage: Callable[[str], None] | None = None
    ) -> tuple[list[SubtitleSegment], str]:
        def notify(name: str) -> None:
            if on_stage is not None:
                on_stage(name)

        self.work_dir.mkdir(parents=True, exist_ok=True)

        raw_audio = self.work_dir / "audio_16k.wav"
        notify("extract_audio")
        self._stage("extract_audio", extract_audio, input_path, raw_audio)

        denoised_audio = self.work_dir / "audio_denoised.wav"
        if self._uses_default_denoiser and not DeepFilterNetDenoiser.is_available():
            shutil.copy(raw_audio, denoised_audio)
            print(
                "[denoise] Bỏ qua khử ồn DeepFilterNet (bản gọn không cài gói df), "
                "dùng trực tiếp âm thanh gốc cho nhận diện lời nói."
            )
        else:
            notify("denoise")
            try:
                with gpu_slot(self.config.device), self.denoiser_factory() as denoiser:
                    self._stage("denoise", denoiser.denoise, raw_audio, denoised_audio)
            except Exception as exc:
                print(f"[denoise] Bước khử ồn DeepFilterNet thất bại ({exc}); dùng âm thanh gốc.")
                shutil.copy(raw_audio, denoised_audio)

        notify("transcribe")
        with gpu_slot(self.config.device), self.transcriber_factory() as transcriber:
            transcript, detected_language = self._stage(
                "transcribe", transcriber.transcribe, denoised_audio
            )
        from pipeline.application.translation_workflow import normalize_language_code

        detected_language = normalize_language_code(detected_language)

        if self._uses_default_aligner and not WhisperXAligner.is_available():
            aligned = [SubtitleSegment(start=t.start, end=t.end, text=t.text) for t in transcript]
        else:
            notify("align")
            try:
                with (
                    gpu_slot(self.config.device),
                    self.aligner_factory(detected_language) as aligner,
                ):
                    aligned = self._stage("align", aligner.align, denoised_audio, transcript)
            except Exception:
                # WhisperX khong co align model san cho moi ngon ngu Whisper co
                # the detect - thay vi lam hong ca job, dung thang timestamp
                # segment-level tu Whisper (khong co word-level refine).
                notify("align_fallback_no_model")
                aligned = [
                    SubtitleSegment(start=t.start, end=t.end, text=t.text) for t in transcript
                ]

        notify("diarize")
        speaker_turns = []
        if self.config.hf_token:
            try:
                with gpu_slot(self.config.device), self.diarizer_factory() as diarizer:
                    speaker_turns = self._stage("diarize", diarizer.diarize, denoised_audio)
            except Exception as exc:
                print(f"[diarize] Bước nhận diện người nói thất bại ({exc}); dùng nhãn mặc định.")
                speaker_turns = []

        notify("merge")
        return merge_speakers(aligned, speaker_turns), detected_language

    @staticmethod
    def _stage(name: str, func: Callable, *args):
        try:
            return func(*args)
        except Exception as exc:
            raise PipelineStageError(name, exc) from exc
