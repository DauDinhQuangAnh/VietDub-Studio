"""Unit tests cho video_splitter (chia video theo ranh gioi cau) va schedule_manager."""

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from pipeline.application.schedule_manager import (
    create_schedule,
    delete_schedule,
    list_schedules,
    run_due_schedules,
)
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.video_splitter import (
    compute_sentence_aligned_splits,
    slice_segments_for_window,
)


def test_compute_sentence_aligned_splits_snaps_10m_video_to_sentence_boundary():
    # Video 10p (600s) co ranh gioi cau o 294s & 312s -> chon 294s (gan 300s nhat)
    segs = [
        SubtitleSegment(start=0.0, end=150.0, text="Phần mở đầu."),
        SubtitleSegment(start=150.0, end=294.0, text="Kết thúc ý phần một."),
        SubtitleSegment(start=294.0, end=312.0, text="Bắt đầu phần hai."),
        SubtitleSegment(start=312.0, end=600.0, text="Kết thúc video."),
    ]
    windows = compute_sentence_aligned_splits(600.0, segs, num_parts=2)
    assert len(windows) == 2
    assert windows[0] == (0.0, 294.0)
    assert windows[1] == (294.0, 600.0)


def test_compute_sentence_aligned_splits_by_max_part_seconds():
    segs = [
        SubtitleSegment(start=i * 30.0, end=(i + 1) * 30.0, text=f"Câu {i}.") for i in range(20)
    ]
    windows = compute_sentence_aligned_splits(600.0, segs, max_part_seconds=300.0)
    assert len(windows) == 2
    assert windows[0][1] == 300.0
    assert windows[1] == (300.0, 600.0)


def test_slice_segments_for_window_rezeros_timestamps():
    segs = [
        SubtitleSegment(start=0.0, end=10.0, text="Câu 1."),
        SubtitleSegment(start=294.0, end=305.0, text="Câu mở phần 2."),
        SubtitleSegment(start=305.0, end=320.0, text="Câu tiếp theo."),
    ]
    part2 = slice_segments_for_window(segs, 294.0, 600.0)
    assert len(part2) == 2
    assert part2[0].start == 0.0
    assert part2[0].end == 11.0
    assert part2[1].start == 11.0
    assert part2[1].end == 26.0


def test_schedule_manager_only_runs_due_items_and_records_lag(tmp_path: Path):
    qf = tmp_path / "schedule_queue.json"
    vid1 = tmp_path / "part1.mp4"
    vid2 = tmp_path / "part2.mp4"
    vid1.write_bytes(b"fake-mp4-1")
    vid2.write_bytes(b"fake-mp4-2")

    tz = timezone(timedelta(hours=7))
    t0 = datetime(2026, 12, 12, 23, 0, 0, tzinfo=tz)
    item1 = create_schedule(
        video_path=vid1,
        scheduled_at=t0,
        caption="[Phần 1/2] Mẹo đời sống",
        part_label="Phần 1/2",
        content_style="lifestyle",
        queue_file=qf,
    )
    item2 = create_schedule(
        video_path=vid2,
        scheduled_at=t0 + timedelta(minutes=5),
        caption="[Phần 2/2] Mẹo đời sống",
        part_label="Phần 2/2",
        content_style="lifestyle",
        queue_file=qf,
    )

    # Truoc gio: khong chay cai nao
    assert run_due_schedules(now=t0 - timedelta(seconds=10), dry_run=True, queue_file=qf) == []

    # Dung gio + 2 giay: chi chay Phan 1/2, Phan 2/2 van pending
    ran1 = run_due_schedules(now=t0 + timedelta(seconds=2), dry_run=True, queue_file=qf)
    assert len(ran1) == 1
    assert ran1[0]["id"] == item1["id"]
    assert ran1[0]["status"] == "done"
    assert ran1[0]["lag_seconds"] == 2.0

    # Den gio Phan 2/2: chay not Phan 2/2
    ran2 = run_due_schedules(now=t0 + timedelta(minutes=5, seconds=1), dry_run=True, queue_file=qf)
    assert len(ran2) == 1
    assert ran2[0]["id"] == item2["id"]
    assert ran2[0]["status"] == "done"

    all_items = list_schedules(queue_file=qf)
    assert all(it["status"] == "done" for it in all_items)
    assert delete_schedule(item1["id"], queue_file=qf) is True
    assert len(list_schedules(queue_file=qf)) == 1


def test_11_remote_states():
    from pipeline.application.schedule_manager import publish_state

    assert publish_state("inbox", "SEND_TO_USER_INBOX") == "done"
    assert publish_state("direct", "PUBLISH_COMPLETE") == "done"
    assert publish_state("inbox", "PUBLISH_COMPLETE") == "unknown"
    for code in ("PROCESSING_UPLOAD", "PROCESSING_DOWNLOAD"):
        assert publish_state("inbox", code) == "processing"
    assert publish_state("inbox", "FAILED") == "failed"
    assert publish_state("inbox", "") == "unknown"


def test_11_failed_is_not_published(tmp_path, monkeypatch):
    from pipeline.application import schedule_manager as sm

    path = tmp_path / "v.mp4"
    path.write_bytes(b"mp4")
    q = tmp_path / "q.json"
    sm.create_schedule(path, datetime.now(UTC) - timedelta(minutes=1), queue_file=q)
    monkeypatch.setattr(sm, "publish_video_to_tiktok", lambda **kw: {"publish_id": "fake"})
    monkeypatch.setattr(sm, "fetch_publish_status", lambda pid: {"status": "FAILED"})
    assert sm.run_due_schedules(queue_file=q)[0]["status"] == "failed"


def test_07_portrait_keeps_original_bytes(tmp_path, monkeypatch):
    from pipeline.infrastructure import audio_timing
    from pipeline.infrastructure import tiktok_publisher as publisher
    from pipeline.infrastructure.edge_tts import resolve_voice_profile

    assert resolve_voice_profile("vi-preset:tiktok_review", 8, 10)[:3] == (
        "vi-VN-NamMinhNeural",
        8,
        10,
    )
    path = tmp_path / "short.mp4"
    path.write_bytes(b"short")
    monkeypatch.setattr(audio_timing, "probe_video_dimensions", lambda p: (1080, 1920))
    monkeypatch.setattr(publisher, "get_valid_access_token", lambda cfg: "fake")
    monkeypatch.setattr(
        publisher, "_post_json", lambda *a: {"data": {"publish_id": "test", "upload_url": "mock"}}
    )
    uploads = []
    monkeypatch.setattr(publisher, "_upload_video_chunks", lambda url, p, *a: uploads.append(p))
    result = publisher.publish_video_to_tiktok(path, "test", convert_vertical=True)
    assert not result["vertical_9x16"] and uploads == [path]


def test_08_tiktok_upload_chunk_math_handles_10_to_20mb_files():
    from pipeline.infrastructure.tiktok_publisher import (
        _CHUNK_SIZE_BYTES,
        _MAX_SINGLE_CHUNK_BYTES,
        _compute_upload_chunks,
    )

    # Tep 13.6 MB (10-20 MB): phai gui 1 chunk voi chunk_size == video_size
    size_13_6mb = 14_261_917
    assert _compute_upload_chunks(size_13_6mb) == (size_13_6mb, 1)

    # Tep nho < 5 MB va dung 10 MB: 1 chunk voi chunk_size == video_size
    assert _compute_upload_chunks(1_000_000) == (1_000_000, 1)
    assert _compute_upload_chunks(_CHUNK_SIZE_BYTES) == (_CHUNK_SIZE_BYTES, 1)
    assert _compute_upload_chunks(2 * _CHUNK_SIZE_BYTES - 1) == (2 * _CHUNK_SIZE_BYTES - 1, 1)

    # Tep >= 20 MB: chia nhieu chunk 10 MB, total_chunk_count = floor >= 2
    assert _compute_upload_chunks(2 * _CHUNK_SIZE_BYTES) == (_CHUNK_SIZE_BYTES, 2)
    assert _compute_upload_chunks(29_527_176) == (_CHUNK_SIZE_BYTES, 2)
    assert _compute_upload_chunks(418_465_604) == (_CHUNK_SIZE_BYTES, 39)

    # Moi truong hop total_chunk_count == 1 bat buoc chunk_size == video_size va <= 64 MB
    for sz in (1, 4_999_999, 10_485_761, 14_367_077, 20_971_519):
        csize, count = _compute_upload_chunks(sz)
        assert count == 1 and csize == sz and csize <= _MAX_SINGLE_CHUNK_BYTES
