"""Không gọi TikTok thật, kể cả khi máy đã lưu phiên."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.routers import tiktok_routes
from pipeline.application import tiktok_direct_tasks as tasks
from pipeline.infrastructure import tiktok_web_uploader as web
from pipeline.infrastructure.tiktok_web_uploader import AutoTokUploader
from tests.test_api_routes import _create_job, _finish
from tests.test_api_routes import client as client

SESSION = "/api/tiktok/web-session"
TOKEN = "fake-session-only-for-local-test"
PASSWORD = "private-proxy-pass"


@pytest.fixture(autouse=True)
def engine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mock:
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))

    def save(name: str, token: str, dc: str, proxy: str) -> None:
        folder = web.web_root() / "autotok_home" / "accounts"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.json").write_text("{}", encoding="utf-8")

    mock = Mock()
    mock.save.side_effect = save
    mock.check.return_value = True
    mock.upload.return_value = "12345"
    monkeypatch.setattr(web, "runtime_available", lambda: True)
    monkeypatch.setattr(web, "AutoTokUploader", lambda root: mock)
    monkeypatch.setattr(web, "probe_video_dimensions", lambda _: (1080, 1920))
    return mock


def selection(client: TestClient) -> tuple[str, dict[str, Any]]:
    job = _create_job(client)
    out = _finish(client, job)
    filename = "video.vi.dubbed.mp4"
    (out / filename).write_bytes(b"v1")
    (out / "video.vi.txt").write_text("caption")
    return f"/api/tiktok/jobs/{job['id']}", {"version": 1, "filename": filename}


def test_session(client: TestClient, engine: Mock, caplog: pytest.LogCaptureFixture) -> None:
    assert not client.get(SESSION + "/status").json()["connected"]
    proxy = f"http://user:{PASSWORD}@localhost:8181"
    result = client.post(
        SESSION + "/import",
        json={
            "sessionid": " " + TOKEN + " ",
            "account_name": "my-account",
            "datacenter": " alisg ",
            "proxy": proxy,
        },
    )
    assert result.status_code == 200 and result.json()["has_proxy"]
    engine.save.assert_called_once_with("my-account", TOKEN, "alisg", proxy)
    assert client.post(SESSION + "/check").json()["last_checked_at"]
    meta = (web.web_root() / "session_meta.json").read_text("utf-8")
    for secret in [TOKEN, PASSWORD]:
        assert secret not in result.text + meta + caplog.text
    assert not client.post(SESSION + "/disconnect").json()["connected"]
    assert not list(web.web_root().rglob("*.json"))


@pytest.mark.parametrize("token", ["", " ", "x\n", "\x00bad", "x\ty", "a;b", {"x": TOKEN}])
def test_invalid(client: TestClient, token: object) -> None:
    res = client.post(SESSION + "/import", json={"sessionid": token})
    assert res.status_code == 400 and TOKEN not in res.text


def test_session_boundaries(
    client: TestClient, engine: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    for data in [{"account_name": "../me"}, {"datacenter": "bad\nid"}]:
        assert (
            client.post(SESSION + "/import", json={"sessionid": TOKEN, **data}).status_code == 400
        )
    assert (
        client.post(
            SESSION + "/import",
            json={"sessionid": TOKEN},
            headers={"Origin": "https://example.org"},
        ).status_code
        == 403
    )
    engine.save.assert_not_called()
    monkeypatch.setattr(web, "runtime_available", lambda: False)
    assert not client.get(SESSION + "/status").json()["available"]
    assert client.post(SESSION + "/import", json={"sessionid": TOKEN}).status_code == 400


def test_expiry(client: TestClient, engine: Mock) -> None:
    web.import_web_session(TOKEN)
    engine.check.return_value = False
    status = client.post(SESSION + "/check").json()
    assert not status["connected"] and "tt-target-idc" in status["last_error"]


def test_publish_sync(client: TestClient, engine: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    base, body = selection(client)
    path = base + "/publish-direct?sync=true"
    assert client.post(path, json={**body, "filename": "../video.vi.dubbed.mp4"}).status_code == 404
    response = client.post(path, json=body)
    assert response.status_code == 400 and "Cài đặt" in response.text
    web.import_web_session(TOKEN)
    convert = Mock()
    monkeypatch.setattr(web, "convert_to_vertical_9x16", convert)
    res = client.post(
        path,
        json={
            **body,
            "title": "a" * 2300,
            "visibility": "private",
            "ai_label": True,
            "allow_comment": False,
            "allow_duet": False,
            "allow_stitch": False,
        },
    )
    task = res.json()
    assert task["status"] == "done" and task["progress"] == 100
    assert task["video_id"] == "12345" and not task["vertical_9x16"]
    convert.assert_not_called()
    args, options = engine.upload.call_args
    assert args[1].read_bytes() == b"v1" and len(args[2]) == 2200
    assert options == {
        "visibility": "private",
        "ai_label": True,
        "allow_comment": False,
        "allow_duet": False,
        "allow_stitch": False,
    }
    assert client.get("/api/tiktok/direct-tasks/" + task["task_id"]).json() == task
    assert client.get(base + "/direct-tasks").json() == [task]
    assert client.get("/api/tiktok/direct-tasks/missing").status_code == 404
    assert client.post(base + "/publish", json={**body, "mode": "direct"}).status_code == 422
    assert client.post(path, json={**body, "visibility": "friends"}).status_code == 422


@pytest.mark.parametrize("title", ["", "Mình tự viết\n#Piano"])
def test_publish_routes_only_add_credit_when_generating_caption(
    client: TestClient, engine: Mock, monkeypatch: pytest.MonkeyPatch, title: str
) -> None:
    monkeypatch.setattr(
        "pipeline.infrastructure.gemini_translator.resolve_gemini_api_keys", lambda: []
    )
    download = {"url": "https://youtu.be/abc123", "title": "Piano", "uploader": "Mark Rober"}
    options = json.dumps({"source": {"download": download}})
    job = client.post("/api/jobs", data={"options": options}).json()
    filename = "Piano.vi.dubbed.mp4"
    (_finish(client, job) / filename).write_bytes(b"video")
    base = f"/api/tiktok/jobs/{job['id']}"
    body = {"version": 1, "filename": filename, "title": title}
    web.import_web_session(TOKEN)
    schedule = Mock(
        return_value={
            "id": "fake",
            "status": "pending",
            "mode": "inbox",
            "privacy_level": "SELF_ONLY",
        }
    )
    monkeypatch.setattr(tiktok_routes, "create_schedule", schedule)
    monkeypatch.setattr(tiktok_routes, "run_due_schedules", Mock())

    assert client.post(base + "/publish", json=body).json()["status"] == "pending"
    assert client.post(base + "/publish-direct?sync=true", json=body).json()["status"] == "done"
    caption = schedule.call_args.kwargs["caption"]
    assert caption == engine.upload.call_args.args[2]
    if title:
        assert caption == title
    else:
        assert "\nCre: Mark Rober\n\n#" in caption


def test_direct_credit_only_used_for_caption(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    base, body = selection(client)
    web.import_web_session(TOKEN)
    generate = Mock(return_value="Mô tả\nCre: Mark Rober")
    upload = Mock(return_value={"video_id": "12345"})
    monkeypatch.setattr(tiktok_routes, "generate_tiktok_caption", generate)
    monkeypatch.setattr(web, "publish_video_direct_web", upload)
    path = base + "/publish-direct?sync=true"
    assert client.post(path, json={**body, "credit": "x" * 256}).status_code == 422
    res = client.post(path, json={**body, "title": "", "credit": "Mark Rober"})
    assert res.json()["status"] == "done"
    assert generate.call_args.kwargs["credit"] == "Mark Rober"
    upload.assert_called_once()
    assert upload.call_args.args[1] == generate.return_value
    assert "credit" not in upload.call_args.kwargs


def test_version_and_background(
    client: TestClient, engine: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    base, body = selection(client)
    web.import_web_session(TOKEN)
    jid = base.rsplit("/", 1)[1]
    assert client.post(f"/api/jobs/{jid}/rerun").status_code == 200
    monkeypatch.setattr(tiktok_routes, "generate_tiktok_caption", lambda text, **kw: "AI " + text)
    res = client.post(base + "/publish-direct", json=body).json()
    assert res["status"] == "pending"
    task = client.get("/api/tiktok/direct-tasks/" + res["task_id"]).json()
    assert task["status"] == "done" and task["version"] == 1
    assert engine.upload.call_args.args[1].read_bytes() == b"v1"
    assert engine.upload.call_args.args[2] == "AI caption"


@pytest.mark.parametrize(
    "error", ["", "Publish failed", "cookie expired", "CAPTCHA", "proxy timeout"]
)
def test_horizontal_and_failures(
    client: TestClient,
    engine: Mock,
    monkeypatch: pytest.MonkeyPatch,
    error: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    base, body = selection(client)
    web.import_web_session(TOKEN)
    monkeypatch.setattr(web, "probe_video_dimensions", lambda _: (1920, 1080))

    def convert(src: Path, dest: Path) -> Path:
        dest.write_bytes(src.read_bytes() + b"-vertical")
        return dest

    monkeypatch.setattr(web, "convert_to_vertical_9x16", convert)
    if error:
        engine.upload.side_effect = RuntimeError(error + " " + TOKEN + " " + PASSWORD)
    result = client.post(base + "/publish-direct?sync=true", json={**body, "title": "Tiêu đề"})
    task = result.json()
    assert task["status"] == ("failed" if error else "done")
    if error:
        assert task["error"] and task["finished_at"]
    else:
        assert task["vertical_9x16"]
    assert not engine.upload.call_args.args[1].exists()
    assert engine.upload.call_count == 1
    for secret in (TOKEN, PASSWORD):
        assert secret not in result.text + caplog.text + json.dumps(tasks.history())
    if "expired" in error:
        assert not web.get_web_session_status()["connected"]


def test_busy_and_restart(client: TestClient, engine: Mock) -> None:
    base, body = selection(client)
    web.import_web_session(TOKEN)
    video = next(web.web_root().parent.rglob("*.dubbed.mp4"))
    row, run = tasks.prepare("one", 1, video, lambda: "Mẫu", {"visibility": "private"})
    try:
        assert tasks.history()[0]["status"] == "pending"
        assert client.post(base + "/publish-direct", json=body).status_code == 409
    finally:
        run()
    assert engine.upload.call_count == 1
    web.write_json(web.web_root() / "direct_tasks.json", [row])
    assert tasks.history()[0]["status"] == "failed"
    assert engine.upload.call_count == 1


def test_sdk_contract(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import sys

    from pipeline.infrastructure import tiktok_studio_browser as studio

    sdk = Mock()
    sdk.upload_video.return_value = SimpleNamespace(video_id="789")
    fake_account = SimpleNamespace(name="user", cookies=[], datacenter="alisg")
    sdk.AccountStore.return_value.load.return_value = fake_account
    monkeypatch.setitem(sys.modules, "autotok", sdk)

    studio_mock = Mock(return_value="7722872424424967442")
    monkeypatch.setattr(studio, "upload_via_tiktok_studio", studio_mock)

    uploader = AutoTokUploader(tmp_path)
    uploader.save("user", TOKEN, "alisg", "")
    assert (
        uploader.upload("user", tmp_path / "test.mp4", "Tiêu đề", visibility="private")
        == "7722872424424967442"
    )
    assert studio_mock.call_count == 1
    assert "schedule" not in studio_mock.call_args.kwargs

    monkeypatch.setenv("VIETDUB_TIKTOK_WEB_ENGINE", "autotok")
    assert uploader.upload("user", tmp_path / "test.mp4", "Tiêu đề", visibility="private") == "789"
    assert "schedule" not in sdk.upload_video.call_args.kwargs


def test_studio_browser_uploader_hydrates_guards_visibility_and_handles_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import sys

    from pipeline.infrastructure import tiktok_studio_browser as studio

    class _NotLoggedInError(Exception):
        pass

    class _PublishError(Exception):
        def __init__(self, msg: str, *, status_code=None, status_msg="", response=None):
            super().__init__(msg)
            self.status_code = status_code
            self.status_msg = status_msg
            self.response = response

    class _PublishUncertainError(Exception):
        pass

    class _SigningError(Exception):
        pass

    class _UploadError(Exception):
        pass

    fake_errors = SimpleNamespace(
        NotLoggedInError=_NotLoggedInError,
        PublishError=_PublishError,
        PublishUncertainError=_PublishUncertainError,
        SigningError=_SigningError,
        UploadError=_UploadError,
    )
    fake_settings = SimpleNamespace(DEFAULT_USER_AGENT="Mozilla/5.0 Test")
    monkeypatch.setitem(
        sys.modules, "autotok", SimpleNamespace(settings=fake_settings, errors=fake_errors)
    )
    monkeypatch.setitem(sys.modules, "autotok.settings", fake_settings)
    monkeypatch.setitem(sys.modules, "autotok.errors", fake_errors)

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"mp4-bytes")
    account = SimpleNamespace(
        name="default",
        user_agent=None,
        datacenter="alisg",
        cookies=[{"name": "sessionid", "value": TOKEN, "domain": ".tiktok.com", "path": "/"}],
        get_proxy=lambda: None,
    )

    def _run_with_scenario(
        *,
        passport_ok: bool = True,
        payload_vis: int = 1,
        post_response: dict[str, Any] | None = None,
        requested_vis: str = "private",
    ) -> tuple[str | None, list[str]]:
        visited: list[str] = []
        route_handlers: list[Any] = []
        aborted = False

        class _FakeLocator:
            def __init__(self, selector: str) -> None:
                self.selector = selector

            @property
            def first(self) -> _FakeLocator:
                return self

            @property
            def last(self) -> _FakeLocator:
                return self

            def count(self) -> int:
                if self.selector == ".TUXModal-overlay":
                    return 0
                if "Only you" in self.selector or "Everyone" in self.selector:
                    return 1
                if self.selector in (
                    "input[type='file']",
                    "button[data-e2e='post_video_button']",
                    "div[contenteditable='true']",
                ):
                    return 1
                return 0

            def inner_text(self) -> str:
                return "Only you" if requested_vis == "private" else "Everyone"

            def wait_for(self, **_kw: Any) -> None:
                return None

            def set_input_files(self, _path: str) -> None:
                return None

            def click(self, **_kw: Any) -> None:
                if self.selector == "button[data-e2e='post_video_button']" and route_handlers:
                    payload = {
                        "feature_common_info_list": [
                            {"privacy_setting_info": {"visibility_type": payload_vis}}
                        ],
                        "single_post_req_list": [{"video_id": "vid-fallback"}],
                    }

                    class _FakeRoute:
                        request = SimpleNamespace(post_data=json.dumps(payload))

                        def abort(self) -> None:
                            nonlocal aborted
                            aborted = True

                        def fetch(self, **_kw: Any) -> Any:
                            data = post_response or {
                                "status_code": 0,
                                "status_msg": "",
                                "single_post_resp_list": [{"item_id": "7722872424424967442"}],
                            }
                            return SimpleNamespace(status=200, json=lambda: data)

                        def fulfill(self, **_kw: Any) -> None:
                            return None

                    route_handlers[0](_FakeRoute())

        class _FakePage:
            url = "https://www.tiktok.com/tiktokstudio/upload"
            keyboard = SimpleNamespace(press=lambda _k: None, insert_text=lambda _t: None)

            def goto(self, url: str, **_kw: Any) -> Any:
                visited.append(url)
                if "passport/web/account/info" in url:
                    return SimpleNamespace(
                        status=200,
                        json=lambda: {"message": "success" if passport_ok else "error"},
                    )
                return SimpleNamespace(status=200, json=lambda: {})

            def wait_for_timeout(self, _ms: int) -> None:
                return None

            def wait_for_function(self, *_a: Any, **_kw: Any) -> None:
                return None

            def route(self, _pattern: str, handler: Any) -> None:
                route_handlers.append(handler)

            def locator(self, selector: str) -> _FakeLocator:
                return _FakeLocator(selector)

            def evaluate(self, *_a: Any, **_kw: Any) -> None:
                return None

        class _FakeContext:
            def add_cookies(self, _c: list[dict[str, Any]]) -> None:
                return None

            def new_page(self) -> _FakePage:
                return _FakePage()

        class _FakeBrowser:
            def new_context(self, **_kw: Any) -> _FakeContext:
                return _FakeContext()

            def close(self) -> None:
                return None

        class _FakePW:
            chromium = SimpleNamespace(launch=lambda **_kw: _FakeBrowser())

            def __enter__(self) -> _FakePW:
                return self

            def __exit__(self, *_a: Any) -> None:
                return None

        monkeypatch.setitem(
            sys.modules, "playwright.sync_api", SimpleNamespace(sync_playwright=lambda: _FakePW())
        )
        res = studio.upload_via_tiktok_studio(
            account, video, "Mô tả #test", visibility=requested_vis
        )
        assert not aborted
        return res, visited

    # 1. Success path hydrates passport -> home -> studio upload and returns real item_id
    item_id, visited = _run_with_scenario(payload_vis=1, requested_vis="private")
    assert item_id == "7722872424424967442"
    assert visited == [studio.PASSPORT_INFO_URL, studio.HOME_URL, studio.STUDIO_UPLOAD_URL]

    # 2. Hard visibility safety guard aborts if requested private (1) but payload has public (0)
    with pytest.raises(_UploadError, match="quyền hiển thị"):
        _run_with_scenario(payload_vis=0, requested_vis="private")

    # 3. Expired session fails immediately at passport check before opening upload page
    with pytest.raises(_NotLoggedInError):
        _run_with_scenario(passport_ok=False)

    # 4. TikTok publish status_code=5 raises PublishError cleanly without leaking cookies
    with pytest.raises(_PublishError) as exc_info:
        _run_with_scenario(
            payload_vis=1,
            requested_vis="private",
            post_response={"status_code": 5, "status_msg": "Invalid parameters"},
        )
    assert exc_info.value.status_code == 5
    assert TOKEN not in str(exc_info.value)


def test_stale_account_and_changed_file(client: TestClient, engine: Mock) -> None:
    base, body = selection(client)
    web.import_web_session(TOKEN)
    stale = client.post(base + "/publish-direct", json={**body, "session_updated_at": "old"})
    assert stale.status_code == 400 and "đã thay đổi" in stale.text
    video = next(web.web_root().parent.rglob("*.dubbed.mp4"))
    _, run = tasks.prepare("one", 1, video, lambda: "Mẫu", {"visibility": "private"})
    video.write_bytes(b"other-version")
    assert run()["status"] == "failed"
    engine.upload.assert_not_called()


def test_history_limit_and_session_change(client: TestClient, engine: Mock) -> None:
    selection(client)
    web.import_web_session(TOKEN)
    video = next(web.web_root().parent.rglob("*.dubbed.mp4"))
    tasks_path = web.web_root() / "direct_tasks.json"
    web.write_json(tasks_path, [{"task_id": str(i), "status": "done"} for i in range(50)])
    _, run = tasks.prepare("one", 1, video, lambda: "Mẫu", {"visibility": "private"})
    web.import_web_session("another-token", account_name="other")
    assert run()["status"] == "failed"
    assert len(tasks.history()) == 50 and tasks.history()[-1]["task_id"] == "48"
    assert not (web.web_root() / "autotok_home" / "accounts" / "default.json").exists()
    engine.upload.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "description", "attrs", "expected"),
    [
        (
            "PublishError",
            "TikTok rejected the post: duplicate post",
            {"status_code": 12345},
            {"stage": "publish", "reason": "duplicate", "tiktok_code": 12345},
        ),
        (
            "PublishError",
            "publish: HTTP 403",
            {"status_msg": "denied"},
            {"stage": "publish", "reason": "access", "http_status": 403},
        ),
        (
            "UploadError",
            "upload part 41: HTTP 503",
            {"status": 503},
            {"stage": "upload part", "reason": "server", "http_status": 503, "part": 41},
        ),
        (
            "UploadError",
            "apply upload: unexpected response",
            {"body": '{"status_code":456}'},
            {"stage": "apply upload", "reason": "invalid_response", "tiktok_code": 456},
        ),
        (
            "UploadError",
            "finish upload: network error",
            {},
            {"stage": "finish upload", "reason": "network"},
        ),
        (
            "PublishUncertainError",
            "publish request failed",
            {},
            {"stage": "publish", "reason": "uncertain"},
        ),
        ("SigningError", "failed", {}, {"stage": "browser", "reason": "browser"}),
        (
            "PublishError",
            "rejected",
            {"status_code": TOKEN, "status_msg": PASSWORD},
            {"stage": "publish", "tiktok_code": None, "reason": "rejected"},
        ),
    ],
)
def test_redacted_failure_diagnostics(
    client: TestClient,
    engine: Mock,
    capsys: pytest.CaptureFixture[str],
    kind: str,
    description: str,
    attrs: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    base, body = selection(client)
    web.import_web_session(TOKEN)
    failure = type(kind, (Exception,), attrs)(description + " " + TOKEN + " " + PASSWORD)
    engine.upload.side_effect = failure
    task = client.post(base + "/publish-direct?sync=true", json={**body, "title": "test"}).json()
    assert task["status"] == "failed"
    diagnostic = task["diagnostic"]
    assert diagnostic["error_type"] == kind
    assert all(diagnostic[k] == v for k, v in expected.items())
    assert client.get(base + "/direct-tasks").json()[0]["diagnostic"] == diagnostic
    assert engine.upload.call_count == 1
    assert web.get_web_session_status()["connected"]
    logs = capsys.readouterr()
    assert task["task_id"] in logs.out
    public = logs.out + logs.err + json.dumps(task) + json.dumps(web.get_web_session_status())
    assert TOKEN not in public and PASSWORD not in public


def test_utf8_json_charset_header(client: TestClient) -> None:
    res = client.get(SESSION + "/status")
    assert res.status_code == 200
    assert res.headers["content-type"].lower() == "application/json; charset=utf-8"


def test_detect_mojibake_blocks_corrupted_caption_allows_clean_vietnamese(
    client: TestClient, engine: Mock
) -> None:
    assert not web.detect_mojibake(
        "[Phần 1] Liệu chúng ta có thể tự thổi vào cánh buồm? 🚀 #KhoaHoc #MarkRober"
    )
    assert web.detect_mojibake("[Pháº§n 1] Liá»u chÃºng ta cÃ³ thá» tá»± thá»i")
    assert web.detect_mojibake("Nội dung có emoji lỗi ðŸš€")

    base, body = selection(client)
    web.import_web_session(TOKEN)
    res = client.post(
        base + "/publish-direct?sync=true",
        json={**body, "title": "[Pháº§n 1] Liá»u chÃºng ta cÃ³ thá»"},
    )
    task = res.json()
    assert task["status"] == "failed"
    assert "UTF-8" in (task["error"] or "")
    engine.upload.assert_not_called()


def test_tokenize_caption_line_preserves_vietnamese_and_hashtags() -> None:
    from pipeline.infrastructure.tiktok_studio_browser import tokenize_caption_line

    tokens = tokenize_caption_line("Thí nghiệm vật lý cực đỉnh! #KhoaHoc #VậtLý #MarkRober")
    assert tokens == [
        ("Thí nghiệm vật lý cực đỉnh! ", False),
        ("#KhoaHoc", True),
        (" ", False),
        ("#VậtLý", True),
        (" ", False),
        ("#MarkRober", True),
    ]


def test_host_chrome_bridge_app_auth_and_path_traversal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import importlib.util

    storage = tmp_path / "storage"
    storage.mkdir(parents=True)
    monkeypatch.setenv("TIKTOK_BRIDGE_STORAGE_DIR", str(storage))

    bridge_path = Path(__file__).resolve().parents[1] / "scripts" / "tiktok_host_bridge.py"
    spec = importlib.util.spec_from_file_location("tiktok_host_bridge_test", bridge_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    bridge_client = TestClient(mod.app)
    health = bridge_client.get("/health")
    assert health.status_code == 200
    assert health.headers["content-type"].lower() == "application/json; charset=utf-8"

    # Khong co Bearer token -> 401; sai token -> 403
    assert bridge_client.post("/session/check").status_code == 401
    assert (
        bridge_client.post("/session/check", headers={"Authorization": "Bearer wrong"}).status_code
        == 403
    )

    auth = {"Authorization": f"Bearer {mod.runtime.token}"}
    assert bridge_client.post("/session/check", headers=auth).json() == {
        "connected": False,
        "reason": "no_profile",
    }
    # Chan path traversal
    assert (
        bridge_client.post(
            "/publish",
            headers=auth,
            json={"video_rel_path": "../outside.mp4", "caption": "Xin chào"},
        ).status_code
        == 400
    )


def test_host_chrome_login_check_dry_run_and_disconnect(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    base, body = selection(client)
    monkeypatch.setenv("TIKTOK_HOST_BRIDGE_URL", "http://host.docker.internal:5175")

    root = web.web_root()
    root.mkdir(parents=True, exist_ok=True)
    (root / ".bridge_token").write_text("bridge-secret-token-for-unit-test-only", encoding="utf-8")

    # Tao truoc cookie cu de kiem chung open-login xoa sach cookie cu
    old_cookie_dir = root / "autotok_home" / "accounts"
    old_cookie_dir.mkdir(parents=True, exist_ok=True)
    (old_cookie_dir / "default.json").write_text("{}", encoding="utf-8")

    fake_bridge_calls: list[tuple[str, str]] = []

    def fake_request(
        self: web.HostChromeBridgeUploader,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float = 20.0,
        auth: bool = True,
    ) -> dict[str, Any]:
        fake_bridge_calls.append((method, path))
        if path == "/health":
            return {"status": "ok", "chrome_found": True}
        if path == "/session/login":
            (root / "chrome_profile").mkdir(parents=True, exist_ok=True)
            return {"connected": True, "account_name": "dau_than", "auth_mode": "host_chrome"}
        if path == "/session/check":
            return {"connected": True, "account_name": "dau_than"}
        if path == "/session/disconnect":
            return {"connected": False}
        if path == "/publish":
            assert payload and payload["dry_run"] is True
            assert payload["caption"] == "Thí nghiệm vật lý 🚀 #KhoaHoc"
            return {"task_id": "bridge-t1", "status": "running", "progress": 35}
        if path == "/tasks/bridge-t1":
            return {
                "task_id": "bridge-t1",
                "status": "done",
                "progress": 100,
                "video_id": None,
                "message": "Hoàn tất kiểm tra Dry-Run.",
                "dry_run_report": {
                    "has_headless_marker": False,
                    "tz_name": "Asia/Ho_Chi_Minh",
                    "webdriver": False,
                    "visibility_type": 1,
                    "text_extra_hashtags": ["KhoaHoc"],
                },
            }
        raise AssertionError(f"Unexpected path {path}")

    monkeypatch.setattr(web.HostChromeBridgeUploader, "_request", fake_request)

    status0 = client.get(SESSION + "/status").json()
    assert status0["auth_mode"] == "host_chrome"
    assert status0["bridge_online"] is True
    assert not status0["connected"]

    login_res = client.post(SESSION + "/open-login", json={"account_name": "default"}).json()
    assert login_res["connected"] is True
    assert login_res["provider"] == "host_chrome"
    assert login_res["account_name"] == "dau_than"
    assert not old_cookie_dir.exists()

    checked = client.post(SESSION + "/check").json()
    assert checked["connected"] is True
    assert ("POST", "/session/check") in fake_bridge_calls

    dry = client.post(
        base + "/publish-direct?sync=true&dry_run=true",
        json={**body, "title": "Thí nghiệm vật lý 🚀 #KhoaHoc", "visibility": "private"},
    ).json()
    assert dry["status"] == "done"
    assert dry["dry_run"] is True
    assert dry["dry_run_report"]["has_headless_marker"] is False
    assert dry["dry_run_report"]["tz_name"] == "Asia/Ho_Chi_Minh"
    assert dry["dry_run_report"]["text_extra_hashtags"] == ["KhoaHoc"]

    disc = client.post(SESSION + "/disconnect").json()
    assert disc["connected"] is False
    assert not (root / "chrome_profile").exists()


def test_host_chrome_poll_recovers_from_transient_disconnect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    storage = tmp_path / "storage"
    video = storage / "job1" / "clip.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"mp4")
    root = storage / "tiktok_web"
    root.mkdir(parents=True)
    (root / ".bridge_token").write_text("x" * 40, encoding="utf-8")

    uploader = web.HostChromeBridgeUploader(root, "http://host.docker.internal:5175", storage)
    polls = {"n": 0}

    def flaky_request(
        self: web.HostChromeBridgeUploader,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float = 20.0,
        auth: bool = True,
    ) -> dict[str, Any]:
        if path == "/publish":
            return {"task_id": "t-flaky", "status": "running", "progress": 35}
        if path == "/tasks/t-flaky":
            polls["n"] += 1
            if polls["n"] <= 2:
                raise ValueError(web.BRIDGE_OFFLINE)
            return {
                "task_id": "t-flaky",
                "status": "done",
                "progress": 100,
                "video_id": "77999",
                "message": "TikTok đã nhận bài đăng.",
            }
        raise AssertionError(path)

    monkeypatch.setattr(web.HostChromeBridgeUploader, "_request", flaky_request)
    monkeypatch.setattr("pipeline.infrastructure.tiktok_bridge_client.time.sleep", lambda _s: None)
    assert uploader.upload("default", video, "Xin chào #test", visibility="private") == "77999"
    assert polls["n"] == 3
