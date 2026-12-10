"""Adapter cho Faster-Whisper. Dung vad_filter=True (Silero VAD tich hop san
trong faster-whisper) de loc khoang lang - vi vay pipeline nay KHONG co adapter
Silero VAD rieng (xem quyet dinh trong HANDOFF.md muc "Quyet dinh moi").

model_size/compute_type lay tu PipelineConfig - doi duoc giua dev (vd. "medium")
va production (vd. "large-v3") ma khong sua code, xem config.py va
docs/memory/dev-machine-rtx4050.md (VRAM 6GB khong du cho large-v3 fp16).
"""

from pathlib import Path

from pipeline.domain.subtitle_types import TranscriptSegment
from pipeline.infrastructure.gpu_memory import release_gpu_memory


class FasterWhisperTranscriber:
    def __init__(
        self, model_size: str, compute_type: str, device: str, language: str | None = None
    ):
        self._model_size = model_size
        self._compute_type = compute_type
        self._device = device
        # None = auto-detect (mac dinh); set khi nguoi dung ep cung ngon ngu
        # nguon o buoc Nguon cua wizard Upload (video ngon ngu hiem/lan tieng
        # ma auto-detect hay doan sai).
        self._language = language
        self._model = None

    def __enter__(self) -> "FasterWhisperTranscriber":
        from faster_whisper import WhisperModel

        self._model = WhisperModel(
            self._model_size, device=self._device, compute_type=self._compute_type
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._model = None
        release_gpu_memory()

    def transcribe(self, audio_path: Path) -> tuple[list[TranscriptSegment], str]:
        # KHONG truyen `language=` - de Faster-Whisper tu auto-detect ngon
        # ngu that cua audio (co the khac PIPELINE_LANGUAGE trong .env, vd.
        # video nguon tieng Anh nhung PIPELINE_LANGUAGE=vi de dinh huong dich
        # cuoi cung sang tieng Viet). `info.language` duoc tra ve cho cac
        # buoc sau (align/dich) dung ngon ngu THAT, xem HANDOFF.md.
        transcribe_kwargs: dict = {
            "beam_size": 5,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 500},
            "language": self._language,
        }
        if self._language == "zh":
            transcribe_kwargs["initial_prompt"] = (
                "以下是普通话科技介绍视频，请使用简体中文和标准标点符号。"
            )
        segments, info = self._model.transcribe(str(audio_path), **transcribe_kwargs)
        result = [TranscriptSegment(start=s.start, end=s.end, text=s.text) for s in segments]
        return result, info.language
