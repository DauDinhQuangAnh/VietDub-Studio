"""Azure AI Speech: cung giong/prosody voi Edge, thu lai 429/5xx co log, khong lo khoa.
Khong goi mang: `urllib.request.urlopen` va sleep deu duoc gia lap."""

import io
import urllib.error
import wave
from email.message import Message

import pytest

import pipeline.infrastructure.azure_tts as azure_module
from pipeline.application.speech_synthesis import engine_order
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.azure_tts import (
    AzureSpeechRejectedError,
    AzureSpeechSynthesizer,
    azure_speech_config,
    build_ssml,
)
from pipeline.infrastructure.edge_tts import EdgeTTSSynthesizer

FAKE_KEY = "azure-test-key-123"


def _riff(seconds: float = 0.4, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(bytes(int(rate * 2 * seconds)))
    return buf.getvalue()


def _http_error(code: int, headers: dict | None = None) -> urllib.error.HTTPError:
    msg = Message()
    for name, value in (headers or {}).items():
        msg[name] = value
    return urllib.error.HTTPError("https://x", code, "err", msg, io.BytesIO(b"{}"))


class FakeAzure:
    def __init__(self, results):
        self.results = list(results)
        self.requests = []

    def urlopen(self, request, timeout):
        self.requests.append(request)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return None

        return Response(result)


@pytest.fixture
def azure_env(monkeypatch):
    monkeypatch.setenv("AZURE_SPEECH_KEY", FAKE_KEY)
    monkeypatch.setenv("AZURE_SPEECH_REGION", "SoutheastAsia")
    sleeps: list[float] = []
    monkeypatch.setattr(azure_module, "_sleep", sleeps.append)
    return sleeps


def _install(monkeypatch, results) -> FakeAzure:
    fake = FakeAzure(results)
    monkeypatch.setattr(azure_module.urllib.request, "urlopen", fake.urlopen)
    return fake


def test_config_needs_key_and_region(monkeypatch):
    assert azure_speech_config() is None
    monkeypatch.setenv("AZURE_SPEECH_KEY", FAKE_KEY)
    assert azure_speech_config() is None
    monkeypatch.setenv("AZURE_SPEECH_REGION", " SoutheastAsia ")
    assert azure_speech_config() == (FAKE_KEY, "southeastasia")
    with pytest.raises(RuntimeError, match="AZURE_SPEECH_REGION"):
        monkeypatch.delenv("AZURE_SPEECH_REGION")
        AzureSpeechSynthesizer("vi")


def test_ssml_escapes_text_and_uses_voice_locale():
    ssml = build_ssml('Tom & Jerry <3 "hay"', "vi-VN-NamMinhNeural", "+8%", "+10Hz")
    assert 'xml:lang="vi-VN"' in ssml and 'name="vi-VN-NamMinhNeural"' in ssml
    assert 'rate="+8%" pitch="+10Hz"' in ssml
    assert "Tom &amp; Jerry &lt;3" in ssml and "<3" not in ssml


@pytest.mark.parametrize(
    "voice", ["vi-preset:tiktok_review", "vi-VN-NamMinhNeural", "gemini:Fenrir", None]
)
def test_same_voice_and_prosody_as_edge(azure_env, voice):
    azure = AzureSpeechSynthesizer("vi", voice=voice, rate_percent=8, pitch_hz=10)
    edge = EdgeTTSSynthesizer("vi", voice=voice, rate_percent=8, pitch_hz=10)
    assert (azure._voice, azure._rate, azure._pitch) == (edge._voice, edge._rate, edge._pitch)
    assert azure._voice == "vi-VN-NamMinhNeural"


def test_synthesize_posts_ssml_and_writes_wav(azure_env, monkeypatch, tmp_path):
    fake = _install(monkeypatch, [_riff()])
    out = tmp_path / "clip.wav"
    with AzureSpeechSynthesizer("vi", voice="vi-preset:tiktok_review", pitch_hz=10) as tts:
        tts.synthesize("Lấy nước, nhận điểm.", out)

    req = fake.requests[0]
    assert req.full_url == ("https://southeastasia.tts.speech.microsoft.com/cognitiveservices/v1")
    assert req.get_header("Ocp-apim-subscription-key") == FAKE_KEY
    assert req.get_header("X-microsoft-outputformat") == "riff-24khz-16bit-mono-pcm"
    assert "Lấy nước, nhận điểm." in req.data.decode("utf-8")
    with wave.open(str(out), "rb") as wav:
        assert wav.getframerate() == 24000 and wav.getnframes() > 0
    assert azure_env == []


def test_rate_limit_waits_retry_after_and_logs_without_key(
    azure_env, monkeypatch, tmp_path, capsys
):
    _install(monkeypatch, [_http_error(429, {"Retry-After": "5"}), _http_error(503), _riff()])
    AzureSpeechSynthesizer("vi").synthesize("Xin chào.", tmp_path / "a.wav")

    assert azure_env == [5.0, 3.0]
    log = capsys.readouterr().out
    assert "Azure Speech lỗi (HTTP 429" in log and "thử lại sau 5 giây (1/3)" in log
    assert FAKE_KEY not in log


def test_rejected_key_fails_fast_without_leaking_key(azure_env, monkeypatch, tmp_path):
    fake = _install(monkeypatch, [_http_error(401), _riff()])
    with pytest.raises(AzureSpeechRejectedError, match="HTTP 401") as info:
        AzureSpeechSynthesizer("vi").synthesize("Xin chào.", tmp_path / "a.wav")
    assert len(fake.requests) == 1 and azure_env == []
    assert FAKE_KEY not in str(info.value)


def test_long_retry_after_gives_up_at_once(azure_env, monkeypatch, tmp_path):
    fake = _install(monkeypatch, [_http_error(429, {"Retry-After": "600"}), _riff()])
    with pytest.raises(RuntimeError, match="600 giây"):
        AzureSpeechSynthesizer("vi").synthesize("Xin chào.", tmp_path / "a.wav")
    assert len(fake.requests) == 1 and azure_env == []


def test_server_errors_retry_with_backoff_then_raise(azure_env, monkeypatch, tmp_path):
    _install(monkeypatch, [_http_error(500)] * 3 + [b"not a wav"])
    with pytest.raises(RuntimeError, match="thất bại sau 4 lần thử"):
        AzureSpeechSynthesizer("vi").synthesize("Xin chào.", tmp_path / "a.wav")
    assert azure_env == [1.0, 3.0, 8.0]
    assert not (tmp_path / "a.wav").exists()


def test_engine_order_puts_azure_right_after_edge(monkeypatch):
    segs = [SubtitleSegment(0, 1, "Xin chào.")]
    monkeypatch.setenv("TTS_ENGINE", "auto")
    edge_voice = {None: "vi-preset:tiktok_review"}
    gemini_voice = {None: "gemini:Fenrir"}
    assert engine_order(False, edge_voice, segs) == ["edge", "gtts"]
    assert engine_order(False, gemini_voice, segs) == ["gemini", "edge", "gtts"]

    monkeypatch.setenv("AZURE_SPEECH_KEY", FAKE_KEY)
    monkeypatch.setenv("AZURE_SPEECH_REGION", "southeastasia")
    assert engine_order(False, edge_voice, segs) == ["edge", "azure", "gtts"]
    assert engine_order(False, gemini_voice, segs) == ["gemini", "edge", "azure", "gtts"]
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test")
    assert engine_order(False, edge_voice, segs) == ["edge", "azure", "gemini", "gtts"]
    assert engine_order(True, edge_voice, segs) == ["clone"]
    monkeypatch.setenv("TTS_ENGINE", "azure")
    assert engine_order(False, edge_voice, segs) == ["azure"]


def test_voice_preview_uses_azure_when_edge_is_down(azure_env, monkeypatch):
    import sys
    import types

    import pipeline.infrastructure.edge_tts as edge_module

    class DeadCommunicate:
        def __init__(self, *a, **kw):
            pass

        async def save(self, path):
            raise ConnectionError("1006")

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=DeadCommunicate))
    monkeypatch.setattr(edge_module, "_sleep", lambda s: None)
    monkeypatch.setattr(edge_module, "_wav_to_mp3_bytes", lambda p: b"mp3:" + p.read_bytes()[:4])
    fake = _install(monkeypatch, [_riff()])

    audio = edge_module.synthesize_sample("vi", "vi-preset:tiktok_review", 8, 10)

    assert audio == b"mp3:RIFF" and len(fake.requests) == 1
    assert "vi-VN-NamMinhNeural" in fake.requests[0].data.decode("utf-8")
