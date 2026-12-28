"""Đường dẫn dữ liệu, ghi JSON nguyên tử và khóa dùng chung cho TikTok Web."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

BUSY = "Đang xử lý một yêu cầu TikTok. Vui lòng chờ hoàn tất."
_LOCK = threading.Lock()
_QUEUE = threading.Lock()
_AUTO_LOCKS = {"state": threading.Lock(), "runner": threading.Lock()}


class WebBusyError(RuntimeError):
    """Một yêu cầu khác đang sử dụng tài khoản."""


def web_root(storage_dir: Path | None = None) -> Path:
    return (storage_dir or Path(os.environ.get("STORAGE_DIR", "storage"))) / "tiktok_web"


def storage_root(storage_dir: Path | None = None) -> Path:
    return (storage_dir or Path(os.environ.get("STORAGE_DIR", "storage"))).resolve()


def now() -> str:
    return datetime.now(UTC).isoformat()


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        raise ValueError("Không đọc được dữ liệu TikTok trong thư mục lưu trữ.") from None


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(json.dumps(data, ensure_ascii=False).encode())
            stream.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


@contextmanager
def exclusive(
    root: Path, *, queue: bool = False, auto: Literal["state", "runner"] | None = None
) -> Iterator[None]:
    """Tách khóa ghi JSON ngắn hạn khỏi khóa giữ suốt lượt đăng."""
    lock = _QUEUE if queue else _LOCK
    filename = ".queue.lock" if queue else ".lock"
    if auto:
        lock = _AUTO_LOCKS[auto]
        filename = f".auto-{auto}.lock"
    blocking = auto == "state"
    if not lock.acquire(blocking=blocking):
        raise WebBusyError(BUSY)
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (root / filename).open("ab") as stream:
            if sys.platform == "linux":
                import fcntl

                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
                except BlockingIOError:
                    raise WebBusyError(BUSY) from None
            yield
    finally:
        lock.release()
