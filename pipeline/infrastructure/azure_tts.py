"""Azure AI Speech (API chinh thuc cua Microsoft) doc cung giong Neural voi Edge TTS.

Edge TTS la endpoint khong chinh thuc: khi backend giong vi-VN qua tai, Microsoft dong
WebSocket 1006 hang loat. Azure Speech dung cung giong (`vi-VN-NamMinhNeural`) va cung SSML
prosody (rate %, pitch Hz) nen am thanh giong het Edge, nhung qua REST co khoa va han muc ro
rang (goi F0 mien phi 0,5 trieu ky tu Neural moi thang). Chi bat khi `.env` co
`AZURE_SPEECH_KEY` va `AZURE_SPEECH_REGION`.

Chi dung thu vien chuan (urllib), khong can SDK.
"""

from __future__ import annotations

import io
import os
import time
import urllib.error
import urllib.request
import wave
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from pipeline.infrastructure.edge_tts import (
    OUTPUT_SAMPLE_RATE,
    _format_pitch,
    _format_rate,
    edge_voice_for,
    resolve_voice_profile,
)

AZURE_TTS_OUTPUT_FORMAT = "riff-24khz-16bit-mono-pcm"
AZURE_TTS_TIMEOUT_SECONDS = 30.0
# Nghi giua cac lan thu lai khi gap 429/5xx/mat mang (4 lan goi moi cau).
AZURE_RETRY_DELAYS = (1.0, 3.0, 8.0)
# Retry-After cua Azure dai hon muc nay thi bo cau (de chuoi engine chuyen tiep), khong treo job.
MAX_RETRY_AFTER_SECONDS = 60.0
AZURE_USER_AGENT = "VietDubStudio"
ERROR_DETAIL_CHARS = 160

# Tach rieng de test gia lap thoi gian.
_sleep = time.sleep


class AzureSpeechRejectedError(RuntimeError):
    """Azure tu choi yeu cau (khoa/vung sai, het han muc, SSML loi): thu lai vo ich."""


def azure_speech_config() -> tuple[str, str] | None:
    """(khoa, vung) tu bien moi truong; None khi chua cau hinh du ca hai."""
    key = os.environ.get("AZURE_SPEECH_KEY", "").strip()
    region = os.environ.get("AZURE_SPEECH_REGION", "").strip().lower()
    if not key or not region:
        return None
    return key, region


def azure_tts_endpoint(region: str) -> str:
    return f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"


def _voice_locale(voice: str) -> str:
    parts = voice.split("-")
    return "-".join(parts[:2]) if len(parts) >= 2 else "en-US"


def build_ssml(text: str, voice: str, rate: str, pitch: str) -> str:
    """SSML giong edge-tts gui len (prosody rate/pitch), da escape noi dung."""
    return (
        "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
        f"xml:lang={quoteattr(_voice_locale(voice))}>"
        f"<voice name={quoteattr(voice)}>"
        f"<prosody rate={quoteattr(rate)} pitch={quoteattr(pitch)}>{escape(text)}</prosody>"
        "</voice></speak>"
    )


def _retry_after_seconds(exc: urllib.error.HTTPError) -> float | None:
    value = exc.headers.get("Retry-After") if exc.headers is not None else None
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def _http_detail(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", "replace")
    except Exception:
        body = ""
    detail = " ".join(f"HTTP {exc.code} {body}".split())
    return detail[:ERROR_DETAIL_CHARS]


def _wav_bytes_ok(data: bytes) -> bool:
    try:
        with wave.open(io.BytesIO(data), "rb") as stream:
            return stream.getnframes() > 0 and stream.getframerate() == OUTPUT_SAMPLE_RATE
    except (EOFError, wave.Error):
        return False


class AzureSpeechSynthesizer:
    """Cung giao dien voi EdgeTTSSynthesizer: `synthesize(text, path)` ghi WAV 24 kHz mono."""

    # Adapter tu thu lai (429/5xx/mang) nen tang ngoai khong lap them.
    _handles_own_retries = True

    def __init__(
        self,
        language: str,
        voice: str | None = None,
        rate_percent: int = 0,
        pitch_hz: int = 0,
        *,
        api_key: str | None = None,
        region: str | None = None,
    ):
        config = azure_speech_config()
        self._key = api_key or (config[0] if config else "")
        self._region = (region or (config[1] if config else "")).strip().lower()
        if not self._key or not self._region:
            raise RuntimeError(
                "Chưa cấu hình Azure Speech (thiếu AZURE_SPEECH_KEY hoặc AZURE_SPEECH_REGION)."
            )
        # Cung cach giai giong voi Edge: preset HTX -> NamMinh + offset, `gemini:*` -> NamMinh.
        resolved_voice, eff_rate, eff_pitch, _, _ = resolve_voice_profile(
            edge_voice_for(voice, language), rate_percent, pitch_hz
        )
        self._voice = resolved_voice
        self._rate = _format_rate(eff_rate)
        self._pitch = _format_pitch(eff_pitch)

    def __enter__(self) -> AzureSpeechSynthesizer:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    @property
    def sample_rate(self) -> int:
        return OUTPUT_SAMPLE_RATE

    def _request(self, ssml: str) -> bytes:
        request = urllib.request.Request(
            azure_tts_endpoint(self._region),
            data=ssml.encode("utf-8"),
            method="POST",
            headers={
                "Ocp-Apim-Subscription-Key": self._key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": AZURE_TTS_OUTPUT_FORMAT,
                "User-Agent": AZURE_USER_AGENT,
            },
        )
        with urllib.request.urlopen(request, timeout=AZURE_TTS_TIMEOUT_SECONDS) as response:
            return response.read()

    def synthesize(self, text: str, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        ssml = build_ssml(text, self._voice, self._rate, self._pitch)
        attempts = len(AZURE_RETRY_DELAYS) + 1
        last_error = "không rõ lỗi"
        for attempt in range(1, attempts + 1):
            wait = AZURE_RETRY_DELAYS[attempt - 1] if attempt < attempts else 0.0
            try:
                data = self._request(ssml)
                if not _wav_bytes_ok(data):
                    raise RuntimeError("Azure Speech trả về âm thanh rỗng hoặc sai định dạng.")
                tmp_path = output_path.with_suffix(".azure.tmp")
                tmp_path.write_bytes(data)
                os.replace(tmp_path, output_path)
                return
            except urllib.error.HTTPError as exc:
                last_error = _http_detail(exc)
                if exc.code in (400, 401, 403, 404):
                    hint = (
                        "kiểm tra AZURE_SPEECH_KEY, AZURE_SPEECH_REGION và hạn mức tháng"
                        if exc.code in (401, 403, 404)
                        else "nội dung SSML hoặc tên giọng không hợp lệ"
                    )
                    raise AzureSpeechRejectedError(
                        f"Azure Speech từ chối yêu cầu (HTTP {exc.code}): {hint}."
                    ) from exc
                if exc.code == 429:
                    retry_after = _retry_after_seconds(exc)
                    if retry_after is not None:
                        if retry_after > MAX_RETRY_AFTER_SECONDS:
                            raise RuntimeError(
                                "Azure Speech giới hạn tốc độ, hẹn thử lại sau "
                                f"{retry_after:.0f} giây -> bỏ qua để chuyển giọng dự phòng."
                            ) from exc
                        wait = max(wait, retry_after)
            except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
                last_error = " ".join(f"{type(exc).__name__}: {exc}".split())[:ERROR_DETAIL_CHARS]
            if attempt < attempts:
                print(
                    f"[tts] Azure Speech lỗi ({last_error}), thử lại sau {wait:.0f} giây "
                    f"({attempt}/{attempts - 1})..."
                )
                _sleep(wait)
        raise RuntimeError(f"Azure Speech thất bại sau {attempts} lần thử: {last_error}")
