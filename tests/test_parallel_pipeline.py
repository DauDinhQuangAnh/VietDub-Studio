"""Tests for bounded 2-lane parallel execution and cross-process CPU resource guards."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from pipeline.application import dubbing_workflow as dub
from pipeline.application.media_prep import (
    INSTRUMENTAL_CACHE_NAME,
    VERTICAL_BASE_CACHE_NAME,
    MediaPrepHandle,
    instrumental_cache_key,
    vertical_base_cache_key,
)
from pipeline.application.speech_synthesis import Providers
from pipeline.application.stage_cache import StageCache
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.resource_guard import cpu_heavy_slot, video_encode_args


def test_cpu_heavy_slot_enforces_max_concurrency_and_cancellation(tmp_path):
    active = 0
    peak_active = 0
    lock = threading.Lock()
    entered_two = threading.Event()
    release_all = threading.Event()
    errors: list[BaseException] = []

    def _worker():
        nonlocal active, peak_active
        try:
            with cpu_heavy_slot(max_slots=2, lock_dir=tmp_path):
                with lock:
                    active += 1
                    peak_active = max(peak_active, active)
                    if active == 2:
                        entered_two.set()
                release_all.wait(timeout=2.0)
                with lock:
                    active -= 1
        except BaseException as exc:
            errors.append(exc)

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    assert entered_two.wait(timeout=2.0)

    # Third caller must cancel immediately instead of blocking when both slots are busy
    cancel_flag = True
    with (
        pytest.raises(RuntimeError, match="đã bị hủy"),
        cpu_heavy_slot(max_slots=2, cancel_check=lambda: cancel_flag, lock_dir=tmp_path),
    ):
        pass

    # Third non-cancelled caller waits until one slot frees up, never exceeding peak=2
    t3 = threading.Thread(target=_worker)
    t3.start()
    time.sleep(0.2)
    assert peak_active == 2

    release_all.set()
    t1.join(timeout=3.0)
    t2.join(timeout=3.0)
    t3.join(timeout=3.0)
    assert not errors
    assert peak_active == 2


def test_media_prep_runs_uvr_then_vertical_serially_in_parallel_with_main(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source-video-bytes")
    cache = StageCache(tmp_path / "stage_cache", "src-key-1")

    events: list[tuple[str, float]] = []
    t0 = time.monotonic()

    def _fake_uvr(src: Path, out_wav: Path, *, cancel_check=None) -> Path:
        events.append(("uvr_start", time.monotonic() - t0))
        time.sleep(0.15)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        out_wav.write_bytes(b"fake-uvr-wav")
        events.append(("uvr_end", time.monotonic() - t0))
        return out_wav

    def _fake_vertical(src: Path, out_mp4: Path, *, threads=None, cancel_check=None) -> Path:
        events.append(("vert_start", time.monotonic() - t0))
        assert threads is not None and threads >= 1
        time.sleep(0.15)
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        out_mp4.write_bytes(b"fake-vertical-mp4")
        events.append(("vert_end", time.monotonic() - t0))
        return out_mp4

    with MediaPrepHandle(
        source_video=source,
        work_dir=tmp_path / "work",
        stage_cache=cache,
        preserve_original_music=True,
        prebuild_vertical_base=True,
        enabled=True,
        extract_instrumental_fn=_fake_uvr,
        convert_vertical_fn=_fake_vertical,
        probe_dimensions_fn=lambda _p: (1080, 1920),
    ) as prep:
        assert prep.started_background is True
        # Main lane work runs concurrently with UVR + vertical prebuild
        time.sleep(0.32)
        inst = prep.wait_instrumental()
        vert = prep.wait_vertical_base()

    elapsed = time.monotonic() - t0
    assert inst is not None and inst.is_file()
    assert vert is not None and vert.is_file()

    # Inside the Media-Prep lane, UVR must finish strictly BEFORE vertical_base starts
    names = [name for name, _ in events]
    assert names == ["uvr_start", "uvr_end", "vert_start", "vert_end"]
    # Running in parallel with main lane (0.32s) finishes well under serial sum (0.62s)
    assert elapsed < 0.55

    # Second run with identical StageCache hits cache without spawning a background thread
    with MediaPrepHandle(
        source_video=source,
        work_dir=tmp_path / "work2",
        stage_cache=cache,
        preserve_original_music=True,
        prebuild_vertical_base=True,
        enabled=True,
        extract_instrumental_fn=lambda *_a, **_k: pytest.fail("Should hit UVR cache"),
        convert_vertical_fn=lambda *_a, **_k: pytest.fail("Should hit vertical cache"),
        probe_dimensions_fn=lambda _p: (1080, 1920),
    ) as prep2:
        assert prep2.started_background is False
        assert prep2.wait_instrumental() == cache.path(
            INSTRUMENTAL_CACHE_NAME, instrumental_cache_key("src-key-1")
        )
        assert prep2.wait_vertical_base() == cache.path(
            VERTICAL_BASE_CACHE_NAME, vertical_base_cache_key("src-key-1")
        )


def test_media_prep_disabled_and_clean_abort_on_main_error(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    called = False

    with MediaPrepHandle(
        source_video=source,
        work_dir=tmp_path / "work",
        preserve_original_music=True,
        prebuild_vertical_base=True,
        enabled=False,
        extract_instrumental_fn=lambda *_a, **_k: pytest.fail("Disabled prep should not run"),
    ) as prep:
        assert prep.started_background is False
        assert prep.wait_instrumental() is None
        assert prep.wait_vertical_base() is None

    # When main lane raises, __exit__ sets stop_event so background UVR stops promptly
    stopped_observed = threading.Event()

    def _cancellable_uvr(src: Path, out_wav: Path, *, cancel_check=None) -> Path:
        nonlocal called
        called = True
        for _ in range(50):
            if cancel_check and cancel_check():
                stopped_observed.set()
                raise RuntimeError("cancelled")
            time.sleep(0.02)
        return out_wav

    with (
        pytest.raises(ValueError, match="main failed"),
        MediaPrepHandle(
            source_video=source,
            work_dir=tmp_path / "work_abort",
            preserve_original_music=True,
            prebuild_vertical_base=True,
            enabled=True,
            extract_instrumental_fn=_cancellable_uvr,
            convert_vertical_fn=lambda *_a, **_k: pytest.fail("Should not start after abort"),
        ),
    ):
        time.sleep(0.05)
        raise ValueError("main failed")

    assert called is True
    assert stopped_observed.is_set()


def test_dub_and_export_reuses_prebaked_vertical_and_instrumental(tmp_path, monkeypatch):
    source = tmp_path / "landscape.mp4"
    source.write_bytes(b"fake-landscape-video")
    cache = StageCache(tmp_path / "stage_cache", "src-landscape")

    # Pre-populate StageCache with instrumental + vertical_base (as produced by MediaPrepHandle)
    inst_src = tmp_path / "inst_src.wav"
    sr = 48_000
    sf.write(str(inst_src), np.zeros((sr, 2), dtype=np.float32), sr, subtype="PCM_16")
    cache.save(
        "instrumental.json",
        instrumental_cache_key("src-landscape"),
        True,
        INSTRUMENTAL_CACHE_NAME,
        inst_src,
    )
    vert_src = tmp_path / "vert_src.mp4"
    vert_src.write_bytes(b"fake-9x16-video-with-original-audio")
    cache.save(
        "vertical_base.json",
        vertical_base_cache_key("src-landscape"),
        True,
        VERTICAL_BASE_CACHE_NAME,
        vert_src,
    )

    class _FakeLocalSynth:
        _handles_own_retries = True

        def __init__(self, voice, language="vi", rate_percent=0, pitch_hz=0):
            self.voice = voice

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def synthesize(self, text: str, output_path: Path):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            t = np.linspace(0.0, 0.8, int(0.8 * sr), endpoint=False)
            wave = (0.2 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
            sf.write(str(output_path), wave, sr, subtype="PCM_16")
            return output_path

    mux_calls: list[dict] = []

    def _fake_mux(video_path: Path, audio_path: Path, output_path: Path, **kwargs):
        mux_calls.append({"video_path": video_path, "output_path": output_path, **kwargs})
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"final-9x16-dubbed-mp4")

    monkeypatch.setattr(
        dub, "probe_video_dimensions", lambda p: (1920, 1080) if p == source else (1080, 1920)
    )
    monkeypatch.setattr(dub, "probe_duration_seconds", lambda _p: 3.0)
    monkeypatch.setattr(dub, "mux_audio_into_video", _fake_mux)
    monkeypatch.setattr(
        dub,
        "extract_original_instrumental",
        lambda *_a, **_k: pytest.fail("Should reuse cached/prepped instrumental"),
    )
    monkeypatch.setattr(
        dub,
        "evaluate_dub_quality",
        lambda **_k: {"overall_score": 95, "grade": "A", "metrics": {}},
    )
    monkeypatch.setattr(dub, "write_quality_report", lambda *_a, **_k: None)

    out_dir = tmp_path / "out"
    segments = [SubtitleSegment(start=0.0, end=1.5, text="Xin chào các bạn.", speaker="SPEAKER_00")]
    opts = dub.DubRenderOptions(
        voice="local:tien-dat",
        original_volume=0.1,
        preserve_original_music=True,
        original_music_volume=1.0,
        original_music_ducking=False,
        burn_subtitles=False,
        auto_pacing=False,
    )

    with MediaPrepHandle(
        source_video=source,
        work_dir=tmp_path / "work",
        stage_cache=cache,
        preserve_original_music=True,
        prebuild_vertical_base=True,
        enabled=True,
    ) as prep:
        result = dub.dub_and_export(
            segments=segments,
            target_language="vi",
            source_video=source,
            work_dir=tmp_path / "work",
            out_dir=out_dir,
            stem="clip",
            options=opts,
            providers=Providers(local=_FakeLocalSynth),
            stage_cache=cache,
            media_prep=prep,
        )

    assert result == out_dir / "clip.vi.dubbed.mp4"
    assert result.is_file()
    assert len(mux_calls) == 1
    # Mux directly onto prebaked 9:16 vertical_base (zero second libx264 pass!)
    assert mux_calls[0]["video_path"].name == VERTICAL_BASE_CACHE_NAME
    assert mux_calls[0]["output_path"] == result
    assert mux_calls[0]["bgm_path"].name == INSTRUMENTAL_CACHE_NAME
    assert mux_calls[0]["original_volume"] == pytest.approx(0.1)
    assert mux_calls[0]["bgm_volume"] == pytest.approx(0.9)


def test_video_encode_args_and_nvenc_fallback(tmp_path, monkeypatch):
    nvenc_cmd = video_encode_args(crf=20, cpu_preset="veryfast", threads=4, use_nvenc=True)
    assert "h264_nvenc" in nvenc_cmd
    assert "-cq" in nvenc_cmd and "20" in nvenc_cmd
    assert "-threads" not in nvenc_cmd

    cpu_cmd = video_encode_args(crf=20, cpu_preset="veryfast", threads=4, use_nvenc=False)
    assert "libx264" in cpu_cmd
    assert "-crf" in cpu_cmd and "20" in cpu_cmd
    assert "-threads" in cpu_cmd and "4" in cpu_cmd

    # Verify burn_subtitles tries h264_nvenc first and falls back to libx264 cleanly
    import subprocess

    from pipeline.infrastructure import audio_mixer

    seen_codecs: list[str] = []

    def _fake_run(cmd, **_kwargs):
        idx = cmd.index("-c:v")
        codec = cmd[idx + 1]
        seen_codecs.append(codec)
        if codec == "h264_nvenc":
            raise subprocess.CalledProcessError(1, cmd, stderr="nvenc busy")
        Path(cmd[-1]).write_bytes(b"burned-mp4")

    monkeypatch.setattr(audio_mixer, "nvenc_available", lambda: True)
    monkeypatch.setattr(audio_mixer.subprocess, "run", _fake_run)

    vid = tmp_path / "in.mp4"
    vid.write_bytes(b"video")
    sub = tmp_path / "in.ass"
    sub.write_text("[Script Info]\n", encoding="utf-8")
    out = tmp_path / "out.mp4"

    audio_mixer.burn_subtitles(vid, sub, out, vertical_9x16=True)
    assert seen_codecs == ["h264_nvenc", "libx264"]
    assert out.read_bytes() == b"burned-mp4"

    # Verify convert_to_vertical_9x16 tries h264_nvenc first and falls back to libx264 cleanly
    from pipeline.infrastructure import tiktok_publisher

    vert_codecs: list[str] = []

    def _fake_vert_run(cmd, **_kwargs):
        idx = cmd.index("-c:v")
        codec = cmd[idx + 1]
        vert_codecs.append(codec)
        if codec == "h264_nvenc":
            raise subprocess.CalledProcessError(1, cmd, stderr="nvenc unavailable")
        Path(cmd[-1]).write_bytes(b"vertical-mp4")

    monkeypatch.setattr(tiktok_publisher, "nvenc_available", lambda: True)
    monkeypatch.setattr(tiktok_publisher, "run_cancellable_subprocess", _fake_vert_run)

    vert_out = tmp_path / "vert.mp4"
    tiktok_publisher.convert_to_vertical_9x16(vid, vert_out, threads=4)
    assert vert_codecs == ["h264_nvenc", "h264_nvenc", "libx264"]
    assert vert_out.read_bytes() == b"vertical-mp4"
