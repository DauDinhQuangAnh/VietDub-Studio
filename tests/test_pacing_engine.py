"""Unit tests cho Adaptive Pacing Engine va trim_clip_silence."""

from pathlib import Path

import numpy as np
import soundfile as sf

from pipeline.application.pacing_engine import (
    DEFAULT_MAX_BASE_TEMPO,
    DEFAULT_MAX_TEMPO,
    DEFAULT_MIN_BASE_TEMPO,
    plan_adaptive_pacing,
)
from pipeline.infrastructure.audio_timing import trim_clip_silence


def test_sparse_video_keeps_natural_tempo_without_racing():
    # Video thoang (clip 2.0s trong khung 5.0s) giu nhip tu nhien 1.0x, khong ep nhanh vo co
    plan = plan_adaptive_pacing(
        clip_durations=[2.0, 2.0, 2.0],
        seg_starts=[0.0, 5.0, 10.0],
        seg_ends=[3.0, 8.0, 13.0],
        total_duration=15.0,
    )

    assert plan.stats.base_tempo == DEFAULT_MIN_BASE_TEMPO == 1.0
    assert plan.stats.overflow_count == 0
    assert all(p.effective_tempo == 1.0 for p in plan.placements)
    assert all(p.target_duration_sec is None for p in plan.placements)


def test_speaker_matched_pacing_respects_seg_ends_and_prevents_overlap():
    # Clip 0 (2.6s) vua [0.0, 3.0] -> giu 1.0x (khong stretch).
    # Clip 1 (3.4s) hoi dai hon [5.0, 8.0] nhung co khoang nghi toi 10.0 -> tang rat nhe <= 1.12x.
    # Clip 2 (4.0s) dai hon [10.0, 13.0] sat moc 13.0 -> tang vua du de khop, 0 overflow.
    plan = plan_adaptive_pacing(
        clip_durations=[2.6, 3.4, 4.0],
        seg_starts=[0.0, 5.0, 10.0],
        seg_ends=[3.0, 8.0, 13.0],
        total_duration=13.0,
    )

    assert plan.placements[0].effective_tempo == 1.0
    assert plan.placements[0].target_duration_sec is None
    assert 1.0 < plan.placements[1].effective_tempo <= DEFAULT_MAX_BASE_TEMPO
    assert 1.25 <= plan.placements[2].effective_tempo <= DEFAULT_MAX_TEMPO
    assert plan.stats.overflow_count == 0
    assert all(p.start_sec >= s for p, s in zip(plan.placements, [0.0, 5.0, 10.0], strict=True))


def test_dense_video_raises_global_base_tempo_smoothly():
    # Video cong nghe day thoai (clip 3.8s trong khung 3.0s) -> nang base_tempo len tran
    plan = plan_adaptive_pacing(
        clip_durations=[3.8, 3.6, 3.7, 3.5],
        seg_starts=[0.0, 3.0, 6.0, 9.0],
        total_duration=12.0,
    )

    assert plan.stats.base_tempo == DEFAULT_MAX_BASE_TEMPO
    assert plan.stats.max_tempo_used <= DEFAULT_MAX_TEMPO
    assert plan.stats.avg_tempo >= DEFAULT_MAX_BASE_TEMPO


def test_smart_micro_shift_avoids_overlap_when_previous_clip_overflows():
    # Clip 0 dai 4.2s trong khung 2.5s (ngay ca khi ep 1.42x van ~2.96s > 2.5s)
    # -> clip 1 duoc day nhe ve sau (nudged > 0) de giam chong lan giong.
    plan = plan_adaptive_pacing(
        clip_durations=[4.2, 1.5],
        seg_starts=[0.0, 2.5],
        total_duration=8.0,
    )

    assert plan.stats.nudged_count == 1
    assert plan.placements[1].nudged_sec > 0
    assert plan.placements[1].start_sec > 2.5


def test_trim_clip_silence_removes_dead_head_and_tail_padding(tmp_path: Path):
    sr = 24000
    head_silence = np.zeros(int(sr * 0.5), dtype=np.float32)
    t = np.linspace(0, 1.0, sr, dtype=np.float32)
    speech = 0.4 * np.sin(2 * np.pi * 220 * t)
    tail_silence = np.zeros(int(sr * 0.6), dtype=np.float32)
    full = np.concatenate([head_silence, speech, tail_silence])

    in_wav = tmp_path / "raw.wav"
    out_wav = tmp_path / "trimmed.wav"
    sf.write(str(in_wav), full, sr)

    removed = trim_clip_silence(in_wav, out_wav, threshold_db=-38.0, pad_ms=25)
    out_info = sf.info(str(out_wav))
    out_dur = out_info.frames / out_info.samplerate

    # Da cat gan het ~1.1s khoang lang thua (chi giu 25ms moi dau)
    assert removed > 0.95
    assert 1.0 <= out_dur <= 1.1


def test_trim_clip_silence_compresses_long_internal_pauses(tmp_path: Path):
    sr = 24000
    t = np.linspace(0, 0.5, int(sr * 0.5), dtype=np.float32)
    word1 = 0.4 * np.sin(2 * np.pi * 220 * t)
    long_pause = np.zeros(int(sr * 0.6), dtype=np.float32)  # 600ms khung giua cau
    word2 = 0.4 * np.sin(2 * np.pi * 330 * t)
    full = np.concatenate([word1, long_pause, word2])

    in_wav = tmp_path / "stutter.wav"
    out_wav = tmp_path / "smooth.wav"
    sf.write(str(in_wav), full, sr)

    removed = trim_clip_silence(
        in_wav,
        out_wav,
        compress_internal_pauses=True,
        max_internal_pause_ms=150,
        target_internal_pause_ms=80,
    )
    out_info = sf.info(str(out_wav))
    out_dur = out_info.frames / out_info.samplerate

    # 600ms pause rut xuong ~80ms -> loai bo ~0.52s, tong do dai con ~1.08s
    assert removed > 0.45
    assert 1.02 <= out_dur <= 1.15


def test_trim_clip_silence_preserves_natural_phrasing_breath_by_default(tmp_path: Path):
    sr = 24000
    t = np.linspace(0, 0.5, int(sr * 0.5), dtype=np.float32)
    word1 = 0.4 * np.sin(2 * np.pi * 220 * t)
    natural_breath = np.zeros(int(sr * 0.20), dtype=np.float32)  # 200ms lay hoi tu nhien
    word2 = 0.4 * np.sin(2 * np.pi * 330 * t)
    awkward_gap = np.zeros(int(sr * 0.65), dtype=np.float32)  # 650ms khoang khung qua dai
    word3 = 0.4 * np.sin(2 * np.pi * 440 * t)
    full = np.concatenate([word1, natural_breath, word2, awkward_gap, word3])

    in_wav = tmp_path / "breath.wav"
    out_wav = tmp_path / "gentle.wav"
    sf.write(str(in_wav), full, sr)

    removed = trim_clip_silence(in_wav, out_wav)
    out_info = sf.info(str(out_wav))
    out_dur = out_info.frames / out_info.samplerate

    # 200ms lay hoi duoc giu nguyen; chi 650ms gap duoc rut xuong ~160ms (~0.49s loai bo)
    assert 0.40 <= removed <= 0.56
    assert 1.80 <= out_dur <= 1.95


def test_vi_voice_presets_do_not_stack_rate_offset_and_use_male_voice():
    from pipeline.infrastructure.edge_tts import VI_VOICE_PRESETS, resolve_voice_profile

    for preset_id in VI_VOICE_PRESETS:
        voice, eff_rate, _pitch, _gp, _gs = resolve_voice_profile(preset_id, rate_percent=0)
        assert voice == "vi-VN-NamMinhNeural"
        assert eff_rate == 0
        _, custom_rate, _, _, _ = resolve_voice_profile(preset_id, rate_percent=10)
        assert custom_rate == 10


def test_build_dub_track_prevent_overlap_guarantees_zero_overlapping_voices(tmp_path: Path):
    from pipeline.infrastructure.audio_mixer import build_dub_track

    sr = 24000
    clip_a = tmp_path / "a.wav"
    clip_b = tmp_path / "b.wav"
    # Clip A: 3.0s constant +0.4; Clip B: 1.0s constant -0.3 bat dau tai 1.5s
    sf.write(str(clip_a), np.full(int(sr * 3.0), 0.4, dtype=np.float32), sr)
    sf.write(str(clip_b), np.full(int(sr * 1.0), -0.3, dtype=np.float32), sr)

    out_wav = tmp_path / "track.wav"
    build_dub_track(
        [(0.0, clip_a), (1.5, clip_b)],
        total_duration=3.5,
        sample_rate=sr,
        output_path=out_wav,
        prevent_overlap=True,
    )

    track, _ = sf.read(str(out_wav), dtype="float32")
    # Khoang guard 30ms truoc 1.5s ([1.475s .. 1.495s]) phai im lang tuyet doi
    guard_slice = track[int(1.475 * sr) : int(1.495 * sr)]
    assert float(np.max(np.abs(guard_slice))) < 1e-4

    # Tai 1.6s chi co clip B (-0.3), KHONG bi cong chong voi clip A (+0.4 -> +0.1)
    sample_at_1_6 = float(track[int(1.6 * sr)])
    assert abs(sample_at_1_6 - (-0.3)) < 1e-2


def test_acoustic_chunk_bounds_cuts_at_quietest_dip(tmp_path: Path):
    from pipeline.infrastructure.gemini_transcriber import _find_acoustic_chunk_bounds

    sr = 16000
    dur = 70.0
    t = np.linspace(0, dur, int(sr * dur), dtype=np.float32)
    audio = 0.35 * np.sin(2 * np.pi * 200 * t)
    # Tao 1 khoang lang thuc tu 28.0s den 29.0s (trong cua so 30s +/- 4s)
    audio[int(28.0 * sr) : int(29.0 * sr)] = 0.0
    wav_path = tmp_path / "long.wav"
    sf.write(str(wav_path), audio, sr)

    bounds = _find_acoustic_chunk_bounds(
        wav_path, total_duration=dur, target_chunk_sec=30.0, search_window_sec=4.0
    )
    assert len(bounds) >= 2
    first_cut = bounds[0][1]
    assert 27.95 <= first_cut <= 29.05


def test_rebalance_contiguous_segments_fixes_short_sentence_inflation():
    from pipeline.domain.subtitle_types import TranscriptSegment
    from pipeline.infrastructure.gemini_transcriber import _rebalance_contiguous_segments

    segs = [
        TranscriptSegment(start=0.0, end=8.0, text="你好世界"),  # 4 chars nhung bi cap 8s
        TranscriptSegment(
            start=8.0, end=10.0, text="这是一个非常长的中文科技视频解说句子用来测试时间分配"
        ),  # 24 chars nhung bi ep 2s
    ]
    balanced = _rebalance_contiguous_segments(segs)
    assert len(balanced) == 2
    assert balanced[0].start == 0.0
    assert balanced[1].end == 10.0
    # Cau ngan phai duoc rut ngan dang ke, cau dai phai co nhieu thoi gian hon
    dur0 = balanced[0].end - balanced[0].start
    dur1 = balanced[1].end - balanced[1].start
    assert dur0 < 4.5
    assert dur1 > 5.5


def test_snap_segments_to_acoustic_pauses_locks_boundaries_to_waveform(tmp_path: Path):
    from pipeline.domain.subtitle_types import TranscriptSegment
    from pipeline.infrastructure.gemini_transcriber import _snap_segments_to_acoustic_pauses

    sr = 16000
    dur = 6.0
    t = np.linspace(0, dur, int(sr * dur), dtype=np.float32)
    audio = 0.35 * np.sin(2 * np.pi * 220 * t)
    # Tao 1 khoang lang thuc tu 2.40s den 2.80s
    audio[int(2.4 * sr) : int(2.8 * sr)] = 0.0
    wav_path = tmp_path / "pauses.wav"
    sf.write(str(wav_path), audio, sr)

    # LLM dat moc lech 0.4s (dat o 3.0s thay vi 2.4-2.8s)
    segs = [
        TranscriptSegment(start=0.0, end=3.0, text="第一句技术解说"),
        TranscriptSegment(start=3.0, end=6.0, text="第二句技术解说"),
    ]
    snapped = _snap_segments_to_acoustic_pauses(segs, wav_path)
    # Phai neo lai dung khoang lang thuc [2.40s .. 2.80s]
    assert 2.35 <= snapped[0].end <= 2.45
    assert 2.75 <= snapped[1].start <= 2.85


def test_align_sentence_boundaries_merges_multi_sentence_segment():
    from pipeline.infrastructure.edge_tts import _align_sentence_boundaries

    texts = ["Câu một. Câu hai.", "Câu ba."]
    bounds = [
        (0.1, 1.0, "Câu một."),
        (1.2, 1.0, "Câu hai."),
        (2.4, 1.1, "Câu ba."),
    ]
    spans = _align_sentence_boundaries(texts, bounds)
    assert spans is not None
    assert len(spans) == 2
    assert spans[0] == (0.1, 2.2)
    assert spans[1] == (2.4, 3.5)
