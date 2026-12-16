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
            connect_timeout=10,
            receive_timeout=60,
            max_retries=2,
        ):
            self.text, self.voice, self.rate, self.pitch = text, voice, rate, pitch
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
    # Truoc day 0.98 x 1.10 = 1.078 (~229 Hz, giong nu). gTTS goc ~210 Hz -> 0.80 ~ 168 Hz,
    # ngang NamMinh HTX (161 Hz), khong con 0.74 (148 Hz) tram duc.
    assert gtts_pitch == MALE_GTTS_PITCH_RANGE[1] == 0.80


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


def test_old_gemini_voice_config_is_locked_to_namminh(monkeypatch, clock, tmp_path, capsys):
    """Job 8de8ad94 chon `gemini:Fenrir` +6% 0Hz: Gemini het quota, Edge nhan nguyen ten giong
    Gemini roi roi xuong gTTS tram. Gio giong tieng Viet khoa cung: chay lai cau hinh cu doc
    thang bang Edge NamMinh +8% +10Hz, khong goi Gemini, khong xuong gTTS."""
    connections = _fake_edge(monkeypatch, clock, succeed=lambda n: True)
    gtts_calls: list[str] = []
    gemini_created: list[str] = []

    class QuotaGemini:
        def __init__(self, voice, language):
            gemini_created.append(voice)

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

    assert connections and {(c.voice, c.rate, c.pitch) for c in connections} == {
        ("vi-VN-NamMinhNeural", "+8%", "+10Hz")
    }
    assert gtts_calls == [] and gemini_created == []
    log = capsys.readouterr().out
    assert "Invalid voice" not in log and "gTTS dự phòng" not in log


def test_dead_edge_falls_to_azure_namminh_before_gtts(monkeypatch, tmp_path, capsys):
    """Edge vi-VN dong 1006 hang loat: co khoa Azure thi doc lai ca video bang Azure Speech
    (cung giong NamMinh + prosody HTX), khong roi xuong gTTS ha tong."""
    import io

    import pipeline.infrastructure.azure_tts as azure_module

    monkeypatch.setenv("TTS_ENGINE", "auto")
    monkeypatch.setenv("AZURE_SPEECH_KEY", "azure-test-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "southeastasia")
    ssml_sent: list[str] = []
    gtts_calls: list[str] = []

    def fake_urlopen(request, timeout):
        ssml_sent.append(request.data.decode("utf-8"))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as out:
            out.setparams((1, 2, 24000, 0, "NONE", ""))
            out.writeframes(bytes(9600))

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return None

        return Response(buf.getvalue())

    monkeypatch.setattr(azure_module.urllib.request, "urlopen", fake_urlopen)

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
        def synthesize(self, text, path):
            gtts_calls.append(text)
            _wav(path)

    quality: dict = {}
    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(
        dub, "evaluate_dub_quality", lambda **kw: quality.update(kw) or {"passed": True}
    )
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
        options=DubRenderOptions(voice="vi-preset:tiktok_review", rate_percent=8, pitch_hz=10),
        providers=dub.Providers(edge=DeadEdge, gtts=FakeGtts),
    )

    assert len(ssml_sent) == 2 and gtts_calls == []
    assert all("vi-VN-NamMinhNeural" in s and 'rate="+8%" pitch="+10Hz"' in s for s in ssml_sent)
    assert quality.get("tts_engine") == "azure"
    log = capsys.readouterr().out
    assert "chạy lại toàn bộ bằng 'azure'" in log
    assert "gTTS dự phòng" not in log and "azure-test-key" not in log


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
    assert build_voice_filter(0.92, 1.05) == "rubberband=pitch=0.9200:tempo=1.0500"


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
    assert gtts_clip_keys and all(GTTS_TONE_PROFILE in k for k in gtts_clip_keys)


def test_vietnamese_voice_is_hard_locked_everywhere(monkeypatch):
    """Nguoi dung chot giong NamMinh (preset HTX +8% +10Hz) cho tieng Viet, khong doi duoc."""
    from pipeline.domain.job_options import (
        LOCKED_VI_PITCH_HZ,
        LOCKED_VI_RATE_PERCENT,
        LOCKED_VI_VOICE,
        locked_voice_settings,
        normalize_options,
    )

    locked = (LOCKED_VI_VOICE, LOCKED_VI_RATE_PERCENT, LOCKED_VI_PITCH_HZ)
    assert locked == ("vi-preset:tiktok_review", 8, 10)
    for raw in (
        {},
        {"dubbing": {"voice": "gemini:Fenrir", "rate_percent": 6, "pitch_hz": 0}},
        {"dubbing": {"voice": "vi-VN-HoaiMyNeural", "rate_percent": -30, "pitch_hz": -20}},
    ):
        d = normalize_options(raw)["dubbing"]
        assert (d["voice"], d["rate_percent"], d["pitch_hz"]) == locked
    # Ngon ngu khac van chon giong tu do.
    en = {"dubbing": {"target_language": "en", "voice": "en-US-GuyNeural"}}
    d = normalize_options(en)["dubbing"]
    assert (d["voice"], d["rate_percent"], d["pitch_hz"]) == ("en-US-GuyNeural", 0, 0)
    assert locked_voice_settings("en", "x", 3, 4) == ("x", 3, 4)

    sent: list[tuple] = []
    monkeypatch.setattr(
        edge_module,
        "resolve_voice_profile",
        lambda v, r, p: sent.append((v, r, p)) or (_ for _ in ()).throw(StopIteration),
    )
    with pytest.raises(StopIteration):
        edge_module.synthesize_sample("vi", "gemini:Puck", -10, -5)
    assert sent == [locked]
