"""Adapter text-to-speech du phong cuoi dung `gTTS` (Google Translate TTS).

Khong can API key, khong bi gioi han RPM/RPD nhu Gemini TTS va khong bi chan
WebSocket nhu edge-tts. Dung lam luoi an toan (final fallback) trong
`dubbing_workflow.py` de KHONG bao gio bo sot cau thoai thanh khoang lang.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

OUTPUT_SAMPLE_RATE = 24000


class GoogleTranslateTTSSynthesizer:
    def __init__(
        self,
        language: str = "vi",
        pitch_scale: float = 0.84,
        speed_scale: float = 1.14,
    ):
        self._language = language
        self._pitch_scale = pitch_scale
        self._speed_scale = speed_scale

    def __enter__(self) -> GoogleTranslateTTSSynthesizer:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    @property
    def sample_rate(self) -> int:
        return OUTPUT_SAMPLE_RATE

    def synthesize(self, text: str, output_path: Path) -> None:
        from gtts import gTTS

        output_path.parent.mkdir(parents=True, exist_ok=True)
        mp3_path = output_path.with_suffix(".gtts.mp3")
        try:
            gTTS(text=text, lang=self._language).save(str(mp3_path))
            # Chinh cao do va toc do bang rubberband (giu formant tu nhien, tranh duc/o)
            # va fallback ve asetrate neu ban ffmpeg khong co librubberband.
            rb_filter = (
                f"rubberband=pitch={self._pitch_scale:.4f}:"
                f"tempo={self._speed_scale:.4f}:formant=preserved"
            )
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(mp3_path),
                    "-af",
                    rb_filter,
                    "-ar",
                    str(OUTPUT_SAMPLE_RATE),
                    "-ac",
                    "1",
                    str(output_path),
                ],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                atempo = max(0.5, min(2.0, (1.0 / self._pitch_scale) * self._speed_scale))
                af_filter = (
                    f"asetrate={OUTPUT_SAMPLE_RATE}*{self._pitch_scale:.4f},"
                    f"aresample={OUTPUT_SAMPLE_RATE},atempo={atempo:.6f}"
                )
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(mp3_path),
                        "-af",
                        af_filter,
                        "-ar",
                        str(OUTPUT_SAMPLE_RATE),
                        "-ac",
                        "1",
                        str(output_path),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
        finally:
            mp3_path.unlink(missing_ok=True)
