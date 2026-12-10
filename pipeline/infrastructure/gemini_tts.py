"""Adapter text-to-speech dung Google Gemini TTS (`gemini-3.1-flash-tts-preview`).

Tra ve PCM 16-bit mono 24kHz (`audio/l16; rate=24000; channels=1`), khop truc
tiep voi `OUTPUT_SAMPLE_RATE = 24000` cua pipeline nen ghi thang ra WAV bang
stdlib `wave` (khong can subprocess ffmpeg). Dung lam fallback tu dong khi
`edge-tts` bi Microsoft chan (`NoAudioReceived`) hoac khi nguoi dung chi co
`GEMINI_API_KEY`.
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from pipeline.infrastructure.gemini_translator import GEMINI_API_URL

DEFAULT_GEMINI_TTS_MODEL = "gemini-3.1-flash-tts-preview"
OUTPUT_SAMPLE_RATE = 24000
MAX_TTS_ATTEMPTS = 3
TTS_TIMEOUT_SECONDS = 45

# Chi dung giong nam (uu tien giong nam toan he thong)
_VOICE_MAP = {
    "vi-VN-NamMinhNeural": "Charon",
    "en-US-AndrewMultilingualNeural": "Fenrir",
    "en-US-BrianMultilingualNeural": "Orus",
}


def resolve_gemini_voice(edge_voice: str | None) -> str:
    if edge_voice and edge_voice in _VOICE_MAP:
        return _VOICE_MAP[edge_voice]
    return "Charon"


class GeminiTTSSynthesizer:
    def __init__(
        self,
        voice: str = "Charon",
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self._api_key:
            raise ValueError("Chưa cấu hình GEMINI_API_KEY.")
        self._voice = voice
        self._model = model or os.environ.get("GEMINI_TTS_MODEL", DEFAULT_GEMINI_TTS_MODEL)

    def __enter__(self) -> GeminiTTSSynthesizer:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    @property
    def sample_rate(self) -> int:
        return OUTPUT_SAMPLE_RATE

    def synthesize(self, text: str, output_path: Path) -> None:
        last_error: Exception | None = None
        for attempt in range(1, MAX_TTS_ATTEMPTS + 1):
            try:
                pcm_bytes = self._call_api(text)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with wave.open(str(output_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)  # 16-bit PCM
                    wf.setframerate(OUTPUT_SAMPLE_RATE)
                    wf.writeframes(pcm_bytes)
                return
            except urllib.error.HTTPError as exc:
                last_error = exc
                wait = 5.0 * attempt if exc.code == 429 else 2.0 * attempt
                if attempt < MAX_TTS_ATTEMPTS:
                    time.sleep(wait)
            except Exception as exc:
                last_error = exc
                if attempt < MAX_TTS_ATTEMPTS:
                    time.sleep(2.0 * attempt)
        raise RuntimeError(f"Gemini TTS thất bại sau {MAX_TTS_ATTEMPTS} lần thử: {last_error}")

    def _call_api(self, text: str) -> bytes:
        body = {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self._voice}}
                },
            },
        }
        request = urllib.request.Request(
            GEMINI_API_URL.format(model=self._model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TTS_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        part = payload["candidates"][0]["content"]["parts"][0]["inlineData"]
        return base64.b64decode(part["data"])
