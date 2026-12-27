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
from typing import Any

BUSY = "Đang xử lý một yêu cầu TikTok. Vui lòng chờ hoàn tất."
_LOCK = threading.Lock()
_QUEUE = threading.Lock()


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
def exclusive(root: Path, *, queue: bool = False) -> Iterator[None]:
    """Một tài khoản dùng chung. Linux khóa thêm file giữa các process."""
    lock = _QUEUE if queue else _LOCK
    if not lock.acquire(blocking=False):
        raise WebBusyError(BUSY)
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (root / (".queue.lock" if queue else ".lock")).open("ab") as stream:
            if sys.platform == "linux":
                import fcntl

                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise WebBusyError(BUSY) from None
            yield
    finally:
        lock.release()
