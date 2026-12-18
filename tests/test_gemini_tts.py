"""Gemini TTS giu 1 chat giong cho ca video: chi dan phong cach + temperature/seed co dinh,
khoa 1 model trong phien, gop nhom cau roi tach theo khoang lang, cache co tag phien ban.
Khong goi mang: `urllib.request.urlopen` duoc gia lap."""

import base64
import hashlib
import io
import json
import shutil
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np
import pytest

import pipeline.application.dubbing_workflow as dub
import pipeline.application.speech_synthesis as synth_module
import pipeline.infrastructure.gemini_tts as gemini_module
from pipeline.application.dubbing_workflow import DubRenderOptions
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.gemini_tts import (
    DEFAULT_GEMINI_TTS_MODEL,
    FALLBACK_GEMINI_TTS_MODEL,
    GEMINI_TTS_PROFILE,
    GeminiTTSSynthesizer,
    build_tts_prompt,
    plan_batch_cuts,
    plan_tts_batches,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="can ffmpeg")

PRIMARY = DEFAULT_GEMINI_TTS_MODEL
FALLBACK = FALLBACK_GEMINI_TTS_MODEL
SR = 24000
CRUNCHLABS = [
    "Bạn đang trôi dạt vô định ngoài vũ trụ, tay chỉ cầm mỗi chiếc mỏ lết.",
    "Bạn sẽ làm gì để tự cứu mình đây?",
    "Có thể bạn nghĩ là cứ bơi đại về phía tàu thôi.",
    "Nhưng trong môi trường chân không, như phi hành gia này đang làm, dù bạn có khua khoắng "
    "chân tay thế nào thì trọng tâm vẫn đứng yên.",
]


def _pcm(seconds: float = 0.5) -> bytes:
    return bytes(int(SR * seconds) * 2)


def _speech_pcm(pattern: list[tuple[str, float]]) -> bytes:
    """('tone'|'gap', giay) -> PCM 16-bit: tone 150 Hz gia lap giong noi, gap la im lang."""
    parts = []
    for kind, seconds in pattern:
        n = int(SR * seconds)
        if kind == "tone":
            t = np.arange(n) / SR
            parts.append(0.3 * np.sin(2 * np.pi * 150 * t))
        else:
            parts.append(np.zeros(n))
    audio = np.concatenate(parts)
    return (audio * 32767).astype("<i2").tobytes()


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as stream:
        assert stream.getframerate() == SR and stream.getnchannels() == 1
        return stream.getnframes() / SR


def _http_error(code: int, message: str = "", retry_delay: str | None = None):
    error: dict = {"code": code, "message": message}
    if retry_delay:
        error["details"] = [{"retryDelay": retry_delay}]
    body = json.dumps({"error": error}).encode()
    return urllib.error.HTTPError("https://x", code, message, {}, io.BytesIO(body))


class FakeGeminiApi:
    """Ghi lai (khoa, model, body) moi request; `script` tra ve PCM hoac HTTPError."""

    def __init__(self, script) -> None:
        self.script = script
        self.calls: list[tuple[str, str, dict]] = []

    def urlopen(self, request, timeout=None):
        model = request.full_url.split("/models/")[1].split(":")[0]
        key = request.get_header("X-goog-api-key")
        body = json.loads(request.data.decode("utf-8"))
        self.calls.append((key, model, body))
        result = self.script(len(self.calls), key, model, body)
        if isinstance(result, Exception):
            raise result
        if isinstance(result, dict):  # phan hoi JSON tuy chinh (vd khong co audio)
            return _Response(json.dumps(result).encode())
        audio = {"inlineData": {"data": base64.b64encode(result).decode()}}
        payload = {"candidates": [{"content": {"parts": [audio]}}]}
        return _Response(json.dumps(payload).encode())

    @property
    def routes(self) -> list[tuple[str, str]]:
        return [(key, model) for key, model, _ in self.calls]


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "primary")
    monkeypatch.setenv("GEMINI_BACKUP_API_KEY", "backup")
    monkeypatch.delenv("GEMINI_TTS_MODEL", raising=False)
    sleeps: list[float] = []
    monkeypatch.setattr(gemini_module, "_sleep", sleeps.append)

    def install(script) -> FakeGeminiApi:
        fake = FakeGeminiApi(script)
        monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
        fake.sleeps = sleeps
        return fake

    return install


def test_request_carries_style_prompt_temperature_and_seed(api, tmp_path):
    fake = api(lambda n, key, model, body: _pcm())
    out = tmp_path / "a.wav"

    GeminiTTSSynthesizer(voice="Fenrir").synthesize("  Bạn sẽ làm gì\n để tự cứu mình đây? ", out)

    _, _, body = fake.calls[0]
    prompt = body["contents"][0]["parts"][0]["text"]
    assert prompt.startswith("Read the TRANSCRIPT below aloud in Vietnamese.")
    assert "young Vietnamese man aged 25 to 30" in prompt
    assert "mid-to-bright pitch" in prompt and "Not deep" in prompt
    assert "TikTok tech reviewer" in prompt and "never slow" in prompt
    assert "same pitch, pace, loudness and timbre on every line" in prompt
    assert "no shouting" in prompt
    assert "baritone" not in prompt and "40s" not in prompt
    assert prompt.endswith("TRANSCRIPT:\nBạn sẽ làm gì để tự cứu mình đây?")
    config = body["generationConfig"]
    assert config["temperature"] == gemini_module.GEMINI_TTS_TEMPERATURE == 0.25
    assert config["seed"] == gemini_module.GEMINI_TTS_SEED
    assert config["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Fenrir"
    assert _wav_seconds(out) == pytest.approx(0.5)


def test_batch_prompt_separates_lines_and_asks_for_pauses():
    prompt = build_tts_prompt(CRUNCHLABS[:3], "vi")

    assert "silent pause of about 0.7 seconds between transcript lines" in prompt
    assert prompt.endswith("TRANSCRIPT:\n" + "\n\n".join(CRUNCHLABS[:3]))
    assert "pause" not in build_tts_prompt(CRUNCHLABS[:1], "vi")


def test_model_is_locked_and_rpm_429_rotates_key_then_waits_on_same_model(api, tmp_path, capsys):
    def script(n, key, model, body):
        if n in (2, 3):  # cau 2: ca 2 khoa dinh 429 theo phut
            return _http_error(429, "Resource exhausted", retry_delay="10s")
        return _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    tts.synthesize("Câu một.", tmp_path / "1.wav")
    tts.synthesize("Câu hai.", tmp_path / "2.wav")

    assert fake.routes == [
        ("primary", PRIMARY),
        ("primary", PRIMARY),
        ("backup", PRIMARY),
        ("primary", PRIMARY),
    ]
    assert fake.sleeps == [10.0]  # cho ngan theo retryDelay, khong doi sang model khac
    assert tts.locked_model == PRIMARY
    log = capsys.readouterr().out
    assert f"giữ cố định model {PRIMARY}" in log
    # Moi buoc xoay khoa / cho deu co log de UI khong tuong bi do; khong lo khoa that.
    assert f"gặp 429 trên {PRIMARY} (khóa chính) -> chuyển sang khóa dự phòng." in log
    assert f"gặp 429 trên {PRIMARY} ở mọi khóa, chờ 10 giây rồi thử lại cùng model" in log
    assert "primary" not in log and "backup" not in log


def test_first_call_moves_to_fallback_model_only_when_quota_is_long(api, tmp_path):
    def script(n, key, model, body):
        if model == PRIMARY:
            return _http_error(429, "Quota exceeded per day", retry_delay="3600s")
        return _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    tts.synthesize("Câu một.", tmp_path / "1.wav")
    tts.synthesize("Câu hai.", tmp_path / "2.wav")

    assert fake.routes == [
        ("primary", PRIMARY),
        ("backup", PRIMARY),
        ("primary", FALLBACK),
        ("primary", FALLBACK),  # cau sau o lai model da khoa
    ]
    assert fake.sleeps == []  # het quota trong ngay: khong cho vo ich
    assert tts.locked_model == FALLBACK


def test_locked_model_changes_only_after_keys_and_wait_are_exhausted(api, tmp_path, capsys):
    def script(n, key, model, body):
        if n >= 2 and model == PRIMARY:
            return _http_error(429, "Resource exhausted", retry_delay="20s")
        return _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    tts.synthesize("Câu một.", tmp_path / "1.wav")
    tts.synthesize("Câu hai.", tmp_path / "2.wav")
    tts.synthesize("Câu ba.", tmp_path / "3.wav")

    assert fake.routes == [
        ("primary", PRIMARY),
        ("primary", PRIMARY),
        ("backup", PRIMARY),
        ("primary", PRIMARY),  # sau khi cho 20s
        ("backup", PRIMARY),
        ("primary", FALLBACK),
        ("primary", FALLBACK),
    ]
    assert fake.sleeps == [20.0]
    assert tts.locked_model == FALLBACK
    assert "buộc đổi sang" in capsys.readouterr().out


def test_unsupported_generation_fields_are_dropped_once(api, tmp_path):
    def script(n, key, model, body):
        if "seed" in body["generationConfig"]:
            return _http_error(400, 'Invalid JSON payload received. Unknown name "seed"')
        return _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    tts.synthesize("Câu một.", tmp_path / "1.wav")
    tts.synthesize("Câu hai.", tmp_path / "2.wav")

    configs = [body["generationConfig"] for _, _, body in fake.calls]
    assert "seed" in configs[0]
    assert all("seed" not in cfg and "temperature" not in cfg for cfg in configs[1:])
    assert len(fake.calls) == 3


def test_plan_tts_batches_caps_lines_and_chars():
    texts = ["x" * 40] * 12 + ["y" * 300, "z" * 300]
    spans = plan_tts_batches(texts)

    assert spans[:3] == [(0, 5), (5, 10), (10, 13)]
    assert all(end - start <= gemini_module.GEMINI_TTS_BATCH_SIZE for start, end in spans)
    assert all(
        sum(len(t) for t in texts[a:b]) <= gemini_module.GEMINI_TTS_BATCH_CHARS
        for a, b in spans
        if b - a > 1
    )
    assert spans[-1][1] == len(texts)


def test_plan_batch_cuts_on_real_gemini_pauses_skips_comma_pause():
    # Khoang lang that do -40 dB tren ban doc 4 cau CrunchLabs bang gemini:Fenrir (16/12/2026):
    # 2.49s la ngat o dau phay trong cau 1, ba khoang dai hon moi la ngat giua cau.
    silences = [
        (0.0, 0.41),
        (2.49, 3.16),
        (4.78, 5.66),
        (7.55, 8.65),
        (11.42, 12.41),
        (13.77, 14.28),
        (15.63, 16.28),
        (18.22, 18.68),
        (20.27, 20.68),
    ]

    assert plan_batch_cuts(silences, 20.68, CRUNCHLABS) == [5.22, 8.1, 11.915]


def test_plan_batch_cuts_rejects_missing_or_implausible_pauses():
    texts = CRUNCHLABS[:3]
    # Thieu khoang lang: 3 cau chi co 1 ngat.
    assert plan_batch_cuts([(4.0, 4.7)], 9.0, texts) is None
    # Ngat lech: cau 2 (ngan) bi gan 6 giay con cau 3 chi 0.5 giay -> dinh / cat giua cau.
    assert plan_batch_cuts([(4.0, 4.6), (10.3, 10.9)], 11.4, texts) is None
    # Khoang lang cham dau/cuoi file khong duoc tinh la ngat giua cau.
    assert plan_batch_cuts([(0.0, 0.5), (8.7, 9.0)], 9.0, texts[:2]) is None


@needs_ffmpeg
def test_synthesize_batch_splits_real_audio_into_one_clip_per_line(api, tmp_path):
    pcm = _speech_pcm(
        [
            ("gap", 0.3),
            ("tone", 1.2),
            ("gap", 0.4),  # ngat dau phay trong cau 1
            ("tone", 1.5),
            ("gap", 0.8),
            ("tone", 1.6),
            ("gap", 0.8),
            ("tone", 2.2),
            ("gap", 0.3),
        ]
    )
    fake = api(lambda n, key, model, body: pcm)
    outs = [tmp_path / f"{i}.wav" for i in range(3)]
    texts = CRUNCHLABS[:3]

    items = list(zip(texts, outs, strict=True))
    assert GeminiTTSSynthesizer(voice="Fenrir").synthesize_batch(items) is True

    assert len(fake.calls) == 1  # 3 cau, 1 request, 1 hoi doc
    durations = [_wav_seconds(path) for path in outs]
    assert durations == pytest.approx([3.8, 2.4, 2.9], abs=0.15)
    assert all(d >= gemini_module.MIN_LINE_SEC for d in durations)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["0.wav", "1.wav", "2.wav"]


@needs_ffmpeg
def test_synthesize_batch_returns_false_when_pauses_do_not_match(api, tmp_path, capsys):
    pcm = _speech_pcm([("gap", 0.3), ("tone", 2.0), ("gap", 0.8), ("tone", 4.0), ("gap", 0.3)])
    api(lambda n, key, model, body: pcm)
    outs = [tmp_path / f"{i}.wav" for i in range(3)]

    ok = GeminiTTSSynthesizer(voice="Fenrir").synthesize_batch(
        list(zip(CRUNCHLABS[:3], outs, strict=True))
    )

    assert ok is False
    assert list(tmp_path.iterdir()) == []  # khong de lai clip sai hay file nhom tam
    assert "đọc từng câu" in capsys.readouterr().out


class FakeGeminiVoice:
    """Provider gia: synthesize_batch theo kich ban, synthesize ghi WAV."""

    def __init__(self, batch_results) -> None:
        self.batch_results = list(batch_results)
        self.batches: list[list[str]] = []
        self.singles: list[str] = []

    def synthesize_batch(self, items):
        self.batches.append([text for text, _ in items])
        ok = self.batch_results.pop(0) if self.batch_results else True
        if ok:
            for _, path in items:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"")
                with wave.open(str(path), "wb") as out:
                    out.setparams((1, 2, SR, 0, "NONE", ""))
                    out.writeframes(_pcm(0.4))
        return ok

    def synthesize(self, text, path):
        self.singles.append(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, SR, 0, "NONE", ""))
            out.writeframes(_pcm(0.4))


def _group(tts, tmp_path, count):
    return [
        (i, f"Câu số {i}.", tts, tmp_path / f"{i:05d}_raw.wav", tmp_path / "c" / f"{i}.wav")
        for i in range(count)
    ]


def test_gemini_pass_falls_back_to_single_lines_when_a_batch_cannot_be_split(tmp_path):
    tts = FakeGeminiVoice([False, True])
    ready: set[int] = set()

    assert synth_module._synthesize_gemini_group(_group(tts, tmp_path, 7), ready, 7, None, True)

    assert ready == set(range(7))
    assert tts.batches == [[f"Câu số {i}." for i in range(5)], ["Câu số 5.", "Câu số 6."]]
    assert tts.singles == [f"Câu số {i}." for i in range(5)]  # chi nhom loi doc tung cau
    assert all((tmp_path / "c" / f"{i}.wav").exists() for i in range(7))  # cache tung cau


def test_gemini_pass_stops_batching_after_repeated_split_failures(tmp_path):
    tts = FakeGeminiVoice([False] * 10)
    ready: set[int] = set()

    assert synth_module._synthesize_gemini_group(_group(tts, tmp_path, 12), ready, 12, None, True)

    assert ready == set(range(12))
    assert len(tts.batches) == synth_module.GEMINI_BATCH_MAX_FAILURES == 2
    assert len(tts.singles) == 12


def _run_gemini_pass(tts, tmp_path, text):
    class Provider:
        def __init__(self, voice, language, rate_percent, pitch_hz):
            assert (rate_percent, pitch_hz) == (6, 0)
            assert (voice, language) == ("Fenrir", "vi")

        def __enter__(self):
            return tts

        def __exit__(self, *exc):
            return None

    return synth_module.synthesize_pass(
        synth_module.Providers(gemini=Provider),
        engine="gemini",
        segments=[SubtitleSegment(0, 2, text)],
        target_language="vi",
        options=DubRenderOptions(voice="gemini:Fenrir", rate_percent=6, pitch_hz=0),
        voice_by_speaker={None: "gemini:Fenrir"},
        segment_dir=tmp_path / "seg",
        cache_dir=tmp_path / "cache",
        abort_on_failure=True,
    )


def test_gemini_clip_cache_is_versioned_so_old_unlocked_clips_are_not_reused(tmp_path):
    text = CRUNCHLABS[1]
    old_key = hashlib.md5(f"gemini|{text}|gemini:Fenrir|6|0".encode()).hexdigest()
    old_clip = tmp_path / "cache" / f"{old_key}.wav"
    old_clip.parent.mkdir(parents=True)
    with wave.open(str(old_clip), "wb") as out:
        out.setparams((1, 2, SR, 0, "NONE", ""))
        out.writeframes(_pcm(0.3))

    first = FakeGeminiVoice([])
    clips, ok = _run_gemini_pass(first, tmp_path, text)
    assert ok and len(clips) == 1
    assert first.singles == [text]  # clip cu lech giong khong duoc dung lai

    new_key = hashlib.md5(
        f"gemini|{text}|gemini:Fenrir|{GEMINI_TTS_PROFILE}|6|0".encode()
    ).hexdigest()
    assert (tmp_path / "cache" / f"{new_key}.wav").exists()

    second = FakeGeminiVoice([])
    _run_gemini_pass(second, tmp_path, text)
    assert second.singles == []  # clip moi duoc cache dung lai binh thuong


def _speech_key_parts(monkeypatch, tmp_path, voice, providers):
    recorded: list[tuple] = []
    real_key = dub.key

    def spy(*parts):
        if parts and parts[0] == "voice-v3":
            recorded.append(parts)
        return real_key(*parts)

    def write_wav(path):
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, SR, 0, "NONE", ""))
            out.writeframes(_pcm(0.3))

    monkeypatch.setattr(dub, "key", spy)
    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(dub, "evaluate_dub_quality", lambda **kw: {"passed": True})
    monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
    monkeypatch.setattr(dub, "build_dub_track", lambda *a, **kw: write_wav(a[3]))
    monkeypatch.setattr(dub, "mux_audio_into_video", lambda *a, **kw: a[2].write_bytes(b"v"))
    monkeypatch.setattr(dub, "trim_clip_silence", lambda *a: 0)
    monkeypatch.setattr(dub, "time_stretch_to_duration", lambda *a, **kw: None)
    monkeypatch.setattr(dub, "_clip_duration_seconds", lambda p: 0.4)
    dub.dub_and_export(
        [SubtitleSegment(0, 1, "xin chào")],
        "vi",
        tmp_path / "a.mp4",
        tmp_path / "w",
        tmp_path / "out",
        "a",
        options=DubRenderOptions(voice=voice, rate_percent=8, pitch_hz=10),
        providers=providers,
    )
    return recorded[0]


def test_speech_stage_key_is_versioned_only_for_gemini_chains(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_ENGINE", "auto")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_BACKUP_API_KEY", raising=False)

    class FakeEdge:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def synthesize(self, text, path):
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, SR, 0, "NONE", ""))
                out.writeframes(_pcm(0.3))

    edge_parts = _speech_key_parts(
        monkeypatch, tmp_path / "e", "vi-preset:tiktok_review", dub.Providers(edge=FakeEdge)
    )
    assert GEMINI_TTS_PROFILE not in edge_parts  # preset HTX giu nguyen cache giong cu

    class FakeGemini(FakeEdge):
        pass

    gemini_parts = _speech_key_parts(
        monkeypatch, tmp_path / "g", "gemini:Fenrir", dub.Providers(gemini=FakeGemini)
    )
    assert "gemini" in gemini_parts[4]
    assert gemini_parts[-1] == GEMINI_TTS_PROFILE


def test_fallback_model_reads_line_by_line_without_wasting_a_batch_request(api, tmp_path, capsys):
    fake = api(lambda n, key, model, body: _pcm())
    tts = GeminiTTSSynthesizer(voice="Fenrir", model=FALLBACK)
    tts.synthesize("Câu một.", tmp_path / "0.wav")  # khoa model du phong
    outs = [tmp_path / f"{i}.wav" for i in (1, 2)]

    assert tts.can_batch() is False
    assert tts.synthesize_batch(list(zip(CRUNCHLABS[:2], outs, strict=True))) is False
    assert len(fake.calls) == 1  # khong ton request nhom bi cat cut
    assert "không đọc gộp nhóm ổn định" in capsys.readouterr().out

    class SingleOnly(FakeGeminiVoice):
        def can_batch(self):
            return False

    voice = SingleOnly([])
    ready: set[int] = set()
    assert synth_module._synthesize_gemini_group(_group(voice, tmp_path, 6), ready, 6, None, True)
    assert voice.batches == [] and len(voice.singles) == 6


def test_model_returning_no_audio_with_style_falls_back_to_plain_transcript(api, tmp_path, capsys):
    no_audio = {"candidates": [{"finishReason": "OTHER"}]}

    def script(n, key, model, body):
        styled = body["contents"][0]["parts"][0]["text"].startswith("Read the TRANSCRIPT")
        return no_audio if styled else _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    tts.synthesize("Câu một.", tmp_path / "1.wav")
    tts.synthesize("Câu hai.", tmp_path / "2.wav")

    texts = [body["contents"][0]["parts"][0]["text"] for _, _, body in fake.calls]
    assert [t.startswith("Read the TRANSCRIPT") for t in texts] == [True, True, False, False]
    assert texts[2:] == ["Câu một.", "Câu hai."]
    assert all(body["generationConfig"]["seed"] == 7 for _, _, body in fake.calls)
    assert fake.sleeps == [1.0, 1.0]  # khong cho 3-9 giay nhu loi mang
    assert tts.can_batch() is False
    log = capsys.readouterr().out
    assert "finishReason=OTHER" in log and "lời thoại trần" in log


def _lines_in_prompt(body: dict) -> int:
    prompt = body["contents"][0]["parts"][0]["text"]
    return len(prompt.split("TRANSCRIPT:\n", 1)[-1].split("\n\n"))


def test_batch_returns_false_at_once_when_batch_model_is_out_of_quota(api, tmp_path, capsys):
    """Log that d1919ce0: 3.1 het quota ngay (429) trong synthesize_batch thi KHONG duoc xoay
    sang 2.5 bang prompt gop (2.5 tra finishReason=OTHER, mat 5,5 phut)."""

    def script(n, key, model, body):
        if model == PRIMARY:
            return _http_error(429, "You exceeded your current quota", retry_delay="81130s")
        if _lines_in_prompt(body) > 1:
            return {"candidates": [{"finishReason": "OTHER"}]}
        return _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    outs = [tmp_path / f"{i}.wav" for i in range(3)]

    assert tts.synthesize_batch(list(zip(CRUNCHLABS[:3], outs, strict=True))) is False

    assert fake.routes == [("primary", PRIMARY), ("backup", PRIMARY)]  # khong goi 2.5
    assert fake.sleeps == []  # khong cho retryDelay
    assert tts.can_batch() is False  # phien nay tat gop nhom
    assert list(tmp_path.iterdir()) == []
    log = capsys.readouterr().out
    assert f"gặp 429 trên {PRIMARY} (khóa chính) -> chuyển sang khóa dự phòng." in log
    assert "tắt gộp nhóm, đọc từng câu ngay" in log

    tts.synthesize(CRUNCHLABS[0], outs[0])  # doc tung cau thang tren 2.5
    assert fake.routes[2:] == [("primary", FALLBACK)]
    assert _lines_in_prompt(fake.calls[2][2]) == 1
    assert tts.locked_model == FALLBACK


def test_gemini_pass_never_sends_batch_prompt_to_fallback_model(api, tmp_path, capsys):
    def script(n, key, model, body):
        if model == PRIMARY:
            return _http_error(429, "You exceeded your current quota", retry_delay="81130s")
        assert _lines_in_prompt(body) == 1, "prompt gop nhom bi gui sang model 2.5"
        return _pcm()

    fake = api(script)
    tts = GeminiTTSSynthesizer(voice="Fenrir")
    group = [
        (
            i,
            f"Câu số {i} của video.",
            tts,
            tmp_path / f"{i:05d}_raw.wav",
            tmp_path / "c" / f"{i}.wav",
        )
        for i in range(12)
    ]
    ready: set[int] = set()

    assert synth_module._synthesize_gemini_group(group, ready, 12, None, True)

    assert ready == set(range(12))
    assert fake.routes[:2] == [("primary", PRIMARY), ("backup", PRIMARY)]
    assert fake.routes[2:] == [("primary", FALLBACK)] * 12  # 12 cau don, khong lang phi request
    assert fake.sleeps == []
    log = capsys.readouterr().out
    assert log.count("tắt gộp nhóm") == 1
    assert "không tách được liên tiếp" not in log


def test_new_session_skips_batch_while_batch_model_is_still_cooling(api, tmp_path):
    def script(n, key, model, body):
        if model == PRIMARY:
            return _http_error(429, "Resource exhausted", retry_delay="81130s")
        return _pcm()

    fake = api(script)
    first = GeminiTTSSynthesizer(voice="Fenrir")
    outs = [tmp_path / f"{i}.wav" for i in range(2)]
    assert first.synthesize_batch(list(zip(CRUNCHLABS[:2], outs, strict=True))) is False
    calls = len(fake.calls)

    second = GeminiTTSSynthesizer(voice="Fenrir")  # job sau trong cung worker
    assert second.can_batch() is False
    assert second.synthesize_batch(list(zip(CRUNCHLABS[:2], outs, strict=True))) is False
    assert len(fake.calls) == calls  # khong ton them request 429


def test_server_errors_are_logged_with_attempt_count(api, tmp_path, capsys):
    def script(n, key, model, body):
        return _http_error(503, "The model is overloaded") if n == 1 else _pcm()

    fake = api(script)
    GeminiTTSSynthesizer(voice="Fenrir").synthesize("Câu một.", tmp_path / "1.wav")

    assert len(fake.calls) == 2 and fake.sleeps == [3.0]
    assert (
        f"Gemini TTS lỗi (HTTP 503 trên {PRIMARY}), thử lại sau 3 giây (1/"
        in capsys.readouterr().out
    )


@needs_ffmpeg
def test_gemini_audio_controls_change_real_pitch_and_duration(api, tmp_path):
    api(lambda *args: _speech_pcm([("tone", 2.4)]))
    out = tmp_path / "adjusted.wav"
    GeminiTTSSynthesizer(rate_percent=20, pitch_hz=16).synthesize("Thử giọng.", out)
    assert _wav_seconds(out) == pytest.approx(2.0, abs=0.08)
    with wave.open(str(out), "rb") as stream:
        samples = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    assert np.argmax(spectrum) * SR / len(samples) == pytest.approx(165, abs=2)


def test_voice_profile_tag_moves_past_the_deep_voice_cache():
    # style-v2 la giong tram ~40 tuoi; clip/dub track cu cua tag do khong duoc dung lai.
    assert GEMINI_TTS_PROFILE == "style-v4"
