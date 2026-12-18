"""Adapter text-to-speech du phong cuoi dung `gTTS` (Google Translate TTS).

Khong can API key, khong bi gioi han RPM/RPD nhu Gemini TTS va khong bi chan
WebSocket nhu edge-tts. Dung lam luoi an toan (final fallback) trong
`dubbing_workflow.py` de KHONG bao gio bo sot cau thoai thanh khoang lang.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

OUTPUT_SAMPLE_RATE = 24000
# rubberband mac dinh dich formant theo cao do: ha 0.70 la formant cung -30%, giong nghe duc,
# o va "keo bang" (job 8de8ad94: 148 Hz, trong tam pho 863 Hz). Giong nu -> nam tu nhien chi can
# formant -12%: tang 1 ha cao do giu formant, tang 2 ha ca formant toi MIN_FORMANT_SCALE.
MIN_FORMANT_SCALE = 0.88
# Sau khi ha ve giong nam: tang do ro chu (~3 kHz) va cat u tram duoi 90 Hz.
MALE_CLARITY_FILTER = "equalizer=f=3000:t=q:w=1.0:g=4,highpass=f=90"
# Nam trong khoa cache clip gTTS (va speech_key khi gTTS la engine chinh): doi tong thi tao lai.
GTTS_TONE_PROFILE = "tone-v3"


def build_voice_filter(pitch_scale: float, speed_scale: float) -> str:
    """Bo loc ffmpeg doi cao do/toc do cho gTTS. Ha sau hon MIN_FORMANT_SCALE thi formant chi
    ha toi MIN_FORMANT_SCALE (giong nam tu nhien, ro chu); con lai giu cach cu (1 tang)."""
    formant = max(pitch_scale, MIN_FORMANT_SCALE)
    if formant == pitch_scale:
        filters = f"rubberband=pitch={pitch_scale:.4f}:tempo={speed_scale:.4f}"
        return f"{filters},{MALE_CLARITY_FILTER}" if pitch_scale < 1 else filters
    return (
        f"rubberband=pitch={pitch_scale / formant:.4f}:formant=preserved,"
        f"rubberband=pitch={formant:.4f}:tempo={speed_scale:.4f},{MALE_CLARITY_FILTER}"
    )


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
            gTTS(text=text, lang=self._language, timeout=(5, 20)).save(str(mp3_path))
            # Chinh cao do va toc do bang rubberband (formant chi ha toi da 12%, tranh duc/o)
            # va fallback ve asetrate neu ban ffmpeg khong co librubberband.
            rb_filter = build_voice_filter(self._pitch_scale, self._speed_scale)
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
