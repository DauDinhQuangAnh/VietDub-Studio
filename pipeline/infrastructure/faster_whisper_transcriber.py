"""Adapter cho Faster-Whisper. Dung vad_filter=True (Silero VAD tich hop san
trong faster-whisper) de loc khoang lang - vi vay pipeline nay KHONG co adapter
Silero VAD rieng (xem quyet dinh trong HANDOFF.md muc "Quyet dinh moi").

model_size/compute_type lay tu PipelineConfig - doi duoc giua dev (vd. "medium")
va production (vd. "large-v3") ma khong sua code, xem config.py va
docs/memory/dev-machine-rtx4050.md (VRAM 6GB khong du cho large-v3 fp16).
"""

import time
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

        t0 = time.monotonic()
        effective_model = self._model_size
        # Khi Docker khong co CUDA (chay CPU), tu dong chon model 'small' int8
        # thay vi 'medium' (1.5GB) de tranh tai cham va treo 15 phut.
        if self._device == "cpu" and effective_model in {"medium", "large-v3", "large-v2"}:
            print(
                f"[stt-gpu] Container chưa có CUDA -> tự chuyển '{effective_model}' sang "
                "'small' (CPU int8) để chạy nhanh gấp 4 lần "
                "(muốn nhanh nhất hãy chọn Dịch vụ đám mây)."
            )
            effective_model = "small"
        print(
            f"[stt-gpu] Đang nạp mô hình Faster-Whisper '{effective_model}' "
            f"trên {self._device.upper()} ({self._compute_type})..."
        )
        try:
            self._model = WhisperModel(
                effective_model, device=self._device, compute_type=self._compute_type
            )
        except Exception as exc:
            if self._device.startswith("cuda"):
                print(f"[stt-gpu] Không thể nạp CUDA ({exc}) -> tự động chuyển sang CPU (int8)...")
                self._device = "cpu"
                self._compute_type = "int8"
                effective_model = "small"
                self._model = WhisperModel(effective_model, device="cpu", compute_type="int8")
            else:
                raise
        print(
            f"[stt-gpu] Đã nạp xong mô hình '{effective_model}' trên {self._device.upper()} "
            f"trong {time.monotonic() - t0:.1f}s."
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._model = None
        release_gpu_memory()

    def transcribe(self, audio_path: Path) -> tuple[list[TranscriptSegment], str]:
        t0 = time.monotonic()
        print(f"[stt-gpu] Bắt đầu nhận diện lời thoại bằng {self._device.upper()}...")
        transcribe_kwargs: dict = {
            "beam_size": 2 if self._device == "cpu" else 5,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 500},
            "language": self._language,
        }
        if self._language == "zh":
            transcribe_kwargs["initial_prompt"] = (
                "以下是普通话科技介绍视频，请使用简体中文和标准标点符号。"
            )
        segments, info = self._model.transcribe(str(audio_path), **transcribe_kwargs)
        result: list[TranscriptSegment] = []
        for idx, seg in enumerate(segments, start=1):
            result.append(TranscriptSegment(start=seg.start, end=seg.end, text=seg.text))
            if idx % 20 == 0:
                print(
                    f"[stt-gpu] Đã nhận diện {idx} câu "
                    f"(đến {seg.end:.1f}s / ngôn ngữ: {info.language})..."
                )
        print(
            f"[stt-gpu] Hoàn tất nhận diện {len(result)} câu "
            f"(ngôn ngữ: {info.language}) trong {time.monotonic() - t0:.1f}s."
        )
        return result, info.language
