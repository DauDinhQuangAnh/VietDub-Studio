"""Kiểm tra giao tiếp giữa API, Chrome Bridge và Studio mà không mở trình duyệt."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, Mock, call

import pytest

from pipeline.infrastructure import tiktok_studio_browser as studio
from pipeline.infrastructure import tiktok_web_uploader as web
from pipeline.infrastructure.tiktok_diagnostics import DirectUploadError
from pipeline.infrastructure.tiktok_studio_post import StudioPost


def test_post_waits_until_fulfill_finishes() -> None:
    post = StudioPost("public", dry_run=False)
    route = MagicMock()
    route.request.post_data = "{}"
    upstream = route.fetch.return_value
    upstream.status = 200
    upstream.json.return_value = {"status_code": 0, "project_id": "mock-ok"}

    def check_incomplete() -> None:
        assert post.report is not None and not post.done
        with pytest.raises(studio.StudioError) as err:
            post.result()
        assert err.value.kind == "PublishUncertainError"
        assert "HTTP None" not in str(err.value)

    def fetch(*, timeout: int) -> MagicMock:
        check_incomplete()
        return upstream

    def fulfill(*, response: MagicMock) -> None:
        assert post.http_status == 200
        check_incomplete()

    route.fetch.side_effect = fetch
    route.fulfill.side_effect = fulfill
    post.handle(route)
    assert post.done and post.result()["video_id"] == "mock-ok"


@pytest.mark.parametrize("delay_ms", [2_400, 37_000, None])
def test_pending_post_waits_for_response_without_clicking_again(delay_ms: int | None) -> None:
    post = StudioPost("public", dry_run=False)
    page = MagicMock()
    page.locator.return_value.count.return_value = 0
    elapsed = 0

    def tick(ms: int) -> None:
        nonlocal elapsed
        elapsed += ms
        post.report = {"visibility_type": 0}
        if delay_ms is not None and elapsed >= delay_ms:
            post.http_status = 200
            post.response = {"status_code": 0, "project_id": "delayed"}
            post.done = True

    page.wait_for_timeout.side_effect = tick
    studio._wait_for_post(page, post)
    page.locator.assert_called_once_with(".TUXModal-overlay")
    if delay_ms is None:
        with pytest.raises(studio.StudioError) as err:
            post.result()
        assert err.value.kind == "PublishUncertainError"
    else:
        assert post.result()["video_id"] == "delayed"


@pytest.mark.parametrize("case", ["preview", "guard", "network"])
def test_aborted_post_finishes_after_abort(case: str) -> None:
    post = StudioPost("public", dry_run=case == "preview")
    route = MagicMock()
    privacy = '{"visibility_type":1}' if case == "guard" else "null"
    route.request.post_data = (
        '{"feature_common_info_list":[{"privacy_setting_info":' + privacy + "}]}"
    )

    def abort() -> None:
        assert not post.done

    route.fetch.side_effect = TimeoutError()
    route.abort.side_effect = abort
    post.handle(route)
    route.abort.assert_called_once()
    if case != "network":
        route.fetch.assert_not_called()
    assert post.done
    if case == "preview":
        assert post.result()["dry_run_report"]["visibility_type"] is None
    else:
        with pytest.raises(studio.StudioError) as err:
            post.result()
        assert err.value.kind == ("UploadError" if case == "guard" else "PublishUncertainError")


@pytest.mark.parametrize("dry_run", [True, False])
def test_studio_post_and_preview(tmp_path: Path, dry_run: bool) -> None:
    page = MagicMock()
    page.url = studio.STUDIO_UPLOAD_URL
    page.locator.return_value.first.count.return_value = 0
    route = MagicMock()
    route.request.post_data = (
        '{"feature_common_info_list":[{"privacy_setting_info":{"visibility_type":0}}],'
        '"single_post_req_list":[{"video_id":"fallback","caption":"Xin chào"}]}'
    )
    route.fetch.return_value.status = 200
    route.fetch.return_value.json.return_value = {"status_code": 0}

    def submit(**_kwargs: object) -> None:
        page.route.call_args.args[1](route)

    page.locator.return_value.first.click.side_effect = submit
    progress = Mock()
    result = studio.publish_on_studio_page(
        page, tmp_path / "clip.mp4", "Xin chào", dry_run=dry_run, on_progress=progress
    )
    assert [c.args[1] for c in progress.call_args_list] == [45, 60, 78, 90]
    assert result["dry_run"] is dry_run
    if dry_run:
        route.abort.assert_called_once()
        route.fetch.assert_not_called()
        assert result["video_id"] is None
        assert result["dry_run_report"]["caption_text"] == "Xin chào"
    else:
        route.fetch.assert_called_once_with(timeout=60_000)
        route.fulfill.assert_called_once_with(response=route.fetch.return_value)
        assert result["video_id"] == "fallback"


def test_bridge_deduplicates_progress_and_maps_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uploader = web.HostChromeBridgeUploader(tmp_path, "http://localhost", tmp_path)
    uploading = {"status": "running", "progress": 45, "message": "Đang tải"}
    request = Mock(
        side_effect=[
            {"task_id": "abc"},
            uploading,
            uploading,
            {
                "status": "failed",
                "progress": 90,
                "message": "Lỗi đăng",
                "error_kind": "PublishError",
                "http_status": 429,
                "status_code": 123,
            },
        ]
    )
    monkeypatch.setattr(uploader, "_request", request)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    progress = Mock()
    with pytest.raises(RuntimeError) as error:
        uploader.upload("default", tmp_path / "clip.mp4", "Test", on_progress=progress)
    assert progress.call_args_list == [call("Đang tải", 45), call("Lỗi đăng", 90)]
    diagnostic = DirectUploadError(error.value).diagnostic
    assert diagnostic["error_type"] == "PublishError"
    assert diagnostic["http_status"] == 429
    assert diagnostic["tiktok_code"] == 123
    assert diagnostic["reason"] == "rate_limit"


@pytest.fixture
def bridge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("TIKTOK_BRIDGE_STORAGE_DIR", str(tmp_path))
    script = Path(__file__).resolve().parents[1] / "scripts" / "tiktok_host_bridge.py"
    spec = importlib.util.spec_from_file_location("test_bridge_worker", script)
    assert spec and spec.loader
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    bridge._profile_dir().mkdir()
    monkeypatch.setitem(sys.modules, "playwright.sync_api", MagicMock())
    monkeypatch.setattr(bridge, "_launch_chrome", MagicMock())
    return bridge


@pytest.mark.parametrize("login", [True, False])
def test_bridge_session_lifecycle(bridge: ModuleType, login: bool) -> None:
    context = bridge._launch_chrome.return_value
    page = context.pages[0]
    page.url = studio.STUDIO_UPLOAD_URL
    page.is_closed.return_value = False
    page.locator.return_value.count.return_value = 1
    page.evaluate.return_value = "kenh_test"
    auth = f"Bearer {bridge.runtime.token}"
    if login:
        result = bridge.session_login(bridge.LoginIn(), authorization=auth)
    else:
        result = bridge.session_check(authorization=auth)
    assert result["connected"] and result["account_name"] == "kenh_test"
    assert bridge._launch_chrome.call_args.kwargs["visible"] is login
    context.close.assert_called_once()
    assert not bridge.runtime.lock.locked()


@pytest.mark.parametrize("fail", [False, True])
def test_host_publish_worker(
    bridge: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail: bool
) -> None:
    (tmp_path / "clip.mp4").write_bytes(b"mp4")
    context = bridge._launch_chrome.return_value
    publish = Mock(return_value={"video_id": "123", "dry_run": False})
    if fail:
        publish.side_effect = studio.StudioError("rejected", kind="PublishError", status_code=5)
    monkeypatch.setattr(bridge, "publish_on_studio_page", publish)
    thread = Mock()
    monkeypatch.setattr(bridge.threading, "Thread", thread)
    body = bridge.PublishIn(video_rel_path="clip.mp4", caption="Mô tả", ai_label=True)
    row = bridge.start_publish(body, authorization=f"Bearer {bridge.runtime.token}")
    assert row["status"] == "running" and bridge.runtime.lock.locked()
    worker = thread.call_args.kwargs
    worker["target"](*worker.get("args", ()), **worker.get("kwargs", {}))
    context.close.assert_called_once()
    assert not bridge.runtime.lock.locked()
    assert publish.call_args.kwargs["ai_label"] is True
    assert publish.call_args.kwargs["visibility"] == "private"
    result = bridge.runtime.get_task(row["task_id"])
    if fail:
        assert result["status"] == "failed" and result["status_code"] == 5
    else:
        assert result["status"] == "done" and result["video_id"] == "123"
