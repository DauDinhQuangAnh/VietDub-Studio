"""Test cac ham export va Viral Animated ASS Engine - thuan, khong AI deps."""

import json
import re

import pytest

from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.export.subtitle_export import (
    ANIMATION_PRESETS,
    SUBTITLE_ANIMATION_PRESETS,
    SubtitleStyle,
    _split_words_with_timing,
    to_ass,
    to_json,
    to_srt,
    to_txt,
    to_vtt,
)

SEGMENTS = [
    SubtitleSegment(start=0.0, end=1.5, text="Xin chao", speaker="SPEAKER_00"),
    SubtitleSegment(start=1.5, end=3.25, text="The gioi", speaker=None),
]

LONG_TECH_SEGMENTS = [
    SubtitleSegment(
        start=0.0,
        end=4.0,
        text="Chip ASIC mới nhất giúp tăng tốc độ xử lý AI lên 100% cực mạnh",
        speaker=None,
    ),
]


def test_to_srt_format():
    output = to_srt(SEGMENTS)
    assert "00:00:00,000 --> 00:00:01,500" in output
    assert "[SPEAKER_00] Xin chao" in output
    assert "The gioi" in output


def test_to_vtt_format():
    output = to_vtt(SEGMENTS)
    assert output.startswith("WEBVTT")
    assert "00:00:00.000 --> 00:00:01.500" in output


def test_to_json_roundtrip():
    data = json.loads(to_json(SEGMENTS))
    assert data[0]["speaker"] == "SPEAKER_00"
    assert data[1]["speaker"] is None


def test_to_json_removes_line_wrapping_newlines():
    segments = [
        SubtitleSegment(
            start=0.0,
            end=1.0,
            text="SQL for\nshort,\n\n  keeps going",
            speaker=None,
        )
    ]

    data = json.loads(to_json(segments))

    assert data[0]["text"] == "SQL for short, keeps going"


def test_to_txt_contains_all_lines():
    output = to_txt(SEGMENTS)
    assert "Xin chao" in output
    assert "The gioi" in output


def test_to_ass_contains_dialogue_lines():
    output = to_ass(SEGMENTS)
    assert "Dialogue: 0,0:00:00.00,0:00:01.50,Default" in output


def test_to_ass_default_style_matches_legacy_header():
    output = to_ass(SEGMENTS)

    assert (
        "Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2,0,2,10,10,20,1"
    ) in output


def test_to_ass_custom_style_changes_box_and_colors():
    style = SubtitleStyle(
        font="Tahoma",
        font_size=60,
        text_color="#FFFF00",
        background_color="#00FF00",
        opaque_box=True,
        outline_width=3.0,
    )

    output = to_ass(SEGMENTS, style)

    style_line = next(line for line in output.splitlines() if line.startswith("Style:"))
    fields = style_line.removeprefix("Style: ").split(",")
    assert fields[1] == "Tahoma"
    assert fields[2] == "60"
    assert fields[3] == "&H0000FFFF"  # vang: ASS dao BGR nen FFFF00 -> 00FFFF
    assert fields[6] == "&H8000FF00"  # nen xanh la, alpha mac dinh 0.5
    assert fields[15] == "3"  # BorderStyle 3 = hop nen dac
    assert fields[16] == "3"  # do day vien


def test_to_ass_custom_position_emits_pos_override_tag():
    style = SubtitleStyle(position_x=25.0, position_y=10.0)

    output = to_ass(SEGMENTS, style)

    # 25% cua 1920 = 480, 10% cua 1080 = 108
    assert r"{\an5\pos(480,108)}" in output


def test_subtitle_animation_presets_match_v3_contract():
    assert ANIMATION_PRESETS is SUBTITLE_ANIMATION_PRESETS
    expected_ids = [
        "classic",
        "karaoke_pop",
        "hormozi_bold",
        "typewriter_tech",
        "cinema_fade",
        "neon_glow",
    ]
    assert [p["id"] for p in SUBTITLE_ANIMATION_PRESETS] == expected_ids

    required_keys = {
        "id",
        "name",
        "badge",
        "description",
        "recommended_for",
        "default_highlight",
        "preview_class",
    }
    for preset in SUBTITLE_ANIMATION_PRESETS:
        assert set(preset.keys()) == required_keys
        assert all(isinstance(v, str) and v.strip() for v in preset.values())
        assert preset["default_highlight"].startswith("#")
        assert preset["preview_class"].startswith("anim-")


def test_split_words_with_timing_exact_sum_and_proportional():
    timed = _split_words_with_timing("AI siêu tốc độ tuyệt vời.", 240)
    assert [w for w, _ in timed] == ["AI", "siêu", "tốc", "độ", "tuyệt", "vời."]
    assert sum(cs for _, cs in timed) == 240
    assert all(cs >= 1 for _, cs in timed)
    # Tu dai/co dau cham cau phai nhan nhieu thoi gian hon tu ngan "AI"
    cs_by_word = dict(timed)
    assert cs_by_word["tuyệt"] > cs_by_word["AI"]
    assert cs_by_word["vời."] > cs_by_word["độ"]


def test_split_words_with_timing_edge_cases():
    assert _split_words_with_timing("   ", 100) == []
    tiny = _split_words_with_timing("mot hai ba", 1)
    assert len(tiny) == 3
    assert all(cs >= 1 for _, cs in tiny)


def test_to_ass_custom_play_res_vertical_9_16():
    style = SubtitleStyle(
        position_x=50.0,
        position_y=80.0,
        play_res_x=1080,
        play_res_y=1920,
    )
    output = to_ass(SEGMENTS, style)
    assert "PlayResX: 1080" in output
    assert "PlayResY: 1920" in output
    assert r"{\an5\pos(540,1536)}" in output


def test_to_ass_karaoke_pop_emits_kf_timing_and_pop_scale():
    style = SubtitleStyle(animation="karaoke_pop", highlight_color="#FACC15")
    output = to_ass(LONG_TECH_SEGMENTS, style)

    style_line = next(line for line in output.splitlines() if line.startswith("Style:"))
    fields = style_line.removeprefix("Style: ").split(",")
    # PrimaryColour = highlight #FACC15 -> &H0015CCFA; SecondaryColour = white #FFFFFF
    assert fields[3] == "&H0015CCFA"
    assert fields[4] == "&H00FFFFFF"
    assert fields[7] == "-1"  # Bold

    dialogues = [line for line in output.splitlines() if line.startswith("Dialogue:")]
    assert len(dialogues) == 1
    line = dialogues[0]
    assert r"\t(0,80,\fscx108\fscy108)\t(80,160,\fscx100\fscy100)" in line

    kf_values = [int(m) for m in re.findall(r"\{\\kf(\d+)\}", line)]
    assert len(kf_values) == len(LONG_TECH_SEGMENTS[0].text.split())
    assert sum(kf_values) == 400  # 4.0s = 400cs
    assert r"\N" in line  # dong dai duoc ngat 2 dong can bang


def test_to_ass_hormozi_bold_chunks_uppercase_and_highlights_keywords():
    style = SubtitleStyle(animation="hormozi_bold", highlight_color="#FACC15")
    output = to_ass(LONG_TECH_SEGMENTS, style)

    dialogues = [line for line in output.splitlines() if line.startswith("Dialogue:")]
    # 14 tu -> chia thanh 3 cum 4-6 tu can bang (5 + 5 + 4)
    assert len(dialogues) == 3

    # Cum dau bat dau o 0:00:00.00 va cum cuoi ket thuc o 0:00:04.00
    assert dialogues[0].startswith("Dialogue: 0,0:00:00.00,")
    assert ",0:00:04.00,Default," in dialogues[-1]

    for dlg in dialogues:
        assert r"\bord4\shad3" in dlg
        assert r"\fscx85\fscy85\t(0,90,\fscx105\fscy105)\t(90,150,\fscx100\fscy100)" in dlg
        # Phai co tag highlight mau vang #FACC15 -> &H15CCFA&
        assert r"{\1c&H15CCFA&}" in dlg
        # Noi dung sau override tag phai duoc in hoa
        text_only = re.sub(r"\{[^}]*\}", "", dlg.split(",,", 2)[-1])
        assert text_only == text_only.upper()
        word_count = len(text_only.split())
        assert 4 <= word_count <= 6


def test_to_ass_typewriter_tech_emits_slide_up_and_fade():
    style = SubtitleStyle(
        animation="typewriter_tech",
        highlight_color="#22D3EE",
        position_x=50.0,
        position_y=85.0,
    )
    output = to_ass(LONG_TECH_SEGMENTS, style)

    # 50% of 1920 = 960; 85% of 1080 = 918; slide tu 918+24=942 len 918
    assert r"\move(960,942,960,918,0,180)\fad(120,80)" in output
    # Tu khoa cong nghe ASIC / AI / 100% duoc nhan mau cyan #22D3EE -> &HEED322&
    assert r"{\1c&HEED322&}ASIC{\1c&HFFFFFF&}" in output


def test_to_ass_cinema_fade_uses_translucent_box_and_soft_fade():
    style = SubtitleStyle(animation="cinema_fade")
    output = to_ass(SEGMENTS, style)

    style_line = next(line for line in output.splitlines() if line.startswith("Style:"))
    fields = style_line.removeprefix("Style: ").split(",")
    assert fields[15] == "3"  # BorderStyle=3 hop nen mo
    assert fields[5].startswith("&H59")  # alpha ~0.35 (89 = 0x59) nen mo thanh lich
    assert r"\fad(200,160)" in output


def test_to_ass_neon_glow_emits_glow_border_and_blur():
    style = SubtitleStyle(animation="neon_glow", highlight_color="#22D3EE")
    output = to_ass(SEGMENTS, style)

    assert r"\3c&HEED322&\bord3\blur4\fad(100,80)" in output


@pytest.mark.parametrize("bad_anim", ["unknown_fx", "", "CLASSIC"])
def test_to_ass_unknown_animation_falls_back_to_classic(bad_anim):
    classic_output = to_ass(SEGMENTS, SubtitleStyle(animation="classic"))
    fallback_output = to_ass(SEGMENTS, SubtitleStyle(animation=bad_anim))
    assert fallback_output == classic_output


def test_to_ass_sanitizes_curly_braces_in_animated_presets():
    segs = [SubtitleSegment(start=0.0, end=2.0, text="Ham {demo} chay nhanh", speaker=None)]
    output = to_ass(segs, SubtitleStyle(animation="karaoke_pop"))
    assert "(demo)" in output
    assert "{demo}" not in output


@pytest.mark.parametrize("preset_id", [p["id"] for p in SUBTITLE_ANIMATION_PRESETS])
def test_to_ass_events_format_matches_dialogue_field_count_no_leading_comma(preset_id):
    output = to_ass(LONG_TECH_SEGMENTS, SubtitleStyle(animation=preset_id))
    lines = output.splitlines()
    events_idx = lines.index("[Events]")
    format_line = lines[events_idx + 1]
    assert (
        format_line
        == "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    )
    num_fields = len(format_line.removeprefix("Format: ").split(","))
    assert num_fields == 10

    dialogues = [line for line in lines[events_idx + 2 :] if line.startswith("Dialogue:")]
    assert dialogues
    for dlg in dialogues:
        fields = dlg.removeprefix("Dialogue: ").split(",", maxsplit=num_fields - 1)
        assert len(fields) == num_fields
        text_field = fields[-1]
        assert not text_field.startswith(","), f"Stray leading comma in {preset_id}: {text_field!r}"


def test_to_ass_classic_never_emits_raw_newlines_and_wraps_portrait_cleanly():
    seg = SubtitleSegment(
        start=6.12,
        end=10.92,
        text=(
            "Nhìn điện thoại quá lâu khiến\nlưng tôi bị gù, vai đổ về phía trước và cổ bị rướn ra."
        ),
        speaker=None,
    )
    style = SubtitleStyle(
        font="Be Vietnam Pro",
        font_size=48,
        opaque_box=True,
        outline_width=12,
        position_x=50,
        position_y=74,
        box_width_pct=88,
        play_res_x=1080,
        play_res_y=1920,
    )
    output = to_ass([seg], style)
    dialogue_lines = [line for line in output.splitlines() if line.startswith("Dialogue:")]
    # Phai dung 1 dong Dialogue duy nhat, khong bao gio rot dong 2 ra ngoai
    assert len(dialogue_lines) == 1
    assert "PlayResX: 1080" in output
    assert "PlayResY: 1920" in output
    assert "cổ bị rướn ra." in dialogue_lines[0]
    assert "\\N" in dialogue_lines[0]
    # Khong co dong rac nao sau Dialogue:
    events_section = output.split("[Events]\n", 1)[1].strip().splitlines()
    assert len(events_section) == 2  # Format + 1 Dialogue


def test_to_ass_portrait_9_16_scales_font_size_and_keeps_wide_two_line_wrap():
    seg = SubtitleSegment(
        start=6.12,
        end=10.92,
        text="Nhìn điện thoại quá lâu khiến lưng tôi bị gù, vai đổ về phía trước và cổ rướn ra.",
        speaker=None,
    )
    style = SubtitleStyle(
        font="Be Vietnam Pro",
        font_size=46,
        font_weight="bold",
        opaque_box=True,
        outline_width=12,
        position_x=50,
        position_y=74,
        box_width_pct=92,
        play_res_x=1080,
        play_res_y=1920,
    )
    output = to_ass([seg], style)
    style_line = next(line for line in output.splitlines() if line.startswith("Style:"))
    fields = style_line.removeprefix("Style: ").split(",")
    # 46px tren PlayResY=1920 phai duoc quy doi len ~69px de khong bi nho tren Shorts
    assert int(fields[2]) >= 66
    assert float(fields[16]) >= 14.0

    dialogue_line = next(line for line in output.splitlines() if line.startswith("Dialogue:"))
    # Cau 81 ky tu voi hop rong 92% phai ngat gon dung 2 dong thoai dai (1 dau \N)
    assert dialogue_line.count(r"\N") == 1


def test_tiktok_vertical_subtitle_style_places_classic_snug_below_16_9_video():
    from pipeline.export.subtitle_export import tiktok_vertical_subtitle_style

    raw = SubtitleStyle(font="Be Vietnam Pro", font_size=48, animation="karaoke_pop")
    resolved, needs_convert = tiktok_vertical_subtitle_style(raw, (1920, 1080))
    assert needs_convert is True
    assert resolved.animation == "classic"
    assert resolved.play_res_x == 1080 and resolved.play_res_y == 1920
    assert resolved.box_width_pct == 94.0
    assert resolved.vertical_anchor == "top"
    assert resolved.opaque_box is False

    # 16:9 tren 1080x1920: video cao 608px (y=656..1264) -> neo \an8 tai y=1288 (cach 24px)
    ass = to_ass(LONG_TECH_SEGMENTS, resolved)
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    assert r"{\an8\pos(540,1288)}" in ass
    assert r"{\kf" not in ass  # luon la Co dien, khong hieu ung karaoke

    # Video da la doc 9:16: khong can convert lai, phu de Co dien rong 94% o vung an toan
    native, needs_convert_native = tiktok_vertical_subtitle_style(raw, (1080, 1920))
    assert needs_convert_native is False
    assert native.animation == "classic"
    assert native.box_width_pct == 94.0
    assert native.vertical_anchor == "middle"
    assert native.position_y == 78.0
