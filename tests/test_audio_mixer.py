"""Test build_dub_track + _build_mux_command - dung soundfile/numpy tao clip
gia va kiem tra lenh ffmpeg duoc dung dung, khong can model TTS/ffmpeg that.
"""

from pathlib import Path

import numpy as np
import soundfile as sf

from pipeline.infrastructure.audio_mixer import (
    _build_burn_command,
    _build_mux_command,
    build_dub_track,
)


def test_clips_placed_at_correct_offset(tmp_path: Path):
    sample_rate = 1000
    clip_a = tmp_path / "a.wav"
    clip_b = tmp_path / "b.wav"
    sf.write(clip_a, np.ones(200, dtype=np.float32), sample_rate)
    sf.write(clip_b, np.full(100, 0.5, dtype=np.float32), sample_rate)

    output_path = tmp_path / "track.wav"
    build_dub_track(
        clips=[(0.0, clip_a), (0.5, clip_b)],
        total_duration=1.0,
        sample_rate=sample_rate,
        output_path=output_path,
    )

    track, rate = sf.read(output_path, dtype="float32")
    assert rate == sample_rate
    assert len(track) == sample_rate
    # atol noi long vi soundfile ghi wav mac dinh o PCM_16 (co sai so luong tu
    # hoa ~1/32768 khi doc lai), khong phai loi logic dat clip sai vi tri.
    assert np.allclose(track[:200], 1.0, atol=1e-3)
    assert np.allclose(track[500:600], 0.5, atol=1e-3)
    assert np.allclose(track[600:], 0.0, atol=1e-3)


def test_overlapping_clips_are_mixed_not_clobbered(tmp_path: Path):
    sample_rate = 1000
    clip_a = tmp_path / "a.wav"
    clip_b = tmp_path / "b.wav"
    sf.write(clip_a, np.full(400, 0.25, dtype=np.float32), sample_rate)
    sf.write(clip_b, np.full(100, 0.5, dtype=np.float32), sample_rate)

    output_path = tmp_path / "track.wav"
    build_dub_track(
        clips=[(0.0, clip_a), (0.2, clip_b)],
        total_duration=1.0,
        sample_rate=sample_rate,
        output_path=output_path,
    )

    track, _ = sf.read(output_path, dtype="float32")
    # Doan chong lan (0.2s-0.3s): 2 clip cong don, khong clip nao bi cat.
    assert np.allclose(track[200:300], 0.75, atol=1e-3)
    # Duoi clip A sau khi clip B ket thuc van con nguyen (khong bi ghi de mat).
    assert np.allclose(track[300:400], 0.25, atol=1e-3)


def test_summed_overlap_is_clipped_to_valid_range(tmp_path: Path):
    sample_rate = 1000
    clip_a = tmp_path / "a.wav"
    clip_b = tmp_path / "b.wav"
    sf.write(clip_a, np.full(100, 0.8, dtype=np.float32), sample_rate)
    sf.write(clip_b, np.full(100, 0.8, dtype=np.float32), sample_rate)

    output_path = tmp_path / "track.wav"
    build_dub_track(
        clips=[(0.0, clip_a), (0.0, clip_b)],
        total_duration=0.2,
        sample_rate=sample_rate,
        output_path=output_path,
    )

    track, _ = sf.read(output_path, dtype="float32")
    assert np.all(track <= 1.0)  # 0.8 + 0.8 bi clip ve 1.0, khong wrap/vo tieng


def test_clip_beyond_total_duration_is_dropped(tmp_path: Path):
    sample_rate = 1000
    clip = tmp_path / "late.wav"
    sf.write(clip, np.ones(50, dtype=np.float32), sample_rate)

    output_path = tmp_path / "track.wav"
    build_dub_track(
        clips=[(5.0, clip)],
        total_duration=1.0,
        sample_rate=sample_rate,
        output_path=output_path,
    )

    track, _ = sf.read(output_path, dtype="float32")
    assert np.allclose(track, 0.0)


def test_mux_command_replace_mode_maps_dub_audio_only():
    cmd = _build_mux_command(Path("in.mp4"), Path("dub.wav"), Path("out.mp4"), original_volume=0.0)

    assert "-filter_complex" not in cmd
    assert cmd[cmd.index("-map") + 1] == "0:v:0"
    assert "1:a:0" in cmd


def test_mux_command_replace_mode_with_dub_volume_uses_filter():
    cmd = _build_mux_command(
        Path("in.mp4"), Path("dub.wav"), Path("out.mp4"), original_volume=0.0, dub_volume=1.2
    )

    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=1.2" in filter_arg
    assert "[aout]" in cmd


def test_mux_command_keep_mode_mixes_with_reduced_original():
    cmd = _build_mux_command(Path("in.mp4"), Path("dub.wav"), Path("out.mp4"), original_volume=0.3)

    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=0.3" in filter_arg
    assert "amix=inputs=2" in filter_arg
    assert "normalize=0" in filter_arg
    assert "[aout]" in cmd  # map audio da tron, khong phai track goc


def test_mux_command_ducking_uses_sidechain_and_asplit():
    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.4,
        dub_volume=1.0,
        ducking=True,
    )

    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "sidechaincompress" in filter_arg
    # Track dub dung 2 lan (sidechain + tron output) nen phai asplit.
    assert "asplit=2" in filter_arg
    assert "amix=inputs=2" in filter_arg


def test_burn_command_uses_ass_filename_and_crf():
    cmd = _build_burn_command(Path("in.mp4"), "subs.ass", Path("out.mp4"), crf=18)

    assert cmd[cmd.index("-vf") + 1] == "ass=subs.ass"
    assert cmd[cmd.index("-crf") + 1] == "18"
    assert "libx264" in cmd


def test_mux_command_broadcast_mastering_applies_voice_chain_with_ducking():
    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.12,
        dub_volume=1.0,
        ducking=True,
        broadcast_mastering=True,
    )

    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "highpass=f=75" in filter_arg
    assert "equalizer=f=220" in filter_arg
    assert "equalizer=f=3200" in filter_arg
    assert "acompressor=" in filter_arg
    assert "loudnorm=I=-14:TP=-1.5:LRA=11" in filter_arg
    assert "aresample=48000" in filter_arg
    assert "sidechaincompress" in filter_arg
    assert "asplit=2" in filter_arg
    assert "alimiter=limit=0.95" in filter_arg


def test_mux_command_broadcast_mastering_replace_mode():
    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.0,
        broadcast_mastering=True,
    )

    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "loudnorm=I=-14:TP=-1.5:LRA=11" in filter_arg
    assert "[aout]" in cmd
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"


def test_burn_command_includes_fast_preset_and_faststart():
    cmd = _build_burn_command(
        Path("in.mp4"), "subs.ass", Path("out.mp4"), crf=23, preset="veryfast"
    )
    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"


def test_read_job_config_cache_invalidates_on_update(tmp_path: Path):
    import json
    import os

    from pipeline.application.job_helpers import read_job_config

    cfg_file = tmp_path / "job_config.json"
    cfg_file.write_text(json.dumps({"version": 1}), encoding="utf-8")
    first = read_job_config(tmp_path)
    assert first == {"version": 1}

    # Mutating returned dict must not pollute cache
    first["version"] = 999
    assert read_job_config(tmp_path) == {"version": 1}

    # Updating file with a newer mtime invalidates cache immediately
    cfg_file.write_text(json.dumps({"version": 2}), encoding="utf-8")
    st = cfg_file.stat()
    os.utime(cfg_file, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
    assert read_job_config(tmp_path) == {"version": 2}


def test_mux_command_with_bgm_smart_ducking_no_original():
    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.0,
        dub_volume=1.0,
        ducking=False,
        broadcast_mastering=True,
        bgm_path=Path("bgm.wav"),
        bgm_volume=0.25,
        bgm_ducking=True,
        bgm_ducking_strength="medium",
    )
    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "asplit=2[dub][sc_bgm]" in filter_arg
    assert "[bgm_raw][sc_bgm]sidechaincompress=" in filter_arg
    assert "volume=0.25[bgm_raw]" in filter_arg
    assert (
        "[dub][bgm_out]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]"
        in filter_arg
    )


def test_mux_command_with_bgm_and_original_both_ducking():
    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.12,
        dub_volume=1.0,
        ducking=True,
        broadcast_mastering=True,
        bgm_path=Path("bgm.wav"),
        bgm_volume=0.2,
        bgm_ducking=True,
        bgm_ducking_strength="strong",
    )
    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "asplit=3[dub][sc_orig][sc_bgm]" in filter_arg
    assert "[bg_raw][sc_orig]sidechaincompress=" in filter_arg
    assert "[bgm_raw][sc_bgm]sidechaincompress=threshold=0.018:ratio=9" in filter_arg
    assert "amix=inputs=3:duration=first:normalize=0" in filter_arg


def test_mux_command_subtle_ducking_allows_original_music_boost():
    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.0,
        dub_volume=1.0,
        ducking=False,
        broadcast_mastering=True,
        bgm_path=Path("orig_inst.wav"),
        bgm_volume=0.95,
        bgm_ducking=True,
        bgm_ducking_strength="subtle",
    )
    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=0.95[bgm_raw]" in filter_arg
    assert "[bgm_raw][sc_bgm]sidechaincompress=threshold=0.06:ratio=1.8" in filter_arg


def test_bgm_config_summary_and_version_diff():
    from pipeline.application.job_helpers import summarize_job_config
    from pipeline.application.job_versioning import compute_config_changes

    raw_v1 = {"background_music": {"enabled": False}}
    raw_v2 = {
        "background_music": {
            "enabled": True,
            "filename": "lofi.mp3",
            "volume": 0.25,
            "ducking": True,
            "ducking_strength": "medium",
            "trim_start_sec": 10.0,
            "trim_end_sec": 45.0,
        }
    }
    v1 = summarize_job_config(raw_v1)
    v2 = summarize_job_config(raw_v2)
    assert v1 is not None and v2 is not None
    assert v1["bgm_enabled"] is False
    assert v2["bgm_enabled"] is True
    assert v2["bgm_filename"] == "lofi.mp3"
    diffs = compute_config_changes(raw_v1, raw_v2)
    assert any("Nhạc nền: Tắt → Bật" in d for d in diffs)
