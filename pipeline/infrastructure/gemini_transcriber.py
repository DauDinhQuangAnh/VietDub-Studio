"""Cloud-based Speech-To-Text adapter using Google Gemini multimodal audio API.

Cho phep nhan dien giong noi (kem timestamp + dau cau chinh xac) chi bang
`GEMINI_API_KEY` san co, KHONG can GROQ_API_KEY va KHONG can GPU/ctranslate2
local. Audio dai duoc tu dong cat thanh cac chunk 3 phut (nen MP3 16kHz mono
48kbps, ~1 MB/chunk) de giu timestamp chinh xac va tranh timeout tren video dai
(5p - 20p).
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.request
from contextlib import suppress
from pathlib import Path

from pipeline.domain.subtitle_types import TranscriptSegment
from pipeline.infrastructure.audio_timing import probe_duration_seconds
from pipeline.infrastructure.gemini_translator import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_API_URL,
    LANGUAGE_NAMES,
    MAX_ATTEMPTS,
    RETRY_BACKOFF_SECONDS,
)

CHUNK_DURATION_SECONDS = 180.0  # 3 phut/chunk de timestamp khong bi troi
TRANSCRIBE_TIMEOUT_SECONDS = 180


def _build_transcribe_prompt(language: str | None, chunk_duration: float) -> str:
    lang_hint = ""
    if language:
        lang_name = LANGUAGE_NAMES.get(language, language)
        lang_hint = f"The audio language is {lang_name} ({language}). "
    if language == "zh":
        lang_hint += (
            "Output Simplified Chinese with proper punctuation (。！？，), and keep "
            "English technical terms/brands (e.g., AI, GPU, CPU, NVIDIA, Microsoft, "
            "Google, HBM, 3nm, API, LLM) in their original English form. "
        )
    return (
        "You are a precise audio transcription engine for video subtitles.\n"
        f"{lang_hint}"
        f"This audio clip is {chunk_duration:.1f} seconds long.\n"
        "Transcribe all spoken speech into chronological subtitle segments (1 short sentence "
        "or natural clause per segment, typically 2-7 seconds each).\n"
        "Return ONLY a JSON object with this exact schema:\n"
        '{"language": "<ISO 639-1 code like zh, en, vi>", '
        '"segments": [{"start": 0.0, "end": 3.5, "text": "..."}]}\n'
        "Rules: start and end must be numbers in seconds within "
        f"[0, {chunk_duration:.1f}], strictly non-decreasing, no overlapping text, "
        "do not translate, do not hallucinate speech during silence."
    )


def _extract_mp3_chunk(
    audio_path: Path, out_mp3: Path, start_sec: float, duration_sec: float
) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start_sec:.3f}",
        "-t",
        f"{duration_sec:.3f}",
        "-i",
        str(audio_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "48k",
        str(out_mp3),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def _parse_transcribe_response(
    raw: str, offset_sec: float, chunk_duration: float, fallback_language: str
) -> tuple[list[TranscriptSegment], str]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
        cleaned = cleaned.strip()

    parsed = json.loads(cleaned)
    if isinstance(parsed, list):
        raw_segments = parsed
        detected = fallback_language
    elif isinstance(parsed, dict):
        raw_segments = parsed.get("segments") or []
        detected = str(parsed.get("language") or fallback_language).strip().lower()
    else:
        raise ValueError("Phản hồi Gemini transcribe không đúng định dạng JSON.")

    result: list[TranscriptSegment] = []
    for item in raw_segments:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        start = max(0.0, min(float(item.get("start", 0.0)), chunk_duration))
        end = max(start + 0.1, min(float(item.get("end", start + 1.0)), chunk_duration))
        result.append(
            TranscriptSegment(
                start=round(offset_sec + start, 3),
                end=round(offset_sec + end, 3),
                text=text,
            )
        )
    return result, detected


class GeminiTranscriber:
    def __init__(
        self,
        language: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self._api_key:
            raise ValueError("Chưa cấu hình GEMINI_API_KEY (xem .env.example)")
        self._model = model or os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._language = language

    def __enter__(self) -> GeminiTranscriber:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def transcribe(self, audio_path: Path) -> tuple[list[TranscriptSegment], str]:
        total_duration = probe_duration_seconds(audio_path)
        all_segments: list[TranscriptSegment] = []
        detected_language = self._language or "zh"

        offset = 0.0
        chunk_idx = 0
        while offset < total_duration:
            chunk_dur = min(CHUNK_DURATION_SECONDS, total_duration - offset)
            if chunk_dur < 0.2:
                break
            temp_mp3 = audio_path.parent / f"_gemini_asr_{audio_path.stem}_{chunk_idx:03d}.mp3"
            try:
                _extract_mp3_chunk(audio_path, temp_mp3, offset, chunk_dur)
                mp3_bytes = temp_mp3.read_bytes()
                segs, lang = self._transcribe_chunk(mp3_bytes, offset, chunk_dur)
                all_segments.extend(segs)
                if chunk_idx == 0 and lang:
                    detected_language = lang
            finally:
                with suppress(OSError):
                    temp_mp3.unlink()
            offset += chunk_dur
            chunk_idx += 1

        return all_segments, detected_language

    def _transcribe_chunk(
        self, mp3_bytes: bytes, offset_sec: float, chunk_duration: float
    ) -> tuple[list[TranscriptSegment], str]:
        prompt = _build_transcribe_prompt(self._language, chunk_duration)
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                raw = self._call_api(prompt, mp3_bytes)
                return _parse_transcribe_response(
                    raw,
                    offset_sec=offset_sec,
                    chunk_duration=chunk_duration,
                    fallback_language=self._language or "zh",
                )
            except Exception as exc:
                last_error = exc
                if attempt < MAX_ATTEMPTS:
                    time.sleep(RETRY_BACKOFF_SECONDS * attempt)
        raise RuntimeError(f"Gemini nhận diện giọng nói thất bại: {last_error}")

    def _call_api(self, prompt: str, mp3_bytes: bytes) -> str:
        encoded_audio = base64.b64encode(mp3_bytes).decode("ascii")
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": "audio/mpeg", "data": encoded_audio}},
                    ]
                }
            ],
            "generationConfig": {"response_mime_type": "application/json", "temperature": 0.0},
        }
        request = urllib.request.Request(
            GEMINI_API_URL.format(model=self._model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TRANSCRIBE_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload["candidates"][0]["content"]["parts"][0]["text"]
