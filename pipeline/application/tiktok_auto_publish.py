"""Hàng đợi FIFO đăng TikTok qua Chrome. Mỗi lần tick chỉ xét một đầu hàng."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pipeline.application import tiktok_direct_tasks as tasks
from pipeline.application.job_versioning import (
    get_active_version_number,
    list_job_versions,
    resolve_version_paths,
)
from pipeline.application.tiktok_caption_text import caption_text, job_credit
from pipeline.infrastructure import tiktok_web_storage as storage
from pipeline.infrastructure import tiktok_web_uploader as web
from pipeline.infrastructure.tiktok_publisher import generate_tiktok_caption
from pipeline.infrastructure.tiktok_safety import assess_tiktok_safety

FINISHED = {"done", "skipped"}
BLOCKED = {"failed", "blocked_safety", "uncertain"}
UNCERTAIN = "Chưa rõ bài đã lên kênh chưa. Kiểm tra kênh trước khi thử lại."
JobLookup = Callable[[str], Any]


def now() -> datetime:
    return datetime.now(UTC)


class Conflict(Exception):
    """Thao tác không hợp lệ với trạng thái hiện tại."""


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Config(Model):
    buffer_ahead: Literal[0, 1, 2] = 1
    min_gap_minutes: int = Field(5, ge=0, le=525600)
    tail_delay_minutes: int = Field(5, ge=0, le=525600)
    pause_on_high_risk: bool = True


class Options(Model):
    visibility: Literal["public", "private"] = "public"
    ai_label: bool = False
    allow_comment: bool = True
    allow_duet: bool = True
    allow_stitch: bool = True
    convert_vertical: bool = True


class Selection(Options):
    job_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    version: int | None = Field(None, ge=1)
    filename: str | None = None
    caption: str = Field("", max_length=2200)
    credit: str = Field("", max_length=255)

    @field_validator("filename")
    @classmethod
    def check_filename(cls, name: str | None) -> str | None:
        if name is not None and (
            not name.endswith(".dubbed.mp4") or any(c in name for c in "/\\:\x00")
        ):
            raise ValueError("Tên video không hợp lệ.")
        return name


class Item(Selection):
    item_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    status: Literal[
        "pending", "publishing", "done", "skipped", "failed", "blocked_safety", "uncertain"
    ] = "pending"
    direct_task_id: str | None = None
    video_id: str | None = None
    error: str | None = None
    safety: dict | None = None
    diagnostic: dict | None = None


class Queue(Model):
    config: Config = Field(default_factory=Config)
    paused: bool = False
    manual_pause: bool = False
    pause_reason: str | None = None
    last_published_at: datetime | None = None
    items: list[Item] = Field(default_factory=list)

    def open_items(self) -> list[Item]:
        return [i for i in self.items if i.status not in FINISHED]

    def pause(self, reason: str) -> None:
        self.manual_pause = True
        self.paused, self.pause_reason = True, reason

    def resume(self) -> None:
        if any(i.status in BLOCKED for i in self.items):
            raise Conflict("Hãy xử lý mục đang bị chặn trước khi tiếp tục.")
        self.paused, self.manual_pause, self.pause_reason = False, False, None

    def stop(self, item: Item, reason: str, status: str = "failed") -> None:
        item.status, item.error = status, reason
        self.paused, self.pause_reason = True, reason

    def configure(self, patch: Config) -> None:
        self.config = self.config.model_copy(update=patch.model_dump(exclude_unset=True))

    def reorder(self, ids: list[str]) -> None:
        movable = {i.item_id: i for i in self.items if i.status == "pending"}
        if len(ids) != len(movable) or set(ids) != set(movable):
            raise Conflict("Thứ tự phải chứa đúng các mục đang chờ, mỗi mục một lần.")
        order = iter(ids)
        self.items = [movable[next(order)] if i.status == "pending" else i for i in self.items]

    def change(self, item_id: str, action: str, caption: str | None = None) -> None:
        item = next((i for i in self.items if i.item_id == item_id), None)
        if not item:
            raise LookupError
        if item.status == "publishing":
            raise Conflict("Không thể thay đổi mục đang đăng.")
        blocked = item.status in BLOCKED
        auto_resume = blocked and not self.manual_pause
        if action == "delete":
            self.items.remove(item)
        elif action == "skip" and item.status not in FINISHED:
            item.status, item.error = "skipped", None
        elif action == "mark-done" and item.status == "uncertain":
            item.status, item.error = "done", None
            self.last_published_at = now()
        elif action == "retry" and blocked:
            if caption is not None:
                item.caption = caption
            item.status = "pending"
            item.error = item.diagnostic = item.safety = item.direct_task_id = None
        else:
            raise Conflict("Thao tác không phù hợp với trạng thái hiện tại.")
        if auto_resume and not any(i.status in BLOCKED for i in self.items):
            self.resume()
        elif blocked and self.manual_pause:
            self.pause_reason = "Bạn đã tạm dừng hàng đợi."


def _path() -> Path:
    return storage.web_root() / "auto_publish_queue.json"


def load() -> Queue:
    try:
        return Queue.model_validate(storage.read_json(_path(), {}))
    except ValueError:
        raise ValueError("Không đọc được dữ liệu hàng đợi tự đăng.") from None


@contextmanager
def edit() -> Iterator[Queue]:
    with storage.exclusive(storage.web_root(), auto="state"):
        queue = load()
        yield queue
        storage.write_json(_path(), queue.model_dump(mode="json"))


@dataclass(frozen=True)
class Render:
    status: str
    name: str = ""
    version: int | None = None
    video: Path | None = None
    finished: datetime | None = None
    config_root: Path | None = None
    error: str | None = None


def resolve(item: Selection, get_job: JobLookup) -> Render:
    job = get_job(item.job_id)
    if not job:
        return Render("deleted", error="Tác vụ đã bị xóa.")
    name = Path(job.filename.replace("\\", "/")).name
    output = Path(job.output_dir)
    root = output.parent
    try:
        active = get_active_version_number(root)
        version, config_root, folder, _ = resolve_version_paths(root, output, item.version)
        status = str(job.status)
        if version != active:
            versions = list_job_versions(
                root,
                output,
                job_id=job.id,
                filename=name,
                active_status=status,
                active_created_at=job.created_at,
            )
            status = next((v["status"] for v in versions if v["version"] == version), "failed")
        if status in ("queued", "running"):
            return Render(status, name, version)
        if status != "done":
            return Render(status, name, version, error="Tác vụ render thất bại hoặc đã bị hủy.")
        videos = [
            f
            for f in folder.glob("*.dubbed.mp4")
            if (not item.filename or f.name == item.filename)
            and not f.is_symlink()
            and f.is_file()
            and f.stat().st_size > 0
        ]
        if len(videos) != 1:
            return Render(
                status, name, version, error="Hãy chọn đúng một video .dubbed.mp4 hợp lệ."
            )
        video = videos[0]
        finished = (
            job.updated_at
            if version == active
            else datetime.fromtimestamp(video.stat().st_mtime, UTC)
        )
        if finished.tzinfo is None:
            finished = finished.replace(tzinfo=UTC)
        return Render(status, name, version, video, finished, config_root)
    except (OSError, ValueError):
        return Render("failed", name, error="Không đọc được phiên bản video đã chọn.")


def enqueue(queue: Queue, items: list[Selection], get_job: JobLookup) -> None:
    seen = {(i.job_id, i.version or resolve(i, get_job).version) for i in queue.open_items()}
    for selection in items:
        job = resolve(selection, get_job)
        if job.status == "deleted":
            raise LookupError
        if job.status not in ("queued", "running", "done"):
            raise Conflict("Chỉ thêm được tác vụ đang chờ, đang chạy hoặc đã hoàn tất.")
        key = (selection.job_id, job.version)
        if key in seen:
            raise Conflict("Phiên bản video này đã có trong hàng đợi.")
        seen.add(key)
        queue.items.append(Item(**selection.model_dump()))


@dataclass(frozen=True)
class Decision:
    state: str
    reason: str = ""
    ready_at: datetime | None = None


def _current_decision(queue: Queue, get_job: JobLookup) -> tuple[Render, Decision]:
    candidates = queue.open_items()[: queue.config.buffer_ahead + 1]
    renders = {i.item_id: resolve(i, get_job) for i in candidates}
    return renders[candidates[0].item_id], decide(queue, renders, now())


def decide(queue: Queue, renders: dict[str, Render], at: datetime) -> Decision:
    pending = queue.open_items()
    head = pending[0]
    current = renders[head.item_id]
    if current.error:
        return Decision("failed", current.error)
    if not current.finished:
        return Decision("waiting_render", "Chờ render xong")
    ahead = queue.config.buffer_ahead
    last = queue.last_published_at
    ready_at = at
    if ahead:
        target = pending[ahead] if len(pending) > ahead else None
        if target and not renders[target.item_id].error:
            if renders[target.item_id].status != "done":
                index = queue.items.index(target) + 1
                return Decision("waiting_buffer", f"Chờ clip #{index} render xong")
        else:
            ready_at = max(current.finished, last or current.finished) + timedelta(
                minutes=queue.config.tail_delay_minutes
            )
    if last:
        ready_at = max(ready_at, last + timedelta(minutes=queue.config.min_gap_minutes))
    if at < ready_at:
        return Decision("waiting_delay", "Chờ đến giờ đăng", ready_at)
    return Decision("ready", "Sẵn sàng đăng")


def view(queue: Queue, get_job: JobLookup) -> dict:
    renders = {i.item_id: resolve(i, get_job) for i in queue.items}
    pending = queue.open_items()
    active = pending[0] if pending else None
    progress = {}
    if active and active.status == "publishing":
        progress = next((r for r in tasks.history() if r["task_id"] == active.direct_task_id), {})
    result = queue.model_dump(mode="json", exclude={"manual_pause"})
    for item, row in zip(queue.items, result["items"], strict=True):
        job = renders[item.item_id]
        decision = Decision(item.status, item.error or "")
        if item.status == "pending":
            if item == active:
                decision = decide(queue, renders, now())
            elif job.status in ("queued", "running"):
                decision = Decision("waiting_render", "Chờ render xong")
            else:
                decision = Decision("waiting_buffer", "Chờ clip trước hoàn tất")
        row.update(
            state=decision.state,
            wait_reason=decision.reason,
            ready_at=decision.ready_at,
            job_filename=job.name,
            job_status=job.status,
            resolved_version=job.version,
            progress=progress.get("progress", 5) if item.status == "publishing" else None,
        )
    return result


def recover() -> None:
    """Chỉ phục hồi khi không có tiến trình nào còn giữ lượt đăng."""
    try:
        with storage.exclusive(storage.web_root(), auto="runner"):
            if not _path().is_file():
                return
            with edit() as queue:
                for item in queue.items:
                    if item.status == "publishing":
                        queue.stop(item, UNCERTAIN, "uncertain")
    except storage.WebBusyError:
        return


def _fail(item_id: str, reason: str) -> None:
    with edit() as queue:
        pending = queue.open_items()
        if pending and pending[0].item_id == item_id:
            queue.stop(pending[0], reason)


def _finish(item_id: str, result: dict) -> None:
    with edit() as queue:
        item = next(i for i in queue.items if i.item_id == item_id)
        if result["status"] == "done":
            item.status = "done"
            item.video_id = result.get("video_id")
            queue.last_published_at = now()
            return
        # DirectUploadError đã lọc thông tin nhạy cảm. Không chuyển tiếp lỗi thô.
        diagnostic = result.get("diagnostic")
        if diagnostic:
            item.diagnostic = diagnostic
            message = result["error"]
        elif result.get("error") == web.UNCERTAIN:
            message = UNCERTAIN
        else:
            message = "Không đăng được video. Kiểm tra tệp, phiên Chrome và kết nối."
        queue.stop(item, message)


def _publish(snapshot: Queue, item: Item, render: Render, get_job: JobLookup) -> None:
    if not render.video or not render.version:
        return
    session = web.get_web_session_status()
    if not session["bridge_online"]:
        _fail(item.item_id, web.BRIDGE_OFFLINE)
        return
    if not session["connected"] or session["provider"] != "host_chrome" or not session["available"]:
        _fail(item.item_id, web.NO_SESSION_CHROME)
        return

    video = render.video
    prefix = video.with_name(video.name.removesuffix(".dubbed.mp4"))
    transcript = caption_text(prefix, job_dir=video.parent.parent)
    caption = item.caption.strip() or generate_tiktok_caption(
        transcript,
        fallback_title=prefix.stem,
        credit=item.credit.strip() or job_credit(render.config_root or video.parent.parent),
    )
    caption = caption.strip()[:2200]
    if not caption or web.detect_mojibake(caption):
        _fail(item.item_id, web.MOJIBAKE_ERR if caption else "Không tạo được mô tả video.")
        return
    safety = assess_tiktok_safety(caption=caption, title=prefix.stem, transcript=transcript)
    if snapshot.config.pause_on_high_risk and safety["level"] == "high_risk":
        with edit() as queue:
            if queue == snapshot:
                head = queue.open_items()[0]
                head.caption, head.safety = caption, safety
                queue.stop(head, "Cần duyệt lại mô tả có rủi ro cao.", "blocked_safety")
        return

    def reserve(task_id: str) -> None:
        # Kiểm tra lại sau khi tạo caption. Có thể đã tạm dừng, đổi thứ tự hoặc render lại.
        with edit() as queue:
            if queue != snapshot:
                raise storage.WebBusyError
            current, decision = _current_decision(queue, get_job)
            if current != render or decision.state != "ready":
                raise storage.WebBusyError
            head = queue.open_items()[0]
            head.version, head.filename = render.version, video.name
            head.caption, head.safety = caption, safety
            head.status, head.direct_task_id = "publishing", task_id

    _, run = tasks.prepare(
        item.job_id,
        render.version,
        video,
        lambda: caption,
        item.model_dump(include=set(Options.model_fields)),
        expected_session=session["updated_at"],
        on_reserved=reserve,
    )
    _finish(item.item_id, run())


def _tick(get_job: JobLookup) -> None:
    queue = load()
    pending = queue.open_items()
    if queue.paused or not pending or pending[0].status != "pending":
        return
    item = pending[0]
    try:
        render, decision = _current_decision(queue, get_job)
        if decision.state == "failed":
            _fail(item.item_id, decision.reason)
        elif decision.state == "ready":
            _publish(queue, item, render, get_job)
    except storage.WebBusyError:
        # Đăng thủ công đang giữ khóa hoặc hàng đợi vừa thay đổi.
        return
    except Exception:
        _fail(item.item_id, "Lỗi xử lý lượt đăng. Kiểm tra video, mô tả và phiên Chrome.")


def tick(get_job: JobLookup) -> None:
    if not _path().is_file():
        return
    try:
        with storage.exclusive(storage.web_root(), auto="runner"):
            _tick(get_job)
    except storage.WebBusyError:
        return
