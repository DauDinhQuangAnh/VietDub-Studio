"""Test merge_into_sentences - logic thuan, khong can AI deps."""

from pipeline.application.sentence_merging import merge_into_sentences
from pipeline.domain.subtitle_types import SubtitleSegment


def test_merges_fragments_until_terminal_punctuation():
    segments = [
        SubtitleSegment(start=0.0, end=1.0, text="This is a"),
        SubtitleSegment(start=1.0, end=2.0, text="complete sentence."),
        SubtitleSegment(start=2.0, end=3.0, text="Second one."),
    ]

    result = merge_into_sentences(segments)

    assert [seg.text for seg in result] == ["This is a complete sentence.", "Second one."]
    assert result[0].start == 0.0
    assert result[0].end == 2.0
    assert result[1].start == 2.0
    assert result[1].end == 3.0


def test_keeps_already_complete_sentence_standalone():
    segments = [SubtitleSegment(start=0.0, end=1.0, text="Xin chao.")]

    result = merge_into_sentences(segments)

    assert len(result) == 1
    assert result[0].text == "Xin chao."


def test_flushes_trailing_fragment_without_terminator():
    segments = [
        SubtitleSegment(start=0.0, end=1.0, text="Complete sentence."),
        SubtitleSegment(start=1.0, end=2.0, text="dangling fragment"),
    ]

    result = merge_into_sentences(segments)

    assert [seg.text for seg in result] == ["Complete sentence.", "dangling fragment"]


def test_preserves_speaker_of_first_segment_in_group():
    segments = [
        SubtitleSegment(start=0.0, end=1.0, text="Hello", speaker="SPEAKER_00"),
        SubtitleSegment(start=1.0, end=2.0, text="world.", speaker="SPEAKER_01"),
    ]

    result = merge_into_sentences(segments)

    assert result[0].speaker == "SPEAKER_00"


def test_empty_segments_returns_empty_list():
    assert merge_into_sentences([]) == []


def test_merges_chinese_sentences_with_fullwidth_punctuation():
    segments = [
        SubtitleSegment(start=0.0, end=1.2, text="欢迎来到"),
        SubtitleSegment(start=1.2, end=2.5, text="科技频道。"),
        SubtitleSegment(start=2.6, end=4.0, text="今天介绍大模型！"),
    ]

    result = merge_into_sentences(segments)

    assert [seg.text for seg in result] == ["欢迎来到科技频道。", "今天介绍大模型！"]
    assert result[0].start == 0.0
    assert result[0].end == 2.5


def test_flushes_on_long_pause_or_max_duration_without_punctuation():
    segments = [
        SubtitleSegment(start=0.0, end=2.0, text="第一段没有标点"),
        SubtitleSegment(start=4.5, end=6.0, text="第二段隔了很久"),
    ]

    result = merge_into_sentences(segments, max_pause_seconds=1.2)

    assert [seg.text for seg in result] == ["第一段没有标点", "第二段隔了很久"]


def test_rejoin_broken_clauses_moves_dangling_subject_to_next_segment():
    from pipeline.application.sentence_merging import rejoin_broken_clauses

    segs = [
        SubtitleSegment(
            start=0.0,
            end=10.0,
            text="Hai hãng chiếm hơn 60% thị phần, quá khủng khiếp phải không? Nhất là Broadcom",
        ),
        SubtitleSegment(
            start=10.0,
            end=20.0,
            text="không chỉ ôm trọn đơn hàng TPU mà còn tăng trưởng mạnh.",
        ),
    ]
    fixed = rejoin_broken_clauses(segs)
    assert len(fixed) == 2
    assert fixed[0].text.endswith("phải không?")
    assert fixed[1].text.startswith("Nhất là Broadcom, không chỉ ôm trọn")
    assert fixed[0].start < fixed[0].end == fixed[1].start < fixed[1].end


def test_rejoin_broken_clauses_preserves_decimal_numbers():
    from pipeline.application.sentence_merging import rejoin_broken_clauses

    segs = [
        SubtitleSegment(start=0.0, end=5.0, text="Hiệu năng đạt 0.31 và lên tới 13.8 PFLOPS"),
        SubtitleSegment(start=5.0, end=10.0, text="cao gấp đôi thế hệ trước."),
    ]
    fixed = rejoin_broken_clauses(segs)
    assert any("0.31" in s.text and "13.8" in s.text for s in fixed)


def test_unpunctuated_segments_stay_compact_without_mega_blocks():
    segs = [
        SubtitleSegment(start=i * 2.0, end=(i + 1) * 2.0, text=f"第{i}段沒有標點的語音內容")
        for i in range(15)
    ]
    merged = merge_into_sentences(segs)
    durs = [s.end - s.start for s in merged]
    assert max(durs) <= 6.0
    assert (sum(durs) / len(durs)) <= 5.5


def test_rejoin_broken_clauses_bounds_backward_shift():
    from pipeline.application.sentence_merging import rejoin_broken_clauses

    segs = [
        SubtitleSegment(
            start=0.0,
            end=5.0,
            text="Công nghệ ASIC đang phát triển cực nhanh. Nhất là Broadcom",
        ),
        SubtitleSegment(
            start=5.0,
            end=9.5,
            text="đang chiếm lĩnh toàn bộ chuỗi cung ứng TPU.",
        ),
    ]
    fixed = rejoin_broken_clauses(segs)
    assert len(fixed) == 2
    assert fixed[0].text.endswith("cực nhanh.")
    assert fixed[1].text.startswith("Nhất là Broadcom, đang chiếm lĩnh")
    # Khong keo moc bat dau doan sau som hon 1.0s / 30% do dai doan truoc
    assert 5.0 - fixed[1].start <= 1.0
    assert fixed[1].start >= 3.5


def test_rejoin_broken_clauses_merges_broken_clause_pair_up_to_11s():
    from pipeline.application.sentence_merging import rejoin_broken_clauses

    segs = [
        SubtitleSegment(start=11.1, end=16.26, text="Sức mạnh của chip ASIC lớn đến mức"),
        SubtitleSegment(
            start=16.26,
            end=20.5,
            text="được các ông lớn công nghệ dùng làm vũ khí bí mật.",
        ),
    ]
    fixed = rejoin_broken_clauses(segs)
    assert len(fixed) == 1
    assert fixed[0].start == 11.1
    assert fixed[0].end == 20.5
    assert fixed[0].text.endswith("vũ khí bí mật.")
