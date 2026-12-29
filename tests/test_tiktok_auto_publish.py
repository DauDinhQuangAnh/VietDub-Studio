"""Không kết nối TikTok. Dùng đồng hồ giả và nhật ký đăng trực tiếp thật."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.database import job_repo
from pipeline.application import tiktok_auto_publish as auto
from pipeline.application import tiktok_direct_tasks as tasks
from pipeline.infrastructure import tiktok_web_uploader as web
from tests.test_api_routes import _create_job, _finish
from tests.test_api_routes import client as client

BASE = "/api/tiktok/auto-publish"


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    clock = datetime(2026, 1, 1, tzinfo=UTC)
    jobs = {}

    def advance(minutes: int):
        nonlocal clock
        clock += timedelta(minutes=minutes)

    def finish(n: int):
        job = jobs[str(n)]
        job.status = "done"
        job.updated_at = clock
        (Path(job.output_dir) / "clip.vi.dubbed.mp4").write_bytes(b"video")
        (Path(job.output_dir) / "clip.vi.txt").write_text("Nội dung", encoding="utf8")

    for n in range(1, 6):
        folder = tmp_path / str(n) / "output"
        folder.mkdir(parents=True)
        jobs[str(n)] = SimpleNamespace(
            id=str(n),
            filename=f"Clip {n}.mp4",
            status="running",
            output_dir=str(folder),
            created_at=clock,
            updated_at=clock,
        )
    session = {
        "available": True,
        "connected": True,
        "bridge_online": True,
        "provider": "host_chrome",
        "updated_at": "stamp",
        "account_name": "fake",
    }
    monkeypatch.setattr(web, "get_web_session_status", lambda: session)
    publish = Mock(return_value={"video_id": "example"})
    monkeypatch.setattr(web, "publish_video_direct_web", publish)
    generate = Mock(return_value="Mô tả")
    monkeypatch.setattr(auto, "generate_tiktok_caption", generate)
    monkeypatch.setattr(auto, "now", lambda: clock)

    def add(count=1, **opts):
        with auto.edit() as queue:
            queue.configure(auto.Config(**opts))
            auto.enqueue(
                queue, [auto.Selection(job_id=str(n)) for n in range(1, count + 1)], jobs.get
            )

    return SimpleNamespace(
        add=add,
        finish=finish,
        advance=advance,
        tick=lambda: auto.tick(jobs.get),
        jobs=jobs,
        publish=publish,
        session=session,
        generate=generate,
        view=lambda: auto.view(auto.load(), jobs.get)["items"],
    )


@pytest.mark.parametrize(
    ("credit", "expected"),
    [("Mark Rober", "Mark Rober"), ("  ", "Original Channel"), (None, "Original Channel")],
)
def test_queue_caption_credit_and_legacy_file(env, credit, expected):
    env.finish(1)
    root = Path(env.jobs["1"].output_dir).parent
    (root / "job_config.json").write_text(
        '{"source":{"download":{"uploader":"Original Channel"}}}', encoding="utf-8"
    )
    with auto.edit() as queue:
        queue.configure(auto.Config(buffer_ahead=0))
        item = auto.Selection(job_id="1", caption="", credit=credit or "")
        auto.enqueue(queue, [item], env.jobs.get)
    if credit is None:
        # File lưu từ phiên bản trước khi Selection có trường credit.
        path = auto._path()
        data = auto.storage.read_json(path, {})
        del data["items"][0]["credit"]
        auto.storage.write_json(path, data)
    assert auto.load().items[0].credit == (credit or "")
    env.tick()
    assert env.generate.call_args.kwargs["credit"] == expected
    env.publish.assert_called_once()
    assert "credit" not in env.publish.call_args.kwargs


def test_five_clips_fifo(env):
    env.add(5)
    env.finish(1)
    env.tick()
    assert env.view()[0]["state"] == "waiting_buffer"
    env.publish.assert_not_called()
    env.finish(2)
    env.tick()
    assert env.publish.call_count == 1
    assert env.view()[0]["direct_task_id"] == tasks.history()[0]["task_id"]
    env.advance(1)
    env.finish(3)
    env.tick()
    assert env.publish.call_count == 1 and env.view()[1]["state"] == "waiting_delay"
    env.advance(4)
    env.tick()
    assert env.publish.call_count == 2
    for n in (4, 5):
        env.finish(n)
        env.advance(5)
        env.tick()
        assert env.publish.call_count == n - 1
    env.advance(4)
    env.tick()
    assert env.publish.call_count == 4
    env.advance(1)
    env.tick()
    env.tick()
    assert [c.args[0].parent.parent.name for c in env.publish.call_args_list] == list("12345")
    assert all(r["state"] == "done" for r in env.view())
    assert env.generate.call_args.args == ("Nội dung",)


@pytest.mark.parametrize("action", ["retry", "skip"])
def test_error_stops_fifo(env, action):
    env.add(2, buffer_ahead=0, min_gap_minutes=0)
    env.finish(1)
    env.finish(2)
    env.publish.side_effect = ValueError("sessionid=fake /secret/path")
    env.tick()
    env.tick()
    assert env.publish.call_count == 1
    assert auto.load().paused and env.view()[0]["state"] == "failed"
    assert "secret" not in str(env.view())
    with auto.edit() as q:
        with pytest.raises(auto.Conflict):
            q.resume()
        q.change(q.items[0].item_id, action)
    env.publish.side_effect = None
    env.tick()
    assert env.publish.call_args.args[0].parent.parent.name == ("1" if action == "retry" else "2")


def test_high_risk_edit_and_retry(env, monkeypatch):
    env.finish(1)
    env.add(buffer_ahead=0)
    monkeypatch.setattr(
        auto,
        "assess_tiktok_safety",
        lambda caption, **kw: {
            "level": "safe" if caption == "ok" else "high_risk",
            "warnings": [{"message": "warning"}],
        },
    )
    env.tick()
    head = env.view()[0]
    assert auto.load().paused and head["state"] == "blocked_safety" and head["safety"]["warnings"]
    env.publish.assert_not_called()
    with auto.edit() as q:
        q.change(head["item_id"], "retry", "ok")
    env.tick()
    assert env.publish.call_args.args[1] == "ok"


def test_recovery_requires_decision(env):
    env.finish(1)
    env.add(buffer_ahead=0)
    with auto.edit() as q:
        q.items[0].status = "publishing"
    auto.recover()
    env.tick()
    assert auto.load().paused and env.view()[0]["state"] == "uncertain"
    env.publish.assert_not_called()
    with auto.edit() as q:
        q.change(q.items[0].item_id, "mark-done")
    assert auto.load().last_published_at == auto.now()


@pytest.mark.parametrize("field", ["connected", "bridge_online", "provider"])
def test_no_fallback_to_cookie_or_offline_bridge(env, field):
    env.add(buffer_ahead=0)
    env.finish(1)
    env.session[field] = "autotok" if field == "provider" else False
    env.tick()
    assert auto.load().paused
    env.publish.assert_not_called()


@pytest.mark.parametrize("status", ["failed", "cancelled", "deleted"])
def test_broken_buffer_uses_tail_then_stops_at_failure(env, status):
    env.add(3, buffer_ahead=2)
    env.finish(1)
    env.finish(2)
    if status == "deleted":
        del env.jobs["3"]
    else:
        env.jobs["3"].status = status
    env.tick()
    assert env.view()[0]["state"] == "waiting_delay"
    env.advance(5)
    env.tick()
    env.advance(5)
    env.tick()
    env.tick()
    assert env.publish.call_count == 2 and auto.load().paused
    assert env.view()[2]["state"] == "failed"


def test_shared_lock_and_safe_concurrent_edits(env):
    env.add(2, buffer_ahead=0)
    env.finish(1)
    with web.exclusive(web.web_root(), queue=True):
        env.tick()
    env.publish.assert_not_called()

    def during(*args, **opts):
        opts["on_progress"]("Test", 65)
        assert env.view()[0]["progress"] == 65
        env.tick()
        auto.recover()
        with auto.edit() as q:
            assert q.items[0].status == "publishing"
            with pytest.raises(auto.Conflict):
                q.change(q.items[0].item_id, "delete")
            q.pause("Đang dừng")
        return {"video_id": "fake"}

    env.publish.side_effect = during
    env.tick()
    assert env.publish.call_count == 1 and auto.load().paused and env.view()[0]["state"] == "done"


def test_pause_during_caption_generation(env):
    env.add(buffer_ahead=0)
    env.finish(1)

    def pause(*args, **kwargs):
        with auto.edit() as q:
            q.pause("Dừng")
        return "Test"

    env.generate.side_effect = pause
    env.tick()
    env.publish.assert_not_called()
    assert not tasks.history() and auto.load().paused


def test_local_api(client: TestClient):
    url = BASE + "/queue"
    assert client.get(url, headers={"origin": "https://evil.example"}).status_code == 403
    assert client.post(url, json={"sessionid": "fake"}).status_code == 422
    assert "fake" not in client.post(url, json={"sessionid": "fake"}).text
    job1, job2 = _create_job(client), _create_job(client)
    folder = _finish(client, job2)
    (folder / "clip.vi.dubbed.mp4").write_bytes(b"mp4")
    items = [{"job_id": j["id"]} for j in (job1, job2)]
    assert client.post(url, json={"items": items + [{"job_id": "missing"}]}).status_code == 404
    assert not client.get(url).json()["items"]
    result = client.post(
        url, json={"items": items}, headers={"origin": "http://localhost:5174"}
    ).json()
    a, b = result["items"]
    assert a["state"] == "waiting_render" and b["state"] == "waiting_buffer"
    assert client.post(url, json={"items": [dict(items[0], version=1)]}).status_code == 409
    assert client.patch(BASE + "/config", json={"buffer_ahead": 3}).status_code == 422
    assert (
        client.patch(BASE + "/config", json={"buffer_ahead": 0}).json()["config"]["min_gap_minutes"]
        == 5
    )
    assert client.post(BASE + "/pause").json()["paused"]
    ids = [b["item_id"], a["item_id"]]
    assert (
        client.post(BASE + "/reorder", json={"item_ids": ids}).json()["items"][0]["state"]
        == "ready"
    )
    assert not client.post(BASE + "/resume").json()["paused"]
    with auto.edit() as q:
        q.items[0].status = "publishing"
    assert client.delete(BASE + "/items/" + ids[0]).status_code == 409
    auto.recover()
    assert client.post(BASE + "/items/" + ids[0] + "/mark-done").status_code == 200
    assert client.post(BASE + "/items/" + ids[1] + "/skip").status_code == 200
    assert client.post(BASE + "/clear-finished").json()["items"] == []
    assert client.get(url).json()["last_published_at"]
    assert client.get(url).json()["can_manage"] is True
    assert job_repo().get(job1["id"])


def test_remote_devices_can_view_queue_read_only_while_writes_stay_local(client: TestClient):
    url = BASE + "/queue"
    job = _create_job(client)
    assert client.post(url, json={"items": [{"job_id": job["id"]}]}).status_code == 200

    # Remote device via Cloudflare Tunnel or LAN IP can view queue (can_manage=False)
    tunnel = client.get(url, headers={"host": "demo.trycloudflare.com"})
    assert tunnel.status_code == 200
    assert tunnel.json()["can_manage"] is False
    assert len(tunnel.json()["items"]) == 1

    same_origin = client.get(
        url,
        headers={
            "host": "demo.trycloudflare.com",
            "origin": "https://demo.trycloudflare.com",
        },
    )
    assert same_origin.status_code == 200
    assert same_origin.json()["can_manage"] is False

    lan = client.get(url, headers={"host": "192.168.1.50:5173"})
    assert lan.status_code == 200
    assert lan.json()["can_manage"] is False

    # Cross-origin reads & remote writes remain blocked
    assert (
        client.get(
            url, headers={"host": "demo.trycloudflare.com", "origin": "https://evil.example"}
        ).status_code
        == 403
    )
    assert (
        client.post(BASE + "/pause", headers={"host": "demo.trycloudflare.com"}).status_code == 403
    )


@pytest.mark.parametrize("selected", [None, 1])
def test_queued_version_after_rerender(env, selected):
    env.finish(1)
    job = env.jobs["1"]
    with auto.edit() as q:
        q.configure(auto.Config(buffer_ahead=0))
        auto.enqueue(q, [auto.Selection(job_id="1", version=selected)], env.jobs.get)
    root = Path(job.output_dir).parent
    archive = root / "versions" / "v1"
    archive.mkdir(parents=True)
    (archive / "output_dir.txt").write_text("output")
    for folder, channel in ((archive, "Old Channel"), (root, "Latest Channel")):
        (folder / "job_config.json").write_text(
            '{"source":{"download":{"uploader":"' + channel + '"}}}'
        )
    (root / "versions" / "versions.json").write_text(
        '[{"version":1,"status":"done"},{"version":2,"status":"queued"}]'
    )
    job.output_dir = str(root / "output_new")
    Path(job.output_dir).mkdir()
    job.status = "running"
    env.tick()
    if selected is None:
        env.publish.assert_not_called()
        env.finish(1)
        env.tick()
    assert env.publish.call_count == 1
    assert env.publish.call_args.args[0].parent.name == ("output" if selected else "output_new")
    assert env.view()[0]["version"] == (selected or 2)
    assert env.generate.call_args.kwargs["credit"] == (
        "Old Channel" if selected else "Latest Channel"
    )


def test_moved_head_is_not_published(env):
    env.add(2, buffer_ahead=0)
    env.finish(1)
    env.finish(2)

    def reorder(*args, **kwargs):
        with auto.edit() as q:
            q.reorder([i.item_id for i in reversed(q.items)])
        return "Caption 1"

    env.generate.side_effect = reorder
    env.tick()
    env.publish.assert_not_called()
    assert not tasks.history()
    assert env.view()[0]["job_id"] == "2"


def test_skipped_buffer_and_explicit_pause(env):
    env.add(3)
    env.finish(1)
    with auto.edit() as q:
        q.change(q.items[1].item_id, "skip")
    env.tick()
    assert env.view()[0]["wait_reason"] == "Chờ clip #3 render xong"
    env.finish(3)
    env.publish.side_effect = ValueError("invalid")
    env.tick()
    with auto.edit() as q:
        q.pause("Đang dừng")
        q.change(q.items[0].item_id, "retry")
    env.tick()
    assert env.publish.call_count == 1 and auto.load().paused


def test_tail_delay_uses_later_render_time(env):
    env.add(2, tail_delay_minutes=7)
    with auto.edit() as q:
        q.last_published_at = auto.now()
        q.change(q.items[1].item_id, "skip")
    env.advance(4)
    env.finish(1)
    env.advance(6)
    env.tick()
    env.publish.assert_not_called()
    env.advance(1)
    env.tick()
    env.publish.assert_called_once()


def test_direct_error_diagnostic_is_redacted(env, capsys):
    from pipeline.infrastructure.tiktok_diagnostics import BridgeError, DirectUploadError

    env.add(buffer_ahead=0)
    env.finish(1)
    env.publish.side_effect = DirectUploadError(
        BridgeError("PublishError", "sessionid=secret-value", http_status=429, status_code=123)
    )
    env.tick()
    diagnostic = env.view()[0]["diagnostic"]
    assert diagnostic["http_status"] == 429 and diagnostic["tiktok_code"] == 123
    assert "secret-value" not in str(env.view()) + capsys.readouterr().out
    assert auto.load().paused


@pytest.mark.parametrize("case", ["missing", "mojibake"])
def test_invalid_video_or_caption(env, case):
    env.add(buffer_ahead=0)
    env.finish(1)
    if case == "missing":
        (Path(env.jobs["1"].output_dir) / "clip.vi.dubbed.mp4").unlink()
    else:
        env.generate.return_value = "Pháº§n 1"
    env.tick()
    assert auto.load().paused and env.view()[0]["state"] == "failed"
    env.publish.assert_not_called()
