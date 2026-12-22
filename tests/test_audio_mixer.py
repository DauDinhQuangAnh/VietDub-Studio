"""Test build_dub_track + _build_mux_command - dung soundfile/numpy tao clip
gia va kiem tra lenh ffmpeg duoc dung dung, khong can model TTS/ffmpeg that.
"""

import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from pipeline.application.quality_gate import probe_audio_volume
from pipeline.infrastructure.audio_mixer import (
    FINAL_LIMITER,
    HTX_VOICE_FILTER,
    _build_burn_command,
    _build_mux_command,
    build_dub_track,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="can ffmpeg that")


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
    assert "alimiter=limit=0.80:attack=5:release=50:level=disabled" in filter_arg


@pytest.mark.parametrize("music", [None, Path("music.wav")])
def test_htx_mastering_eq_is_only_on_dub_track(music):
    args = (Path("in.mp4"), Path("dub.wav"), Path("out.mp4"))
    opts = {"original_volume": 0.0, "bgm_path": music, "mastering_voice": "vi-preset:tiktok_review"}
    cmd = _build_mux_command(*args, broadcast_mastering=True, **opts)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count(HTX_VOICE_FILTER) == 1
    assert f"[1:a:0]{HTX_VOICE_FILTER}" in graph
    assert "equalizer=f=220" not in graph
    raw = _build_mux_command(*args, broadcast_mastering=False, **opts)
    assert HTX_VOICE_FILTER not in " ".join(raw)


@needs_ffmpeg
def test_htx_eq_reduces_boom_without_changing_pitch_or_duration(tmp_path):
    sr = 24000
    t = np.arange(2 * sr) / sr
    src = tmp_path / "voice.wav"
    sf.write(src, 0.12 * np.sin(2 * np.pi * 250 * t) + 0.02 * np.sin(2 * np.pi * 2000 * t), sr)
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(src),
            "-af",
            HTX_VOICE_FILTER,
            "-ar",
            str(sr),
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    audio = np.frombuffer(result.stdout, dtype="<f4")
    assert abs(len(audio) - len(t)) < 0.01 * sr
    spectrum = np.abs(np.fft.rfft(audio[sr // 2 : sr + sr // 2] * np.hanning(sr)))
    assert np.argmax(spectrum) == 250
    assert spectrum[250] / spectrum[2000] < 3.0  # input ratio 6:1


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


def test_burn_command_vertical_9x16_combines_blur_and_ass_in_single_pass():
    cmd = _build_burn_command(
        Path("in.mp4"), "subs.ass", Path("out.mp4"), crf=23, preset="veryfast", vertical_9x16=True
    )
    assert "-vf" not in cmd
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "scale=1080:1920" in graph
    assert "scale=1080:-2:force_original_aspect_ratio=decrease" in graph
    assert "overlay=(W-w)/2:(H-h)/2,setsar=1,ass=subs.ass[vout]" in graph
    assert cmd[cmd.index("-map") + 1] == "[vout]"


@needs_ffmpeg
def test_burn_subtitles_vertical_9x16_outputs_1080x1920_mp4(tmp_path: Path):
    from pipeline.domain.subtitle_types import SubtitleSegment
    from pipeline.export.subtitle_export import (
        SubtitleStyle,
        tiktok_vertical_subtitle_style,
        to_ass,
    )
    from pipeline.infrastructure.audio_mixer import burn_subtitles
    from pipeline.infrastructure.audio_timing import probe_video_dimensions

    src = tmp_path / "landscape.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=1",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src),
    )  # fmt: skip
    style, convert = tiktok_vertical_subtitle_style(SubtitleStyle(), (640, 360))
    assert convert is True
    ass_file = tmp_path / "sub.ass"
    ass_file.write_text(
        to_ass([SubtitleSegment(0.0, 0.9, "Phụ đề Cổ điển trải rộng sát dưới video.")], style),
        encoding="utf-8",
    )
    out = tmp_path / "vertical.mp4"
    burn_subtitles(src, ass_file, out, quality="fast", vertical_9x16=True)
    assert probe_video_dimensions(out) == (1080, 1920)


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
        "[dub][bgm_out]amix=inputs=2:duration=first:normalize=0,"
        "alimiter=limit=0.80:attack=5:release=50:level=disabled[aout]" in filter_arg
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


def test_mux_command_harmonious_original_music_leveling_without_ducking():
    from pipeline.infrastructure.audio_mixer import ORIGINAL_MUSIC_LEVELER

    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.0,
        dub_volume=1.0,
        ducking=False,
        broadcast_mastering=True,
        bgm_path=Path("orig_inst.wav"),
        bgm_volume=1.0,
        bgm_ducking=False,
        bgm_leveling=True,
    )
    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert ORIGINAL_MUSIC_LEVELER in filter_arg
    assert "sidechaincompress" not in filter_arg
    assert "volume=1.0[bgm_out]" in filter_arg


def test_mux_command_blends_original_voice_percent_with_leveled_instrumental():
    from pipeline.infrastructure.audio_mixer import ORIGINAL_MUSIC_LEVELER

    cmd = _build_mux_command(
        Path("in.mp4"),
        Path("dub.wav"),
        Path("out.mp4"),
        original_volume=0.1,
        dub_volume=1.0,
        ducking=False,
        broadcast_mastering=True,
        bgm_path=Path("orig_inst.wav"),
        bgm_volume=0.9,
        bgm_ducking=False,
        bgm_leveling=True,
    )
    filter_arg = cmd[cmd.index("-filter_complex") + 1]
    assert ORIGINAL_MUSIC_LEVELER in filter_arg
    assert "volume=0.9[bgm_out]" in filter_arg
    assert "volume=0.1[bg_out]" in filter_arg
    assert "sidechaincompress" not in filter_arg
    assert "[dub][bgm_out][bg_out]amix=inputs=3:duration=first:normalize=0" in filter_arg


def test_legacy_background_music_config_is_stripped_safely():
    from pipeline.application.job_helpers import summarize_job_config
    from pipeline.domain.job_options import normalize_options

    legacy = {
        "audio": {"preserve_original_music": True, "original_music_volume": 0.95},
        "background_music": {
            "enabled": True,
            "filename": "lofi.mp3",
            "stored_name": "bgm_1234_lofi.mp3",
            "volume": 0.25,
        },
    }
    normalized = normalize_options(legacy)
    assert "background_music" not in normalized
    assert normalized["audio"]["preserve_original_music"] is True
    summary = summarize_job_config(legacy)
    assert summary is not None
    assert "bgm_enabled" not in summary
    assert summary["preserve_original_music"] is True


def _ffmpeg(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["ffmpeg", "-hide_banner", "-y", *args], check=True, capture_output=True, text=True
    )


@needs_ffmpeg
def test_final_limiter_disables_auto_level_so_ceiling_stays_below_full_scale(tmp_path: Path):
    hot = tmp_path / "hot.wav"
    # Nhieu hong vuot 0 dBFS (dinh ~+2.5 dB) de limiter chac chan phai lam viec.
    _ffmpeg(
        "-f", "lavfi", "-i", "anoisesrc=seed=9:d=3:c=pink:a=1.0:r=48000,volume=1.8",
        "-c:a", "pcm_f32le", str(hot),
    )  # fmt: skip
    peaks = {}
    for name, limiter in (("auto_level", "alimiter=limit=0.88:attack=5:release=50"),
                          ("final", FINAL_LIMITER)):  # fmt: skip
        out = tmp_path / f"{name}.wav"
        _ffmpeg("-i", str(hot), "-af", limiter, "-c:a", "pcm_f32le", str(out))
        stats = _ffmpeg(
            "-i", str(out), "-af", "astats=measure_overall=Peak_level:measure_perchannel=none",
            "-f", "null", "-",
        ).stderr  # fmt: skip
        peaks[name] = float(re.findall(r"Peak level dB: (-?[\d.]+)", stats)[-1])
    # Auto level (mac dinh) nhan lai 1/limit -> dinh dung 0 dBFS du ha limit xuong 0.88.
    assert peaks["auto_level"] > -0.05
    assert peaks["final"] <= -1.0


@needs_ffmpeg
@pytest.mark.parametrize("seed", [9, 80])
def test_hot_mix_after_aac_keeps_max_volume_below_zero_db(tmp_path: Path, seed: int):
    video, dub, out = tmp_path / "in.mp4", tmp_path / "dub.wav", tmp_path / "out.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=black:s=64x64:r=25:d=6",
        "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=6:c=pink:a=0.9:r=48000,lowpass=f=5000",
        "-shortest", "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k", str(video),
    )  # fmt: skip
    voice = "+".join(f"{0.9 / k:.3f}*sin(2*PI*{130 * k}*t)" for k in range(1, 9))
    _ffmpeg(
        "-f", "lavfi", "-i", f"aevalsrc=({voice})*(0.55+0.45*sin(2*PI*4*t)):s=24000:d=6",
        "-ac", "1", str(dub),
    )  # fmt: skip
    for ducking in (False, True):
        cmd = _build_mux_command(
            video, dub, out, original_volume=1.0, ducking=ducking, broadcast_mastering=True
        )
        subprocess.run(cmd, check=True, capture_output=True)
        assert cmd[cmd.index("-b:a") + 1] == "192k"
        mean_db, max_db = probe_audio_volume(out)
        # Quality Gate doi max_volume < 0 dB; giu them khoang an toan cho AAC.
        assert max_db is not None and max_db < -0.2, (ducking, mean_db, max_db)
