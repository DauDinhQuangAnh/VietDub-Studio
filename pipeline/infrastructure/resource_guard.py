"""Cross-process and in-process resource guards for bounded parallel execution.

Prevents CPU/RAM overload when running background media preparation (UVR MDX-Net,
9:16 video encoding) alongside speech synthesis and concurrent Celery workers.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

DEFAULT_CPU_HEAVY_SLOTS = 2
DEFAULT_UVR_CPU_THREADS = 4
DEFAULT_FFMPEG_ENCODE_THREADS = 4
_LOCK_POLL_INTERVAL_SEC = 0.15

_REGISTRY_LOCK = threading.Lock()
_INPROC_LOCKS: dict[str, threading.Lock] = {}
_NVENC_LOCK = threading.Lock()
_NVENC_AVAILABLE: bool | None = None


def nvenc_enabled_by_env() -> bool:
    raw = os.environ.get("VIETDUB_USE_NVENC", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def nvenc_available() -> bool:
    """Probe once per process whether FFmpeg `h264_nvenc` works on the host GPU."""
    global _NVENC_AVAILABLE
    if not nvenc_enabled_by_env():
        return False
    if _NVENC_AVAILABLE is not None:
        return _NVENC_AVAILABLE
    with _NVENC_LOCK:
        if _NVENC_AVAILABLE is not None:
            return _NVENC_AVAILABLE
        try:
            res = subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=0.1:size=320x240:rate=10",
                    "-frames:v",
                    "1",
                    "-c:v",
                    "h264_nvenc",
                    "-preset",
                    "p4",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            _NVENC_AVAILABLE = res.returncode == 0
        except (OSError, subprocess.SubprocessError):
            _NVENC_AVAILABLE = False
        return _NVENC_AVAILABLE


def reset_nvenc_cache() -> None:
    """Reset cached NVENC probe (used in unit tests)."""
    global _NVENC_AVAILABLE
    with _NVENC_LOCK:
        _NVENC_AVAILABLE = None


def video_encode_args(
    *,
    crf: int = 23,
    cpu_preset: str = "veryfast",
    threads: int | None = None,
    use_nvenc: bool = False,
) -> list[str]:
    """Build FFmpeg H.264 encoder flags for either NVIDIA NVENC or bounded CPU libx264."""
    if use_nvenc:
        nvenc_preset = {"superfast": "p3", "veryfast": "p4", "faster": "p5"}.get(cpu_preset, "p4")
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            nvenc_preset,
            "-rc",
            "vbr",
            "-cq",
            str(crf),
            "-b:v",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    encode_threads = max(1, int(threads if threads is not None else ffmpeg_encode_threads()))
    return [
        "-c:v",
        "libx264",
        "-threads",
        str(encode_threads),
        "-preset",
        cpu_preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
    ]


def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int = 16) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, min(maximum, int(raw)))
    except ValueError:
        return default


def parallel_prep_enabled() -> bool:
    raw = os.environ.get("VIETDUB_PARALLEL_PREP", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def cpu_heavy_slot_limit() -> int:
    return _env_int("VIETDUB_CPU_HEAVY_SLOTS", DEFAULT_CPU_HEAVY_SLOTS, minimum=1, maximum=8)


def uvr_cpu_threads() -> int:
    return _env_int("UVR_CPU_THREADS", DEFAULT_UVR_CPU_THREADS, minimum=1, maximum=16)


def ffmpeg_encode_threads() -> int:
    return _env_int("FFMPEG_ENCODE_THREADS", DEFAULT_FFMPEG_ENCODE_THREADS, minimum=1, maximum=16)


def _inproc_lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _REGISTRY_LOCK:
        lock = _INPROC_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _INPROC_LOCKS[key] = lock
        return lock


def _try_os_lock(stream) -> bool:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _release_os_lock(stream) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_UN)
    except OSError:
        pass


@contextmanager
def cpu_heavy_slot(
    max_slots: int | None = None,
    *,
    cancel_check: Callable[[], bool] | None = None,
    lock_dir: Path | None = None,
) -> Iterator[int]:
    """Acquire one of `max_slots` machine-wide CPU-heavy execution slots.

    Safe across both threads inside one process and separate OS processes (Celery workers).
    Automatically released on process exit/termination by OS advisory locks.
    """
    slots = max(1, int(max_slots if max_slots is not None else cpu_heavy_slot_limit()))
    root = Path(lock_dir or os.getenv("STORAGE_DIR") or tempfile.gettempdir())
    root.mkdir(parents=True, exist_ok=True)

    acquired_slot = -1
    acquired_lock: threading.Lock | None = None
    acquired_stream = None

    while acquired_stream is None:
        if cancel_check is not None and cancel_check():
            raise RuntimeError("Tác vụ đã bị hủy khi đang chờ tài nguyên CPU.")
        for idx in range(slots):
            lock_path = root / f".vietdub-cpu-{idx}.lock"
            inproc = _inproc_lock_for(lock_path)
            if not inproc.acquire(blocking=False):
                continue
            stream = None
            try:
                stream = lock_path.open("a+b")
                if _try_os_lock(stream):
                    acquired_slot = idx
                    acquired_lock = inproc
                    acquired_stream = stream
                    break
                stream.close()
                inproc.release()
            except Exception:
                if stream is not None:
                    stream.close()
                inproc.release()
                raise
        if acquired_stream is None:
            time.sleep(_LOCK_POLL_INTERVAL_SEC)

    try:
        yield acquired_slot
    finally:
        if acquired_stream is not None:
            _release_os_lock(acquired_stream)
            acquired_stream.close()
        if acquired_lock is not None:
            acquired_lock.release()


def run_cancellable_subprocess(
    cmd: list[str],
    *,
    cancel_check: Callable[[], bool] | None = None,
    cwd: str | Path | None = None,
    poll_interval: float = 0.25,
    cancel_message: str = "Tác vụ đã bị hủy trong quá trình xử lý media.",
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess while polling `cancel_check` so cancelled jobs terminate FFmpeg quickly."""
    if cancel_check is None:
        return subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=cwd)

    if cancel_check():
        raise RuntimeError(cancel_message)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
    )
    try:
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=poll_interval)
                break
            except subprocess.TimeoutExpired:
                if cancel_check():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3.0)
                    raise RuntimeError(cancel_message) from None
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        raise

    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, output=stdout, stderr=stderr)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
