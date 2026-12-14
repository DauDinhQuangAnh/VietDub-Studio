"""OS advisory lock released on process exit, including forced Celery termination."""

import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def gpu_slot(device="cuda"):
    if not str(device).startswith("cuda"):
        yield
        return
    index = str(device).partition(":")[2] or "0"
    root = Path(os.getenv("STORAGE_DIR") or tempfile.gettempdir())
    root.mkdir(exist_ok=True, parents=True)
    with (root / f".vietdub-gpu-{index}.lock").open("a+b") as stream:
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
