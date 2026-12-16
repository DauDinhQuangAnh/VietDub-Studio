"""Unit test cho Hook 3 giay dau: schema, ke hoach timeline, teaser, khoa cache, cau hook."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from pipeline.application import video_hook as vh
from pipeline.application.cached_subtitles import SubtitleStages, translation_inputs
from pipeline.application.job_helpers import hook_summary_label, summarize_job_config
from pipeline.application.job_versioning import compute_config_changes
from pipeline.application.stage_cache import StageCache, key
from pipeline.domain.job_options import normalize_options
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure import media_hook as mh
from pipeline.infrastructure.gemini_translator import DEFAULT_GEMINI_MODEL

HOOK_ON = {
    "trim_leading_silence": True,
    "teaser_mode": "auto",
    "teaser_duration_sec": 2.2,
    "teaser_badge_text": "Kết quả sau 3 ngày...",
    "verbal_hook_mode": "custom",
    "verbal_hook_text": "Đừng sạc iPhone kiểu này nữa...",
}


# ---------------------------------------------------------------- schema / tuong thich nguoc


def test_legacy_config_without_hook_normalizes_to_off():
    legacy = {
        "source": {"trim_seconds": 60, "source_language": "zh"},
        "dubbing": {"voice": "vi-preset:tiktok_review", "rate_percent": 8, "pitch_hz": 10},
        "subtitle": {"burn_in": True, "style": {"animation": "pop_scale"}},
        "meta": {"version": 3},
    }
    data = normalize_options(legacy)
    assert data["hook"] == {
        "trim_leading_silence": False,
        "teaser_mode": "off",
        "teaser_duration_sec": 2.2,
        "teaser_start_sec": None,
        "teaser_badge_text": None,
        "verbal_hook_mode": "off",
        "verbal_hook_text": None,
    }
    assert data["source"]["trim_end_seconds"] is None
    assert data == normalize_options(data)
    assert vh.prep_inputs(data) is None and vh.verbal_inputs(data) is None
    # HTX preset khong doi: giong nam, +10Hz, +8%.
    assert data["dubbing"]["pitch_hz"] == 10 and data["dubbing"]["rate_percent"] == 8


def test_hook_partial_values_and_text_cleanup():
    data = normalize_options(
        {"hook": {"teaser_mode": "auto", "teaser_badge_text": "   ", "verbal_hook_text": " a  b "}}
    )
    assert data["hook"]["teaser_duration_sec"] == 2.2
    assert data["hook"]["teaser_badge_text"] is None
    assert data["hook"]["verbal_hook_text"] == "a b"


@pytest.mark.parametrize(
    "hook",
    [
        {"verbal_hook_mode": "custom", "verbal_hook_text": "  "},
        {"teaser_mode": "manual"},
        {"teaser_duration_sec": 3.5},
        {"teaser_duration_sec": 1.0},
        {"teaser_mode": "boom"},
        {"teaser_badge_text": "x" * 61},
    ],
)
def test_invalid_hook_rejected(hook):
    with pytest.raises(ValidationError):
        normalize_options({"hook": hook})


def test_trim_end_bounds():
    assert normalize_options({"source": {"trim_end_seconds": 30}})["source"]["trim_end_seconds"]
    with pytest.raises(ValidationError):
        normalize_options({"source": {"trim_end_seconds": -1}})


def test_prep_and_verbal_inputs():
    data = normalize_options({"hook": HOOK_ON, "source": {"trim_end_seconds": 25}})
    assert vh.prep_inputs(data) == {
        "trim_leading_silence": True,
        "trim_end_seconds": 25.0,
        "teaser_mode": "auto",
        "teaser_duration_sec": 2.2,
    }
    assert vh.verbal_inputs(data) == {"mode": "custom", "text": HOOK_ON["verbal_hook_text"]}
    assert vh.badge_text(data) == "Kết quả sau 3 ngày..."
    only_end = normalize_options({"source": {"trim_end_seconds": 30}})
    assert vh.prep_inputs(only_end)["teaser_mode"] == "off"
    verbal_only = normalize_options({"hook": {"verbal_hook_mode": "auto_viral"}})
    assert vh.prep_inputs(verbal_only) is None
    assert vh.verbal_inputs(verbal_only) == {"mode": "auto_viral", "text": None}


# ---------------------------------------------------------------- ke hoach timeline


def _prep(**kw):
    base = {"trim_leading_silence": False, "trim_end_seconds": 0, "teaser_mode": "off"}
    return {**base, **kw}


def test_plan_trims_leading_silence_with_buffer():
    plan = vh.plan_hook(_prep(trim_leading_silence=True), duration=60, leading_silence_end=2.5)
    assert plan.main_start == pytest.approx(2.35)
    assert plan.prepared_duration == pytest.approx(57.65)
    short = vh.plan_hook(_prep(trim_leading_silence=True), duration=60, leading_silence_end=0.5)
    assert short.main_start == 0
    capped = vh.plan_hook(_prep(trim_leading_silence=True), duration=40, leading_silence_end=35)
    assert capped.main_start == pytest.approx(10.0)  # toi da 25% thoi luong


def test_plan_trim_end_and_test_mode():
    plan = vh.plan_hook(_prep(trim_end_seconds=30), duration=100)
    assert (plan.main_start, plan.main_end) == (0, 70)
    both = vh.plan_hook(_prep(trim_end_seconds=30), duration=100, trim_seconds=60)
    assert both.main_end == 60
    with pytest.raises(ValueError):
        vh.plan_hook(_prep(trim_end_seconds=99.5), duration=100)


def test_plan_auto_teaser_searches_55_to_85_percent():
    seen = {}

    def pick(lo, hi, length):
        seen.update(lo=lo, hi=hi, length=length)
        return hi - length

    prep = _prep(trim_leading_silence=True, teaser_mode="auto", teaser_duration_sec=2.2)
    plan = vh.plan_hook(prep, duration=102, leading_silence_end=2.15, fps=30, pick_auto=pick)
    assert plan.main_start == pytest.approx(2.0)
    assert seen["lo"] == pytest.approx(2 + 0.55 * 100)
    assert seen["hi"] == pytest.approx(2 + 0.85 * 100)
    assert plan.teaser_start == pytest.approx(seen["hi"] - 2.2)
    assert plan.teaser_duration == pytest.approx(2.2)
    assert plan.main_offset == pytest.approx(2.2)
    assert plan.to_prepared(2.0) == pytest.approx(2.2)
    assert plan.prepared_duration == pytest.approx(102.2)


def test_teaser_duration_snaps_to_frames():
    plan = vh.plan_hook(
        _prep(teaser_mode="auto", teaser_duration_sec=2.2),
        duration=30,
        fps=30000 / 1001,
        pick_auto=lambda lo, hi, n: lo,
    )
    frames = plan.teaser_duration * 30000 / 1001
    assert round(frames) == 66 and abs(frames - 66) < 1e-4


def test_manual_teaser_is_clamped_inside_kept_part():
    prep = _prep(
        teaser_mode="manual", teaser_duration_sec=2.0, teaser_start_sec=95, trim_end_seconds=10
    )
    plan = vh.plan_hook(prep, duration=100)
    assert plan.teaser_start == pytest.approx(88.0)
    assert plan.notes


def test_teaser_skipped_for_very_short_video():
    plan = vh.plan_hook(_prep(teaser_mode="auto", teaser_duration_sec=3.0), duration=4.0)
    assert not plan.has_teaser and plan.teaser_duration == 0 and plan.notes


def test_plan_roundtrip_dict():
    plan = vh.HookPlan(20, 2.35, 17, 10.9, 2.2, ("x",))
    assert vh.HookPlan.from_dict(json.loads(json.dumps(plan.to_dict()))) == plan


# ---------------------------------------------------------------- chon teaser


def test_pick_teaser_prefers_motion_and_energy_peak():
    motion = [(t / 4, 0.9 if 48 <= t < 56 else 0.02) for t in range(40, 80)]
    energy = [(t / 4, 0.8 if 48 <= t < 58 else 0.1) for t in range(40, 80)]
    assert vh.pick_teaser_start(motion, energy, 10.0, 20.0, 2.0) == pytest.approx(12.0)


def test_pick_teaser_without_data_uses_middle_and_ties_pick_earliest():
    assert vh.pick_teaser_start([], [], 10.0, 20.0, 2.0) == pytest.approx(14.0)
    flat = [(t / 4, 0.5) for t in range(40, 80)]
    assert vh.pick_teaser_start(flat, flat, 10.0, 20.0, 2.0) == pytest.approx(10.0)


def test_pick_teaser_snaps_to_following_scene_cut():
    times = [10 + i / 4 for i in range(16)]
    motion = [(t, 0.8 if t == 10.5 else 0.0) for t in times]
    energy = [(t, 1.0 if 10.25 <= t < 12.25 else 0.1) for t in times]
    # Diem tot nhat la 10.25 (mau tinh), canh moi bat dau o 10.5 -> teaser mo dung canh moi.
    assert vh.pick_teaser_start(motion, energy, 10.0, 14.0, 2.0) == pytest.approx(10.5)


# ---------------------------------------------------------------- khoa cache


def test_cache_keys_split_audio_and_video_identity():
    plan = vh.HookPlan(20, 2.35, 17, 10.9, 2.2)
    audio = vh.hook_audio_key("base", plan)
    assert audio != "base"
    assert audio == vh.hook_audio_key("base", vh.HookPlan(20, 2.35, 17, 10.9, 2.2, ("note",)))
    assert audio != vh.hook_audio_key("base", vh.HookPlan(20, 2.35, 17, 10.9, 2.5))
    assert vh.hook_video_key(audio, "A") != vh.hook_video_key(audio, "B")
    assert StageCache(Path("."), "x").video is None


def _stages(tmp_path, options):
    cache = StageCache(tmp_path / "cache", "src")
    out = tmp_path / "output"
    out.mkdir(parents=True)
    config = SimpleNamespace(whisper_model=None, whisper_compute_type=None, hf_token=None)
    return SubtitleStages(cache, config, normalize_options(options), out, "video")


def test_translation_identity_unchanged_without_hook_and_split_with_hook(tmp_path):
    segs = [SubtitleSegment(3.0, 5.0, "hello"), SubtitleSegment(5.0, 7.0, "world")]
    stages = _stages(tmp_path, {})
    calls = []

    def run(identity):
        calls.append(identity)
        return [SubtitleSegment(s.start, s.end, "vi " + s.text) for s in segs]

    stages.translate(segs, "en", run)
    legacy = key(
        "translation-v1",
        stages.recognition,
        segs,
        "en",
        "vi",
        translation_inputs(stages.options),
        os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
    )
    assert calls == [legacy]  # khong bat hook: khoa dich giu y nguyen nhu truoc

    hooked = _stages(tmp_path / "h", {"hook": HOOK_ON})
    hook = vh.VerbalHook("custom", "Câu hook", 2.2, 10, log=lambda m: None)
    first = hooked.translate(segs, "en", run, hook=hook)
    assert calls[-1] == legacy  # cac dot dich Gemini dung chung khoa goc -> tai su dung
    assert first[0].text == "Câu hook" and first[0].start == 0.0 and first[0].end == 2.2
    assert len(calls) == 2
    hooked.translate(segs, "en", run, hook=hook)
    assert len(calls) == 2  # translated.json cached under hook identity


def test_failed_auto_hook_is_not_cached(tmp_path):
    segs = [SubtitleSegment(0.0, 2.0, "hello")]
    stages = _stages(tmp_path, {"hook": {"verbal_hook_mode": "auto_viral"}})
    calls = []

    def run(identity):
        calls.append(identity)
        return [SubtitleSegment(0.0, 2.0, "xin chào")]

    hook = vh.VerbalHook("auto_viral", None, 0.0, 14, writer=lambda **k: None, log=lambda m: None)
    assert stages.translate(segs, "en", run, hook=hook)[0].text == "xin chào"
    stages.translate(segs, "en", run, hook=hook)
    assert len(calls) == 2


# ---------------------------------------------------------------- cau hook


def test_insert_verbal_hook_over_teaser_is_idempotent():
    segs = [
        SubtitleSegment(0.5, 1.5, "doan teaser cu"),
        SubtitleSegment(2.35, 4.0, "câu 1", "SPEAKER_00"),
        SubtitleSegment(4.0, 6.0, "câu 2", "SPEAKER_00"),
    ]
    once = vh.insert_verbal_hook(segs, "Đừng làm kiểu này nữa...", 2.2)
    assert [s.text for s in once] == ["Đừng làm kiểu này nữa...", "câu 1", "câu 2"]
    assert (once[0].start, once[0].end, once[0].speaker) == (0.0, 2.2, "SPEAKER_00")
    assert once[1].start == 2.35  # cau 1 giu nguyen moc, khong bi de
    assert vh.insert_verbal_hook(once, "Đừng làm kiểu này nữa...", 2.2) == once


VAD_FIRST = SubtitleSegment(1.90, 4.54, "Sạc pin khi dùng điện thoại có hại không?", "SPEAKER_00")


def test_insert_verbal_hook_keeps_first_line_padded_early_by_vad():
    # Video that Lj4LMlGr4og: VAD cua Whisper dem som cau 1 thanh 1.90 -> 4.54 du doan
    # teaser [0, 2.202) da bi tat tieng; truoc day cau 1 bi xoa, de lai khoang lang 2.34s.
    segs = [VAD_FIRST, SubtitleSegment(4.54, 7.0, "câu 2", "SPEAKER_00")]
    out = vh.insert_verbal_hook(segs, "Đừng sạc kiểu này nữa...", 2.202)
    assert [(s.start, s.end, s.text) for s in out] == [
        (0.0, 2.202, "Đừng sạc kiểu này nữa..."),
        (2.202, 4.54, VAD_FIRST.text),
        (4.54, 7.0, "câu 2"),
    ]
    assert out[0].speaker == "SPEAKER_00"


def test_insert_verbal_hook_twice_keeps_first_line_and_one_hook():
    segs = [VAD_FIRST, SubtitleSegment(4.54, 7.0, "câu 2")]
    once = vh.insert_verbal_hook(segs, "Câu hook cũ", 2.202)
    twice = vh.insert_verbal_hook(once, "Câu hook mới", 2.202)
    assert [(s.start, s.end, s.text) for s in twice] == [
        (0.0, 2.202, "Câu hook mới"),
        (2.202, 4.54, VAD_FIRST.text),
        (4.54, 7.0, "câu 2"),
    ]
    assert vh.insert_verbal_hook(twice, "Câu hook mới", 2.202) == twice
    # Cau rat ngan lot giua mep teaser (<= 0.35s sau moc) van coi la phan cua khung teaser.
    edge = [SubtitleSegment(1.95, 2.40, "ừm"), SubtitleSegment(2.40, 4.0, "câu 1")]
    assert [s.text for s in vh.insert_verbal_hook(edge, "Hook", 2.202)] == ["Hook", "câu 1"]


def test_insert_verbal_hook_without_teaser_replaces_first_line():
    segs = [SubtitleSegment(0.2, 2.8, "Xin chào"), SubtitleSegment(2.8, 4.0, "câu 2")]
    out = vh.insert_verbal_hook(segs, "Tưởng dễ, ai ngờ...", 0.0)
    assert [(s.start, s.end, s.text) for s in out] == [
        (0.2, 2.8, "Tưởng dễ, ai ngờ..."),
        (2.8, 4.0, "câu 2"),
    ]
    assert vh.insert_verbal_hook([], "x", 0.0) == []


@pytest.mark.parametrize(
    "window,rate,expected", [(2.2, 8, 10), (3.0, 8, 14), (1.5, 8, 7), (0.5, 8, 6), (9, 8, 16)]
)
def test_hook_word_budget(window, rate, expected):
    assert vh.hook_word_budget(window, rate) == expected


def test_verbal_hook_auto_passes_context_to_writer():
    plan = vh.HookPlan(100, 2.0, 90, 60.0, 2.2)
    options = normalize_options({"hook": {"verbal_hook_mode": "auto_viral", "teaser_mode": "auto"}})
    seen = {}

    def writer(**kwargs):
        seen.update(kwargs)
        return "Vì quá lười sạc pin, anh ấy làm cái này..."

    hook = vh.build_verbal_hook(options, plan, writer=writer, log=lambda m: None)
    assert hook.max_words == 10 and hook.teaser_duration == 2.2
    lo, hi = hook.focus
    assert lo == pytest.approx(2.2 + 58 - 1.5) and hi == pytest.approx(2.2 + 58 + 2.2 + 1.5)
    segs = [SubtitleSegment(2.4, 5, "mở đầu"), SubtitleSegment(59, 61.5, "thành phẩm chạy")]
    out, ok = hook.apply(segs)
    assert ok and out[0].text.startswith("Vì quá lười") and out[0].end == 2.2
    assert seen["teaser_lines"] == ["thành phẩm chạy"] and seen["replace_line"] is None
    assert seen["max_words"] == 10 and seen["window_sec"] == 2.2


def test_verbal_hook_auto_without_teaser_and_failures():
    options = normalize_options({"hook": {"verbal_hook_mode": "auto_viral"}})
    seen = {}
    hook = vh.build_verbal_hook(
        options, None, writer=lambda **k: seen.update(k) or "Câu mới", log=lambda m: None
    )
    assert hook.max_words == 14
    segs = [SubtitleSegment(0.1, 2.5, "câu gốc")]
    out, ok = hook.apply(segs)
    assert ok and out[0].text == "Câu mới" and seen["replace_line"] == "câu gốc"

    def boom(**kwargs):
        raise RuntimeError("quota")

    failing = vh.build_verbal_hook(options, None, writer=boom, log=lambda m: None)
    assert failing.apply(segs) == (segs, False)
    assert vh.build_verbal_hook(normalize_options({}), None) is None


# ---------------------------------------------------------------- tom tat / lich su


def test_summary_and_changes_include_hook_and_trim_end():
    old = normalize_options({})
    new = normalize_options({"hook": HOOK_ON, "source": {"trim_end_seconds": 30}})
    summary = summarize_job_config(new)
    assert summary["hook_teaser_mode"] == "auto" and summary["trim_end_seconds"] == 30
    assert hook_summary_label(summarize_job_config(old)) == "Tắt"
    assert hook_summary_label(summary) == (
        "Cắt đầu tĩnh · Teaser tự động 2.2s · Chữ nổi “Kết quả sau 3 ngày...” · "
        "Câu hook “Đừng sạc iPhone kiểu này nữa...”"
    )
    manual = normalize_options(
        {
            "hook": {
                "teaser_mode": "manual",
                "teaser_start_sec": 95,
                "verbal_hook_mode": "auto_viral",
            }
        }
    )
    assert hook_summary_label(summarize_job_config(manual)) == (
        "Teaser từ 1:35 (2.2s) · Câu hook AI"
    )
    changes = compute_config_changes(old, new)
    assert "Bỏ đoạn cuối: Không → 30s" in changes
    assert any(c.startswith("Hook 3 giây: Tắt → Cắt đầu tĩnh") for c in changes)
    assert compute_config_changes(old, normalize_options({})) == []


# ---------------------------------------------------------------- lenh ffmpeg (ham thuan)


def test_parse_media_info_and_silence():
    info = mh.parse_media_info(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1080,
                    "height": 1920,
                    "r_frame_rate": "30000/1001",
                    "pix_fmt": "yuv420p",
                },
                {"codec_type": "audio", "sample_rate": "48000", "channels": 2},
            ],
            "format": {"duration": "61.5"},
        }
    )
    assert (info.duration, info.width, info.fps, info.sample_rate) == (
        61.5,
        1080,
        "30000/1001",
        48000,
    )
    assert info.fps_value == pytest.approx(29.97, rel=1e-3)
    assert mh.MediaInfo.from_dict(info.to_dict()) == info
    no_audio = mh.parse_media_info({"streams": [{"codec_type": "video"}], "format": {}})
    assert not no_audio.has_audio and no_audio.duration == 0

    log = "[silencedetect @ 0x1] silence_start: 0\n[silencedetect @ 0x1] silence_end: 2.5 | d: 2.5"
    assert mh.parse_leading_silence(log, 30) == 2.5
    assert mh.parse_leading_silence("silence_start: 3.2\nsilence_end: 4", 30) == 0
    assert mh.parse_leading_silence("silence_start: -0.01", 30) == 30
    assert mh.parse_leading_silence("", 30) == 0


def test_parse_scene_scores_and_rms():
    log = (
        "[Parsed_metadata_3 @ 0x] frame:0    pts:0       pts_time:0\n"
        "[Parsed_metadata_3 @ 0x] lavfi.scene_score=0.000000\n"
        "[Parsed_metadata_3 @ 0x] frame:1    pts:1       pts_time:0.25\n"
        "[Parsed_metadata_3 @ 0x] lavfi.scene_score=0.736292\n"
    )
    assert mh.parse_scene_scores(log, 10.0) == [(10.0, 0.0), (10.25, 0.736292)]
    windows = mh.rms_windows([0] * 2000 + [16384] * 2000, 8000, offset=5.0)
    assert [t for t, _ in windows] == [5.0, 5.25]
    assert windows[0][1] == 0 and windows[1][1] == pytest.approx(0.5)


def test_build_prepare_command_keeps_format_and_two_inputs():
    info = mh.MediaInfo(60, 1080, 1920, "30/1", "yuv420p", True, 44100, 2)
    cmd = mh.build_prepare_command(
        Path("in.mp4"),
        Path("out.mp4"),
        info,
        main_start=2.35,
        main_end=50,
        teaser_start=40.5,
        teaser_duration=2.2,
        badge_ass="badge.ass",
        fade_end=True,
    )
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert cmd.count("-i") == 2
    assert cmd[cmd.index("-ss") + 1] == "40.500000" and "47.650000" in cmd
    assert "concat=n=2:v=1:a=1" in graph and "ass=badge.ass" in graph
    assert "color=white" in graph and "afade=t=out" in graph
    assert cmd[cmd.index("-r") + 1] == "30/1"
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    assert cmd[cmd.index("-ar") + 1] == "44100" and cmd[cmd.index("-ac") + 1] == "2"
    assert "split" not in graph

    plain = mh.build_prepare_command(Path("in.mp4"), Path("o.mp4"), info, main_start=0, main_end=30)
    assert plain.count("-i") == 1 and "concat" not in " ".join(plain)
    silent = mh.MediaInfo(60, 640, 360, None, "yuvj420p", False)
    muted = mh.build_prepare_command(
        Path("in.mp4"),
        Path("o.mp4"),
        silent,
        main_start=0,
        main_end=30,
        teaser_start=10,
        teaser_duration=2,
    )
    joined = " ".join(muted)
    assert "a=0" in joined and "-c:a" not in muted and "-r" not in muted
    assert muted[muted.index("-pix_fmt") + 1] == "yuv420p"


def test_stt_command_and_badge_ass():
    cmd = mh.build_stt_audio_command(Path("p.mp4"), Path("p.wav"), 2.2)
    assert "volume=0:enable='lt(t,2.200000)'" in cmd and "16000" in cmd
    ass = mh.build_badge_ass("Kết quả {test} \\N", 1080, 1920, 2.2)
    assert "PlayResX: 1080" in ass and "Kết quả (test) /N" in ass
    assert "0:00:02.20" in ass and ",3," in ass


def _badge_margin_v(ass: str) -> int:
    style = next(line for line in ass.splitlines() if line.startswith("Style: Badge,"))
    return int(style.split(",")[-2])  # ..., Alignment, MarginL, MarginR, MarginV, Encoding


def test_badge_ass_keeps_vertical_text_inside_tiktok_safe_zone():
    assert _badge_margin_v(mh.build_badge_ass("A", 1080, 1920, 2.2)) == round(1920 * 0.14)
    assert _badge_margin_v(mh.build_badge_ass("A", 1920, 1080, 2.2)) == round(1080 * 0.075)


# ---------------------------------------------------------------- prepare_hook_source (fake media)


class _FakeMedia:
    MediaInfo = mh.MediaInfo

    def __init__(self):
        self.calls = []

    def probe_media_info(self, path):
        self.calls.append(("probe", Path(path).name))
        if Path(path).name.startswith("_trimmed"):
            return mh.MediaInfo(self.expected)
        return mh.MediaInfo(30.0, 640, 360, "30/1", "yuv420p", True, 44100, 2)

    def detect_leading_silence(self, path):
        self.calls.append(("silence",))
        return 1.65

    def scene_scores(self, path, lo, hi):
        self.calls.append(("scene", round(lo, 2), round(hi, 2)))
        return [(lo + 1.0, 0.9)]

    def audio_energy(self, path, lo, hi):
        return [(lo + 1.0, 0.5)]

    def scene_cut_near(self, path, lo, hi):
        self.calls.append(("cut", round(lo, 3), round(hi, 3)))
        return None

    def render_prepared_source(self, src, out, info, **kw):
        self.calls.append(("render", kw["badge_text"]))
        self.expected = kw["teaser_duration"] + kw["main_end"] - kw["main_start"]
        out.write_bytes(b"prepared")
        return out

    def build_stt_audio(self, video, out, mute):
        self.calls.append(("stt", mute))
        out.write_bytes(b"wav")
        return out


def test_prepare_hook_source_caches_plan_and_media(tmp_path):
    media = _FakeMedia()
    cache = StageCache(tmp_path / "stage_cache", "base")
    opts = normalize_options({"hook": HOOK_ON, "source": {"trim_end_seconds": 5}})
    prefix = tmp_path / "_trimmed_run_hook"
    prepared = vh.prepare_hook_source(
        Path("src.mp4"), opts, cache, prefix, media=media, log=lambda m: None
    )
    plan = prepared.plan
    assert (plan.main_start, plan.main_end) == (1.5, 25.0)
    assert plan.teaser_start is not None and plan.teaser_duration == pytest.approx(2.2)
    assert prepared.source_key == vh.hook_audio_key("base", plan)
    assert prepared.video.read_bytes() == b"prepared"
    assert prepared.video.parent.parent == tmp_path / "stage_cache"
    assert not prefix.with_name(prefix.name + ".mp4").exists()
    assert prepared.stt_audio().read_bytes() == b"wav"
    assert ("stt", plan.teaser_duration) in media.calls
    prepared.cleanup()
    assert not prepared.stt_path.exists()

    media2 = _FakeMedia()
    again = vh.prepare_hook_source(Path("src.mp4"), opts, cache, prefix, media=media2)
    assert again.video == prepared.video and media2.calls == []

    badge = normalize_options(
        {"hook": {**HOOK_ON, "teaser_badge_text": "Khác"}, "source": {"trim_end_seconds": 5}}
    )
    media3 = _FakeMedia()
    other = vh.prepare_hook_source(Path("src.mp4"), badge, cache, prefix, media=media3)
    assert other.source_key == prepared.source_key and other.video_key != prepared.video_key
    assert [c[0] for c in media3.calls] == ["render", "probe"]
    assert vh.prepare_hook_source(Path("src.mp4"), normalize_options({}), cache, prefix) is None


def test_hook_source_pointer_stays_inside_job_dir(tmp_path, monkeypatch):
    root = tmp_path / "job"
    opts = normalize_options({"hook": HOOK_ON, "source": {"trim_end_seconds": 5}})
    prefix = root / "_trimmed_run_hook"
    prepared = vh.prepare_hook_source(
        Path("src.mp4"),
        opts,
        StageCache(root / "stage_cache", "base"),
        prefix,
        media=_FakeMedia(),
        log=lambda m: None,
    )
    out = root / "output_run"
    assert vh.hook_source_path(out, root) is None  # phien ban khong dung hook: xem ban goc
    assert prepared.save_pointer(out, root)
    assert (out / vh.HOOK_SOURCE_POINTER).read_text(encoding="utf-8").startswith("stage_cache/")
    assert vh.hook_source_path(out, root) == prepared.video.resolve()

    (tmp_path / "outside.mp4").write_bytes(b"x")
    (out / vh.HOOK_SOURCE_POINTER).write_text("../outside.mp4", encoding="utf-8")
    assert vh.hook_source_path(out, root) is None  # khong cho tro ra ngoai thu muc job
    prepared.save_pointer(out, root)
    prepared.video.unlink()
    assert vh.hook_source_path(out, root) is None  # cache da bi don: quay ve ban goc

    monkeypatch.setenv("VIETDUB_STAGE_CACHE", "0")
    temp = vh.prepare_hook_source(
        Path("src.mp4"),
        opts,
        StageCache(root / "stage_cache", "base"),
        prefix,
        media=_FakeMedia(),
        log=lambda m: None,
    )
    other = root / "output_nocache"
    assert temp.video in temp.temp_files and not temp.save_pointer(other, root)
    assert not (other / vh.HOOK_SOURCE_POINTER).exists()  # tep tam se bi xoa sau run
    temp.cleanup()


# ---------------------------------------------------------------- ffmpeg that (bo qua neu thieu)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="no ffmpeg")
def test_real_ffmpeg_prepared_source_keeps_streams_and_timeline(tmp_path):
    src = tmp_path / "src.mp4"
    graph = (
        "color=c=black:s=320x240:r=25:d=2,format=yuv420p,setsar=1[v0];"
        "anullsrc=r=48000:cl=stereo,atrim=duration=2[a0];"
        "testsrc2=s=320x240:r=25:d=8,format=yuv420p,setsar=1[v1];"
        "sine=f=440:r=48000:d=8,aformat=channel_layouts=stereo[a1];"
        "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
    )
    opts = normalize_options(
        {
            "hook": {
                "trim_leading_silence": True,
                "teaser_mode": "auto",
                "teaser_badge_text": "Kết quả sau 3 ngày...",
                "verbal_hook_mode": "custom",
                "verbal_hook_text": "Đừng làm kiểu này nữa...",
            },
            "source": {"trim_end_seconds": 1},
        }
    )
    cache = StageCache(tmp_path / "stage_cache", "base")
    logs: list[str] = []
    prepared = vh.prepare_hook_source(
        src, opts, cache, tmp_path / "_trimmed_x_hook", log=logs.append
    )
    plan = prepared.plan
    assert plan.main_start == pytest.approx(1.85, abs=0.06)
    info = mh.probe_media_info(prepared.video)
    assert (info.width, info.height, info.fps, info.pix_fmt) == (320, 240, "25/1", "yuv420p")
    assert (info.sample_rate, info.channels) == (48000, 2)
    assert info.duration == pytest.approx(plan.prepared_duration, abs=0.1)
    # Noi dung chinh bat dau dung moc teaser_duration: con dung 0.15s im lang dem truoc tieng.
    stt = prepared.stt_audio()
    gap = mh.detect_leading_silence(stt)
    assert gap == pytest.approx(plan.teaser_duration + vh.HOOK_LEAD_BUFFER_SEC, abs=0.08)
    prepared.cleanup()


def test_dataclass_plan_is_json_serializable():
    plan = vh.HookPlan(10, 0, 10)
    assert json.dumps(asdict(plan))


def test_api_rejects_invalid_hook_with_vietnamese_message():
    from fastapi import HTTPException

    from api.routers.job_routes import _safe_options

    with pytest.raises(HTTPException) as err:
        _safe_options({"hook": {"verbal_hook_mode": "custom"}})
    assert err.value.status_code == 422
    assert err.value.detail == "Nhập câu hook mở đầu khi chọn chế độ tự nhập."
    with pytest.raises(HTTPException) as err:
        _safe_options({"output": {"format": "x"}})
    assert err.value.detail == "Cấu hình không hợp lệ. Sandbox chỉ hỗ trợ hộp thư."
    assert _safe_options({"source": {"trim_seconds": 60}})["hook"]["teaser_mode"] == "off"


# ---------------------------------------------------------------- prompt Gemini cho cau hook


def test_hook_prompt_is_truthful_short_and_male_voice():
    from pipeline.infrastructure.gemini_translator import HOOK_PATTERNS_VI, _build_hook_prompt

    prompt = _build_hook_prompt(
        ["Hôm nay tôi thử sạc nhanh 20W", "", "Kết quả pin lên 50% sau 30 phút"],
        "vi",
        10,
        window_sec=2.2,
        teaser_lines=["Kết quả pin lên 50% sau 30 phút"],
    )
    assert "At most 10 words" in prompt and "male voice" in prompt
    assert "100% truthful" in prompt and "Never invent numbers" in prompt
    assert "NEVER copy them literally" in prompt and "No emojis" in prompt
    assert all(pattern in prompt for pattern in HOOK_PATTERNS_VI)
    assert "teaser clip" in prompt and "REPLACES" not in prompt
    assert "  - Hôm nay tôi thử sạc nhanh 20W" in prompt
    replace = _build_hook_prompt(["a"], "vi", 14, window_sec=3.0, replace_line="Xin  chào")
    assert "REPLACES the current first line" in replace and "Xin chào" in replace
    assert "teaser clip" not in replace and "0:00-0:03" in replace


def test_parse_hook_response_cleans_and_limits_words():
    from pipeline.infrastructure.gemini_translator import _parse_hook_response

    assert _parse_hook_response('"Đừng sạc  kiểu này nữa..."', 10) == "Đừng sạc kiểu này nữa..."
    assert _parse_hook_response('```json\n["Tưởng dễ, ai ngờ..."]\n```', 10) == (
        "Tưởng dễ, ai ngờ..."
    )
    assert _parse_hook_response("“Vì quá lười...”", 10) == "Vì quá lười..."
    with pytest.raises(ValueError):
        _parse_hook_response('""', 10)
    with pytest.raises(ValueError):
        _parse_hook_response(json.dumps(" ".join(["từ"] * 13)), 10)
    assert _parse_hook_response(json.dumps(" ".join(["từ"] * 12)), 10)


def test_write_hook_uses_string_schema_and_creative_temperature(monkeypatch):
    from pipeline.infrastructure import gemini_translator as gt

    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    translator = gt.GeminiTranslator("auto", "vi")
    seen = {}

    def fake_call(prompt, response_schema=None, temperature=0.2):
        seen.update(prompt=prompt, schema=response_schema, temperature=temperature)
        return json.dumps("Đừng sạc iPhone kiểu này nữa...")

    monkeypatch.setattr(translator, "_call_api", fake_call)
    text = translator.write_hook(["câu 1"], 10, window_sec=2.2, teaser_lines=["kết quả"])
    assert text == "Đừng sạc iPhone kiểu này nữa..."
    assert seen["schema"] == {"type": "STRING"} and seen["temperature"] == gt.HOOK_TEMPERATURE

    for name in ("GEMINI_API_KEY", "GEMINI_BACKUP_API_KEY", "GEMINI_API_KEYS"):
        monkeypatch.delenv(name, raising=False)
    assert gt.generate_verbal_hook(["câu 1"], "vi", 10, window_sec=2.2) is None


def test_plan_cuts_land_on_frame_grid():
    prep = _prep(trim_leading_silence=True, trim_end_seconds=3, teaser_mode="auto")
    plan = vh.plan_hook(
        prep, duration=20.0, leading_silence_end=2.5, fps=30, pick_auto=lambda *a: 10.9
    )
    for value in (plan.main_start, plan.main_end, plan.teaser_start, plan.teaser_duration):
        assert abs(value * 30 - round(value * 30)) < 1e-4
    assert plan.main_start == pytest.approx(2.333333) and plan.main_end == pytest.approx(17.0)
    assert plan.teaser_start == pytest.approx(10.9)
    frames = plan.prepared_duration * 30
    assert abs(frames - round(frames)) < 1e-4  # video va audio dai bang nhau


def test_scene_cut_helpers_and_floor_timestamps():
    cmd = mh.build_scene_command(Path("a.mp4"), 10, 0.5, fps=None)
    assert "fps=" not in cmd[cmd.index("-vf") + 1]
    assert "fps=4," in mh.build_scene_command(Path("a.mp4"), 10, 0.5)[11]
    samples = [(10.0, 0.9), (10.033, 0.01), (10.067, 0.62), (10.1, 0.7)]
    assert mh.first_scene_cut(samples) == 10.067
    assert mh.first_scene_cut([(10.0, 0.9), (10.033, 0.1)]) is None
    assert mh._num(71 / 30) == "2.366666"  # khong lam tron len qua moc khung hinh
    assert mh._num(2.35) == "2.350000"
