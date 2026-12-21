"""Edge TTS chong loi 1006 (thu lai co backoff, tham do co gioi han thoi gian) va chuoi du
phong giu 100% giong nam. Khong goi mang: module `edge_tts` va dong ho deu duoc gia lap."""

import subprocess
import sys
import types
import wave
from pathlib import Path

import pytest

import pipeline.application.dubbing_workflow as dub
import pipeline.application.speech_synthesis as synth_module
import pipeline.infrastructure.edge_tts as edge_module
from pipeline.application.dubbing_workflow import DubRenderOptions
from pipeline.application.job_logger import _classify_level
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.edge_tts import (
    MALE_GTTS_PITCH_RANGE,
    VI_VOICE_PRESETS,
    VOICE_OPTIONS,
    EdgeTTSSynthesizer,
    resolve_voice_profile,
)

CLOSED_1006 = (
    "The service closed the connection before sending any audio "
    "(close code 1006, received: turn.start, response)."
)


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


class ConnectionClosedBeforeAudio(Exception):
    close_code = 1006


def _wav(path: Path, seconds: float = 0.5) -> None:
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 24000, 0, "NONE", ""))
        out.writeframes(bytes(int(48000 * seconds)))


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    for module in (edge_module, synth_module):
        monkeypatch.setattr(module, "_now", fake.now)
        monkeypatch.setattr(module, "_sleep", fake.sleep)
    monkeypatch.setattr(edge_module.EDGE_GATE, "_throttled_until", 0.0)
    return fake


def _fake_edge(monkeypatch, clock, succeed, seconds_per_call=3.0):
    """Thay `edge_tts` bang ban gia: moi ket noi ton `seconds_per_call` giay (do that ~3s den
    khi Microsoft dong 1006); `succeed(n)` quyet dinh ket noi thu n co tra audio khong."""
    connections = []

    class Communicate:
        def __init__(
            self,
            text,
            voice,
            *,
            rate="+0%",
            pitch="+0Hz",
            boundary="SentenceBoundary",
            connector=None,
            proxy=None,
            connect_timeout=10,
            receive_timeout=60,
            max_retries=2,
        ):
            self.text, self.voice, self.rate, self.pitch = text, voice, rate, pitch
            self.connector = connector
            self.proxy = proxy
            self.max_retries = max_retries
            connections.append(self)

        def _open(self) -> None:
            clock.t += seconds_per_call
            if not succeed(len(connections)):
                raise ConnectionClosedBeforeAudio(CLOSED_1006)

        async def save(self, path):
            self._open()
            Path(path).write_bytes(b"ID3-fake-mp3")

        async def stream(self):
            self._open()
            yield {"type": "audio", "data": b"fake"}

    module = types.ModuleType("edge_tts")
    module.Communicate = Communicate
    monkeypatch.setitem(sys.modules, "edge_tts", module)

    def fake_ffmpeg(cmd, *args, **kwargs):
        _wav(Path(cmd[-1]))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(edge_module.subprocess, "run", fake_ffmpeg)
    return connections


def test_edge_retries_1006_with_backoff_jitter_and_fresh_connections(monkeypatch, clock, tmp_path):
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: n >= 3)
    tts = EdgeTTSSynthesizer("vi", voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10)
    out = tmp_path / "clip.wav"

    tts.synthesize("Xin chào các bạn.", out)

    assert out.exists()
    # 2 lan Microsoft dong 1006, lan 3 thanh cong; moi lan la 1 ket noi moi.
    assert len(connections) == 3 and len({id(c) for c in connections}) == 3
    assert all(c.max_retries == 0 for c in connections)  # khong nhan doi retry cua thu vien
    assert [(c.rate, c.pitch) for c in connections] == [("+8%", "+10Hz")] * 3
    first, second = clock.sleeps
    assert 0.8 <= first <= 1.2 and 2.0 <= second <= 3.0  # backoff 1.0s -> 2.5s co jitter


def test_edge_neutral_retry_restores_pitch_and_rate(monkeypatch, clock, tmp_path):
    last = len(edge_module.EDGE_RETRY_DELAYS) + 1
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: n == last)
    adjustments = []
    monkeypatch.setattr(edge_module, "adjust_neutral_voice", lambda *args: adjustments.append(args))
    out = tmp_path / "clip.wav"
    tts = EdgeTTSSynthesizer("vi", voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10)
    tts.synthesize("Câu thử.", out)
    assert (connections[-1].rate, connections[-1].pitch) == ("+0%", "+0Hz")
    assert adjustments == [(out, 8, 10)]


def test_edge_retry_stops_at_probe_deadline(monkeypatch, clock, tmp_path):
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: False)
    tts = EdgeTTSSynthesizer("vi")
    tts.deadline = clock.t + 6.0

    with pytest.raises(ConnectionClosedBeforeAudio):
        tts.synthesize("Xin chào.", tmp_path / "clip.wav")

    # Lan 2 loi luc ~7s: cho them 2.5s se vuot moc 6s -> dung, khong thu lan 3-4.
    assert len(connections) == 2 and len(clock.sleeps) == 1


def _entries(tts, tmp_path, count):
    return [
        (i, f"Câu thứ {i}.", tts, tmp_path / f"{i:05d}_raw.wav", tmp_path / f"c{i}.wav")
        for i in range(count)
    ]


def test_edge_pass_cools_down_after_consecutive_1006_then_recovers(
    monkeypatch, clock, tmp_path, capsys
):
    monkeypatch.setenv("EDGE_TTS_CONCURRENCY", "2")
    singles = []

    class FlakyEdge:
        _handles_own_retries = True
        deadline = None

        def synthesize_batch(self, items, attempts=2):
            clock.t += 3.0
            return False  # nhom gop luon bi 1006

        def synthesize(self, text, path):
            clock.t += 3.0
            singles.append(text)
            if len(singles) in (1, 2):  # 2 cau dau loi lien tiep, sau do Microsoft hoi phuc
                raise ConnectionClosedBeforeAudio(CLOSED_1006)
            _wav(path)

    group = _entries(FlakyEdge(), tmp_path, 10)
    ready: set[int] = set()

    assert synth_module._synthesize_edge_group(group, ready, 10, None, True) is True

    assert ready == set(range(10))
    # Cau 0 va 1 duoc doc lai o vong khoi phuc, khong roi sang giong du phong.
    assert singles[-2:] == ["Câu thứ 0.", "Câu thứ 1."]
    assert edge_module.EDGE_GATE.limit == 1  # da ha tu 2 ket noi ve 1
    cooldowns = [s for s in clock.sleeps if s >= 3.0]
    assert cooldowns and 3.2 <= cooldowns[0] <= 4.8
    log = capsys.readouterr().out
    assert "không tính vào giới hạn dừng sớm" in log
    assert "lỗi 2 câu liên tiếp -> giữ 1 kết nối, nghỉ 4 giây" in log
    assert "Đang khôi phục 2 câu" in log


def test_dead_edge_gives_up_within_probe_budget(monkeypatch, clock, tmp_path, capsys):
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: False)
    segments = [SubtitleSegment(i, i + 1, f"Câu số {i} của video.") for i in range(40)]
    started = clock.t

    clips, completed = synth_module.synthesize_pass(
        synth_module.Providers(),
        engine="edge",
        segments=segments,
        target_language="vi",
        options=DubRenderOptions(voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10),
        voice_by_speaker={None: "vi-preset:tiktok_review"},
        segment_dir=tmp_path / "seg",
        cache_dir=tmp_path / "cache",
        abort_on_failure=True,
    )

    assert (clips, completed) == ([], False)
    # Microsoft sap: bo Edge sau ~35-40 giay va chua toi 10 ket noi, khong treo job.
    assert clock.t - started <= 45.0
    assert len(connections) <= 9
    log = capsys.readouterr().out
    assert "Edge TTS không tạo được câu nào sau" in log
    assert "chuyển sang giọng nam dự phòng" in log


def test_dead_edge_without_fallback_keeps_trying_every_line(monkeypatch, clock, tmp_path):
    # Edge la engine cuoi (TTS_ENGINE=edge): khong bo giua chung, thu du moi cau qua 2 vong
    # khoi phuc; synthesize_pass moi bao thieu clip sau do.
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: False, seconds_per_call=0.1)
    tts = EdgeTTSSynthesizer("vi")
    group = _entries(tts, tmp_path, 3)
    ready: set[int] = set()
    assert synth_module._synthesize_edge_group(group, ready, 3, None, False) is True
    assert ready == set()
    singles = [c.text for c in connections if "\n" not in c.text]
    # Moi cau: 4 lan thu x (luot chinh + 2 vong khoi phuc).
    assert {t: singles.count(t) for t in set(singles)} == {f"Câu thứ {i}.": 12 for i in range(3)}


@pytest.mark.parametrize("pitch_hz", [-20, 0, 10, 20])
def test_gtts_fallback_pitch_stays_in_male_range_for_every_voice(pitch_hz):
    low, high = MALE_GTTS_PITCH_RANGE
    voices = {v for options in VOICE_OPTIONS.values() for v in options.values()}
    for voice in voices | set(VI_VOICE_PRESETS):
        gtts_pitch = resolve_voice_profile(voice, 8, pitch_hz)[3]
        assert low <= gtts_pitch <= high, (voice, pitch_hz, gtts_pitch)


def test_htx_preset_gtts_pitch_is_male_not_raised_to_female():
    voice, rate, pitch, gtts_pitch, _ = resolve_voice_profile("vi-preset:tiktok_review", 8, 10)
    # Edge giu nguyen cau hinh HTX; chi giong du phong gTTS bi ha tong.
    assert (voice, rate, pitch) == ("vi-VN-NamMinhNeural", 8, 10)
    assert gtts_pitch == 0.870
    for preset in ("vi-preset:tiktok_review", "vi-VN-NamMinhNeural", "gemini:Fenrir"):
        scales = [resolve_voice_profile(preset, 8, hz)[3] for hz in range(-20, 21)]
        assert scales == sorted(set(scales))
        assert MALE_GTTS_PITCH_RANGE[0] <= scales[0] < scales[-1] < 1


def test_quality_fallback_is_opt_in_for_long_videos(monkeypatch):
    from pipeline.application import speech_synthesis as speech

    monkeypatch.setenv("TTS_ENGINE", "auto")
    monkeypatch.setenv("GEMINI_TTS_MAX_SEGMENTS", "35")
    monkeypatch.setattr(speech, "resolve_gemini_api_keys", lambda: ["test"])
    args = (False, {None: "vi-preset:tiktok_review"}, range(308))
    assert speech.engine_order(*args) == ["edge", "gtts"]
    assert speech.engine_order(*args, prefer_quality=True) == ["edge", "gemini", "gtts"]
    monkeypatch.setattr(speech, "resolve_gemini_api_keys", lambda: [])
    assert speech.engine_order(*args, prefer_quality=True) == ["edge", "gtts"]
    assert speech.rendered_voice_label("gtts", args[1].values(), "vi", 8, 10) == "vi · 0.870×"
    assert (
        speech.rendered_voice_label("edge", args[1].values(), "vi", 8, 10) == "vi-VN-NamMinhNeural"
    )


def test_engine_chain_falls_to_male_gtts_with_warning(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TTS_ENGINE", "auto")
    for name in ("GEMINI_API_KEY", "GEMINI_BACKUP_API_KEY", "GEMINI_API_KEYS"):
        monkeypatch.delenv(name, raising=False)
    gtts_pitches = []

    class DeadEdge:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def synthesize(self, text, path):
            raise ConnectionClosedBeforeAudio(CLOSED_1006)

    class FakeGtts(DeadEdge):
        def __init__(self, language, pitch_scale, speed_scale):
            gtts_pitches.append(pitch_scale)

        def synthesize(self, text, path):
            _wav(path)

    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(dub, "evaluate_dub_quality", lambda **kw: {"passed": True})
    monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
    monkeypatch.setattr(dub, "build_dub_track", lambda *a, **kw: _wav(a[3]))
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
        options=DubRenderOptions(voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10),
        providers=dub.Providers(edge=DeadEdge, gtts=FakeGtts),
    )

    low, high = MALE_GTTS_PITCH_RANGE
    assert gtts_pitches and all(low <= p <= high for p in gtts_pitches)
    warning = next(line for line in capsys.readouterr().out.splitlines() if "gTTS dự phòng" in line)
    assert _classify_level(warning) == "warn"


def test_gemini_tts_fallback_segment_limit_is_configurable(monkeypatch):
    monkeypatch.setenv("TTS_ENGINE", "auto")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    voices = {None: "vi-VN-NamMinhNeural"}
    long_video = [SubtitleSegment(i, i + 1, "x") for i in range(200)]
    monkeypatch.delenv("GEMINI_TTS_MAX_SEGMENTS", raising=False)
    assert synth_module.engine_order(False, voices, long_video) == ["edge", "gtts"]
    assert synth_module.engine_order(False, voices, long_video[:35]) == ["edge", "gemini", "gtts"]
    monkeypatch.setenv("GEMINI_TTS_MAX_SEGMENTS", "400")
    assert synth_module.engine_order(False, voices, long_video) == ["edge", "gemini", "gtts"]


def test_gemini_voice_maps_to_default_male_edge_voice():
    assert edge_module.edge_voice_for("gemini:Fenrir", "vi") == "vi-VN-NamMinhNeural"
    assert edge_module.edge_voice_for("gemini:Puck", "en") == "en-US-GuyNeural"
    assert edge_module.edge_voice_for(None, "vi") == "vi-VN-NamMinhNeural"
    # Giong Edge/preset giu nguyen: preset HTX va cache giong cu khong doi.
    assert edge_module.edge_voice_for("vi-preset:tiktok_review", "vi") == "vi-preset:tiktok_review"
    assert EdgeTTSSynthesizer("vi", voice="gemini:Fenrir")._voice == "vi-VN-NamMinhNeural"
    assert (
        EdgeTTSSynthesizer("vi", voice="vi-preset:tiktok_review")._voice
        == (resolve_voice_profile("vi-preset:tiktok_review")[0])
    )


def test_gemini_voice_job_falls_back_to_namminh_not_gtts(monkeypatch, clock, tmp_path, capsys):
    """Log that job 8de8ad94: Gemini het quota -> Edge nhan nguyen `gemini:Fenrir`, bao
    `Invalid voice` 3 cau roi roi thang xuong gTTS (giong tram)."""
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: True)
    gtts_calls: list[str] = []

    class QuotaGemini:
        def __init__(self, voice, language, rate_percent, pitch_hz):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def synthesize(self, text, path):
            raise RuntimeError("Gemini TTS thất bại sau 7 lần thử: HTTP 429")

    class FakeGtts(QuotaGemini):
        def __init__(self, language, pitch_scale, speed_scale):
            pass

        def synthesize(self, text, path):
            gtts_calls.append(text)
            _wav(path)

    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(dub, "evaluate_dub_quality", lambda **kw: {"passed": True})
    monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
    monkeypatch.setattr(dub, "build_dub_track", lambda *a, **kw: _wav(a[3]))
    monkeypatch.setattr(dub, "mux_audio_into_video", lambda *a, **kw: a[2].write_bytes(b"v"))
    monkeypatch.setattr(dub, "trim_clip_silence", lambda *a: 0)
    monkeypatch.setattr(dub, "time_stretch_to_duration", lambda *a, **kw: None)
    monkeypatch.setattr(dub, "_clip_duration_seconds", lambda p: 0.4)

    dub.dub_and_export(
        [SubtitleSegment(0, 1, "Lấy nước, nhận điểm."), SubtitleSegment(1, 2, "Làm tốt lắm.")],
        "vi",
        tmp_path / "a.mp4",
        tmp_path / "w",
        tmp_path / "out",
        "a",
        options=DubRenderOptions(voice="gemini:Fenrir", rate_percent=6, pitch_hz=0),
        providers=dub.Providers(gemini=QuotaGemini, gtts=FakeGtts),
    )

    assert connections and {c.voice for c in connections} == {"vi-VN-NamMinhNeural"}
    assert gtts_calls == []  # khong roi xuong gTTS ha tong
    log = capsys.readouterr().out
    assert "Edge dự phòng dùng giọng nam vi-VN-NamMinhNeural" in log
    assert "Invalid voice" not in log and "gTTS dự phòng" not in log


def test_rerun_retries_primary_engine_instead_of_cached_fallback_track(
    monkeypatch, tmp_path, capsys
):
    """stage_cache dung chung moi phien ban: luot truoc phai xuong gTTS (Edge sap) thi luot chay
    lai khong duoc dung lai track gTTS, ma phai thu lai Edge; track Edge thi duoc dung lai."""
    from pipeline.application.stage_cache import StageCache

    monkeypatch.setenv("TTS_ENGINE", "auto")
    state = {"edge_up": False}
    calls: list[str] = []

    class Edge:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def synthesize(self, text, path):
            calls.append("edge")
            if not state["edge_up"]:
                raise ConnectionClosedBeforeAudio(CLOSED_1006)
            _wav(path)

    class FakeGtts(Edge):
        def synthesize(self, text, path):
            calls.append("gtts")
            _wav(path)

    engines: list[str] = []
    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(
        dub,
        "evaluate_dub_quality",
        lambda **kw: engines.append(kw["tts_engine"]) or {"passed": True},
    )
    monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
    monkeypatch.setattr(dub, "build_dub_track", lambda *a, **kw: _wav(a[3]))
    monkeypatch.setattr(dub, "mux_audio_into_video", lambda *a, **kw: a[2].write_bytes(b"v"))
    monkeypatch.setattr(dub, "trim_clip_silence", lambda *a: 0)
    monkeypatch.setattr(dub, "time_stretch_to_duration", lambda *a, **kw: None)
    monkeypatch.setattr(dub, "_clip_duration_seconds", lambda p: 0.4)
    cache = StageCache(tmp_path / "stage_cache", "src")

    def run(version: str) -> None:
        dub.dub_and_export(
            [SubtitleSegment(0, 1, "Lấy nước."), SubtitleSegment(1, 2, "Nhận điểm.")],
            "vi",
            tmp_path / "a.mp4",
            tmp_path / f"w_{version}",
            tmp_path / f"out_{version}",
            "a",
            options=DubRenderOptions(voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10),
            providers=dub.Providers(edge=Edge, gtts=FakeGtts),
            stage_cache=cache,
        )

    run("v1")
    assert engines == ["gtts"] and calls.count("gtts") == 2 and calls[0] == "edge"

    state["edge_up"] = True
    calls.clear()
    capsys.readouterr()
    run("v2")
    assert engines[-1] == "edge" and calls == ["edge", "edge"]
    assert "Bỏ qua track lồng tiếng đã lưu bằng giọng dự phòng 'gtts'" in capsys.readouterr().out

    calls.clear()
    run("v3")
    assert engines[-1] == "edge" and calls == []
    assert "Dùng lại pacing.json" in capsys.readouterr().out


def test_gtts_male_tone_lowers_formants_only_twelve_percent():
    """Job 8de8ad94: gTTS ha 0.697 kem formant -30% (rubberband mac dinh) nghe tram duc. Gio cao
    do ~0.78 (165 Hz), formant chi -12%, them do ro chu; giong khong ha sau giu cach cu."""
    from pipeline.infrastructure.gtts_tts import (
        MALE_CLARITY_FILTER,
        MIN_FORMANT_SCALE,
        build_voice_filter,
    )

    pitch, speed = resolve_voice_profile("gemini:Fenrir", 6, 0)[3:]
    assert 0.76 <= pitch <= 0.79  # truoc day 0.697 (~148 Hz)
    male = build_voice_filter(pitch, speed)
    stages = male.split(",")
    assert stages[0] == f"rubberband=pitch={pitch / MIN_FORMANT_SCALE:.4f}:formant=preserved"
    assert stages[1] == f"rubberband=pitch={MIN_FORMANT_SCALE:.4f}:tempo={speed:.4f}"
    assert male.endswith(MALE_CLARITY_FILTER)
    assert (
        build_voice_filter(0.92, 1.05)
        == f"rubberband=pitch=0.9200:tempo=1.0500,{MALE_CLARITY_FILTER}"
    )


def test_gtts_clip_cache_and_primary_gtts_track_are_versioned_by_tone(monkeypatch, tmp_path):
    from pipeline.infrastructure.gtts_tts import GTTS_TONE_PROFILE

    seen: list[str] = []
    real_key = dub.key

    def spy_key(*parts):
        seen.append(repr(parts))
        return real_key(*parts)

    monkeypatch.setattr(dub, "key", spy_key)
    import hashlib
    import types

    clip_keys: list[str] = []

    def spy_md5(data=b""):
        clip_keys.append(data.decode("utf-8", "replace"))
        return hashlib.md5(data)

    monkeypatch.setattr(synth_module, "hashlib", types.SimpleNamespace(md5=spy_md5))
    for engine, expected in (("gtts", True), ("edge", False)):
        monkeypatch.setenv("TTS_ENGINE", engine)
        seen.clear()

        class Tts:
            def __init__(self, *a, **kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return None

            def synthesize(self, text, path):
                _wav(path)

        monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
        monkeypatch.setattr(dub, "evaluate_dub_quality", lambda **kw: {"passed": True})
        monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
        monkeypatch.setattr(dub, "build_dub_track", lambda *a, **kw: _wav(a[3]))
        monkeypatch.setattr(dub, "mux_audio_into_video", lambda *a, **kw: a[2].write_bytes(b"v"))
        monkeypatch.setattr(dub, "trim_clip_silence", lambda *a: 0)
        monkeypatch.setattr(dub, "time_stretch_to_duration", lambda *a, **kw: None)
        monkeypatch.setattr(dub, "_clip_duration_seconds", lambda p: 0.4)
        dub.dub_and_export(
            [SubtitleSegment(0, 1, "xin chào")],
            "vi",
            tmp_path / "a.mp4",
            tmp_path / f"w_{engine}",
            tmp_path / f"out_{engine}",
            "a",
            options=DubRenderOptions(voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10),
            providers=dub.Providers(edge=Tts, gtts=Tts),
        )
        speech = [p for p in seen if "voice-v3" in p]
        assert speech and (GTTS_TONE_PROFILE in speech[0]) is expected, engine

    gtts_clip_keys = [k for k in clip_keys if k.startswith("gtts|")]
    assert gtts_clip_keys and all(f"{GTTS_TONE_PROFILE}|0.870|1.123" in k for k in gtts_clip_keys)


def test_edge_proxy_env_forwarded_and_normalized(monkeypatch, clock, tmp_path):
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: True)
    tts = EdgeTTSSynthesizer("vi")

    monkeypatch.delenv("EDGE_TTS_PROXY", raising=False)
    tts.synthesize("Câu không proxy.", tmp_path / "a.wav")
    assert connections[-1].proxy is None

    monkeypatch.setenv("EDGE_TTS_PROXY", "  host.docker.internal:7890  ")
    tts.synthesize("Câu qua proxy.", tmp_path / "b.wav")
    assert connections[-1].proxy == "http://host.docker.internal:7890"

    monkeypatch.setenv("EDGE_TTS_PROXY", "http://127.0.0.1:10809")
    tts.synthesize_batch(
        [("Câu 1.", tmp_path / "c1.wav"), ("Câu 2.", tmp_path / "c2.wav")],
        attempts=1,
    )
    assert connections[-1].proxy == "http://127.0.0.1:10809"


def test_edge_proxy_masks_credentials_in_logs(monkeypatch, clock, tmp_path, capsys):
    _fake_edge(monkeypatch, clock, succeed=lambda n: True)
    monkeypatch.setenv("EDGE_TTS_PROXY", "http://alice:super-secret@host.docker.internal:7890")
    assert (
        edge_module.mask_proxy_url("http://alice:super-secret@host.docker.internal:7890")
        == "http://***@host.docker.internal:7890"
    )
    assert (
        edge_module.mask_proxy_url("http://host.docker.internal:7890")
        == "http://host.docker.internal:7890"
    )

    tts = EdgeTTSSynthesizer("vi")
    group = _entries(tts, tmp_path, 1)
    ready: set[int] = set()
    assert synth_module._synthesize_edge_group(group, ready, 1, None, True) is True

    log = capsys.readouterr().out
    assert "Edge TTS đang dùng proxy http://***@host.docker.internal:7890." in log
    assert "super-secret" not in log
    assert "alice" not in log


def test_edge_socks_proxy_fails_fast_without_aiohttp_socks_and_uses_connector_when_available(
    monkeypatch, clock, tmp_path
):
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: True)
    monkeypatch.setenv("EDGE_TTS_PROXY", "socks5://host.docker.internal:1080")
    monkeypatch.setitem(sys.modules, "aiohttp_socks", None)
    tts = EdgeTTSSynthesizer("vi")

    with pytest.raises(ValueError, match="aiohttp-socks"):
        tts.synthesize("Xin chào.", tmp_path / "fail.wav")
    assert clock.sleeps == []
    assert connections == []

    fake_socks = types.ModuleType("aiohttp_socks")

    class FakeProxyConnector:
        @staticmethod
        def from_url(url: str) -> tuple[str, str]:
            return ("proxy_connector", url)

    fake_socks.ProxyConnector = FakeProxyConnector
    monkeypatch.setitem(sys.modules, "aiohttp_socks", fake_socks)

    tts.synthesize("Xin chào.", tmp_path / "ok.wav")
    assert len(connections) == 1
    assert connections[0].proxy is None
    assert connections[0].connector == ("proxy_connector", "socks5://host.docker.internal:1080")
