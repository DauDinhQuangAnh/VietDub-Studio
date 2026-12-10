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
    def __init__(self, language: str = "vi"):
        self._language = language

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
            # Ha cao do xuong tong nam tram (~0.84x) nhung giu nguyen toc do doc
            # (atempo = 1/0.84) de giong du phong van dong nhat tong nam.
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(mp3_path),
                "-af",
                f"asetrate={OUTPUT_SAMPLE_RATE}*0.84,aresample={OUTPUT_SAMPLE_RATE},atempo=1.190476",
                "-ar",
                str(OUTPUT_SAMPLE_RATE),
                "-ac",
                "1",
                str(output_path),
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True)
        finally:
            mp3_path.unlink(missing_ok=True)
