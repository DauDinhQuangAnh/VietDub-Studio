"""Unit tests cho pipeline/application/job_logger.py."""

from pathlib import Path

from pipeline.application.job_logger import (
    append_job_log,
    capture_job_stdout,
    read_job_logs,
)


def test_append_and_read_job_logs_aggregates_stages(tmp_path: Path) -> None:
    append_job_log(tmp_path, "download", "Đang tải video...")
    append_job_log(tmp_path, "download", "Đã tải xong 12.5 MB", level="success")
    append_job_log(tmp_path, "dub", "Đang tạo giọng nhóm 1/2")
    append_job_log(tmp_path, "dub", "Lỗi nhỏ", level="error")

    result = read_job_logs(tmp_path)
    assert len(result["entries"]) == 4
    assert [s["stage"] for s in result["stages"]] == ["download", "dub"]
    assert result["stages"][0]["count"] == 2
    assert result["stages"][0]["label"] == "Tải video"
    assert result["stages"][1]["has_error"] is True


def test_capture_job_stdout_throttles_download_progress(tmp_path: Path) -> None:
    stage = {"current": "download"}
    with capture_job_stdout(tmp_path, lambda: stage["current"]):
        print("[download]   1.0% of 10.0MiB")
        print("[download]   5.2% of 10.0MiB")
        print("[download]  12.4% of 10.0MiB")
        print("[download] 100.0% of 10.0MiB")
        stage["current"] = "dub"
        print("[tts] Nhóm 1/3 xong")

    result = read_job_logs(tmp_path)
    messages = [e["message"] for e in result["entries"]]
    assert "[download]   1.0% of 10.0MiB" in messages
    assert "[download]   5.2% of 10.0MiB" not in messages  # throttled in same 0-9% bucket
    assert "[download]  12.4% of 10.0MiB" in messages
    assert "[download] 100.0% of 10.0MiB" in messages
    assert any(
        e["stage"] == "dub" and "[tts] Nhóm 1/3 xong" in e["message"] for e in result["entries"]
    )
