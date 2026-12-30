"""Cross-thread and cross-process GPU advisory lock (auto-released on exit/termination)."""

import os
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

_INPROC_REGISTRY_LOCK = threading.Lock()
_INPROC_GPU_LOCKS: dict[str, threading.Lock] = {}


def _inproc_gpu_lock(index: str) -> threading.Lock:
    with _INPROC_REGISTRY_LOCK:
        lock = _INPROC_GPU_LOCKS.get(index)
        if lock is None:
            lock = threading.Lock()
            _INPROC_GPU_LOCKS[index] = lock
        return lock


@contextmanager
def gpu_slot(device="cuda"):
    if not str(device).startswith("cuda"):
        yield
        return
    index = str(device).partition(":")[2] or "0"
    root = Path(os.getenv("STORAGE_DIR") or tempfile.gettempdir())
    root.mkdir(exist_ok=True, parents=True)
    with _inproc_gpu_lock(index), (root / f".vietdub-gpu-{index}.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.25)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX)
        yield
