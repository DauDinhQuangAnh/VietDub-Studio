"""Bounded background media preparation lane (UVR MDX-Net -> 9:16 vertical base).

Runs independent source-only media tasks in a single sequential background thread
alongside the main Speech/AI lane (Whisper GPU -> Gemini Translate -> Pronunciation -> TTS):
  1. UVR MDX-Net original instrumental separation (if `preserve_original_music=True`)
  2. 9:16 vertical base pre-render (`vertical_base.mp4`, if landscape and `not burn_subtitles`)

Because step 2 runs strictly AFTER step 1 inside the same single-worker executor and both
steps honor `cpu_heavy_slot()`, a single job never runs UVR and libx264 simultaneously.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from pipeline.application.stage_cache import StageCache, key
from pipeline.infrastructure.audio_timing import probe_video_dimensions
from pipeline.infrastructure.resource_guard import (
    cpu_heavy_slot,
    ffmpeg_encode_threads,
    parallel_prep_enabled,
)
from pipeline.infrastructure.tiktok_publisher import convert_to_vertical_9x16
from pipeline.infrastructure.vocal_separator import extract_original_instrumental

INSTRUMENTAL_CACHE_NAME = "original_instrumental.wav"
VERTICAL_BASE_CACHE_NAME = "vertical_base.mp4"


def instrumental_cache_key(source_key: str | None) -> str:
    return key("mdx-v1", source_key)


def vertical_base_cache_key(source_key: str | None) -> str:
    return key("vertical-base-v1", source_key)


class MediaPrepHandle:
    """Context manager coordinating bounded parallel source media preparation."""

    def __init__(
        self,
        source_video: Path,
        work_dir: Path,
        *,
        stage_cache: StageCache | None = None,
        preserve_original_music: bool = False,
        prebuild_vertical_base: bool = False,
        cancel_check: Callable[[], bool] | None = None,
        log_fn: Callable[[str, str, str], None] | None = None,
        enabled: bool | None = None,
        extract_instrumental_fn: Callable[..., Path] = extract_original_instrumental,
        convert_vertical_fn: Callable[..., Path] = convert_to_vertical_9x16,
        probe_dimensions_fn: Callable[[Path], tuple[int, int] | None] = probe_video_dimensions,
    ) -> None:
        self.source_video = Path(source_video)
        self.work_dir = Path(work_dir)
        self.stage_cache = stage_cache
        self.preserve_original_music = bool(preserve_original_music)
        self.prebuild_vertical_base = bool(prebuild_vertical_base)
        self._cancel_check = cancel_check
        self._log_fn = log_fn
        self.enabled = parallel_prep_enabled() if enabled is None else bool(enabled)
        self._extract_instrumental = extract_instrumental_fn
        self._convert_vertical = convert_vertical_fn
        self._probe_dimensions = probe_dimensions_fn

        self._stop_event = threading.Event()
        self._instrumental_ready = threading.Event()
        self._vertical_ready = threading.Event()
        self._instrumental_path: Path | None = None
        self._instrumental_error: BaseException | None = None
        self._vertical_path: Path | None = None
        self._vertical_error: BaseException | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._future: Future | None = None
        self.started_background = False

    def _is_stopped(self) -> bool:
        return self._stop_event.is_set() or bool(
            self._cancel_check is not None and self._cancel_check()
        )

    def _log(self, stage: str, message: str, level: str = "info") -> None:
        if self._log_fn is not None:
            self._log_fn(stage, message, level)
        else:
            print(f"[{stage}] {message}")

    def __enter__(self) -> MediaPrepHandle:
        if not self.enabled or (
            not self.preserve_original_music and not self.prebuild_vertical_base
        ):
            self._instrumental_ready.set()
            self._vertical_ready.set()
            return self

        source_key = self.stage_cache.source if self.stage_cache else None
        need_instrumental = self.preserve_original_music
        need_vertical = self.prebuild_vertical_base

        if need_instrumental and self.stage_cache is not None:
            inst_key = instrumental_cache_key(source_key)
            if self.stage_cache.load("instrumental.json", inst_key, INSTRUMENTAL_CACHE_NAME):
                self._instrumental_path = self.stage_cache.path(INSTRUMENTAL_CACHE_NAME, inst_key)
                self._instrumental_ready.set()
                need_instrumental = False

        if need_vertical and self.stage_cache is not None:
            vert_key = vertical_base_cache_key(source_key)
            if self.stage_cache.load("vertical_base.json", vert_key, VERTICAL_BASE_CACHE_NAME):
                self._vertical_path = self.stage_cache.path(VERTICAL_BASE_CACHE_NAME, vert_key)
                self._vertical_ready.set()
                need_vertical = False

        if not need_instrumental and not need_vertical:
            self._instrumental_ready.set()
            self._vertical_ready.set()
            return self

        if not need_instrumental:
            self._instrumental_ready.set()
        if not need_vertical:
            self._vertical_ready.set()

        self.started_background = True
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vietdub-prep")
        self._future = self._executor.submit(
            self._run_prep, need_instrumental, need_vertical, source_key
        )
        return self

    def _run_prep(
        self, need_instrumental: bool, need_vertical: bool, source_key: str | None
    ) -> None:
        prep_dir = self.work_dir / "_prep"
        prep_dir.mkdir(parents=True, exist_ok=True)

        if need_instrumental:
            try:
                if self._is_stopped():
                    raise RuntimeError("Tác vụ đã bị hủy khi đang chuẩn bị tách nhạc nền.")
                started = time.monotonic()
                self._log(
                    "bgm",
                    "Chạy song song tách nhạc nền gốc AI (UVR MDX-Net) trên luồng nền...",
                    "info",
                )
                out_wav = self._extract_instrumental(
                    self.source_video,
                    prep_dir / INSTRUMENTAL_CACHE_NAME,
                    cancel_check=self._is_stopped,
                )
                if self.stage_cache is not None:
                    inst_key = instrumental_cache_key(source_key)
                    self.stage_cache.save(
                        "instrumental.json", inst_key, True, INSTRUMENTAL_CACHE_NAME, out_wav
                    )
                    cached_wav = self.stage_cache.path(INSTRUMENTAL_CACHE_NAME, inst_key)
                    if cached_wav.is_file():
                        out_wav = cached_wav
                self._instrumental_path = out_wav
                elapsed = time.monotonic() - started
                self._log(
                    "bgm",
                    f"Luồng nền đã tách xong nhạc nền gốc AI trong {elapsed:.1f}s.",
                    "success",
                )
            except BaseException as exc:
                self._instrumental_error = exc
                if not self._is_stopped():
                    self._log(
                        "bgm",
                        f"Luồng nền tách nhạc nền gốc gặp lỗi ({exc}); sẽ thử lại ở bước trộn âm.",
                        "warn",
                    )
            finally:
                self._instrumental_ready.set()

        if need_vertical:
            try:
                if self._is_stopped():
                    raise RuntimeError("Tác vụ đã bị hủy khi đang dựng khung dọc 9:16.")
                started = time.monotonic()
                self._log(
                    "bgm",
                    "Chạy song song dựng sẵn khung dọc 9:16 trên luồng nền (không phụ đề)...",
                    "info",
                )
                out_mp4 = prep_dir / VERTICAL_BASE_CACHE_NAME
                with cpu_heavy_slot(cancel_check=self._is_stopped):
                    self._convert_vertical(
                        self.source_video,
                        out_mp4,
                        threads=ffmpeg_encode_threads(),
                        cancel_check=self._is_stopped,
                    )
                if not out_mp4.is_file() or not self._probe_dimensions(out_mp4):
                    raise RuntimeError("Khung dọc 9:16 dựng sẵn không hợp lệ.")
                if self.stage_cache is not None:
                    vert_key = vertical_base_cache_key(source_key)
                    self.stage_cache.save(
                        "vertical_base.json", vert_key, True, VERTICAL_BASE_CACHE_NAME, out_mp4
                    )
                    cached_mp4 = self.stage_cache.path(VERTICAL_BASE_CACHE_NAME, vert_key)
                    if cached_mp4.is_file():
                        out_mp4 = cached_mp4
                self._vertical_path = out_mp4
                elapsed = time.monotonic() - started
                self._log(
                    "bgm",
                    f"Luồng nền đã dựng xong khung dọc 9:16 trong {elapsed:.1f}s.",
                    "success",
                )
            except BaseException as exc:
                self._vertical_error = exc
                if not self._is_stopped():
                    self._log(
                        "bgm",
                        f"Luồng nền dựng khung dọc 9:16 gặp lỗi ({exc}); sẽ dựng lại ở bước xuất.",
                        "warn",
                    )
            finally:
                self._vertical_ready.set()

    def _wait_event(self, event: threading.Event) -> None:
        while not event.wait(timeout=0.2):
            if self._cancel_check is not None and self._cancel_check():
                self._stop_event.set()
                raise RuntimeError("Tác vụ đã bị hủy trong lúc chờ luồng nền.")

    def wait_instrumental(self) -> Path | None:
        """Wait for background UVR instrumental if enabled; returns `None` to fall back."""
        if not self.preserve_original_music:
            return None
        self._wait_event(self._instrumental_ready)
        if self._instrumental_error is not None:
            if self._cancel_check is not None and self._cancel_check():
                raise RuntimeError("Tác vụ đã bị hủy trong lúc tách nhạc nền gốc.")
            return None
        return self._instrumental_path

    def wait_vertical_base(self) -> Path | None:
        """Wait for background 9:16 base video if enabled; returns `None` to fall back."""
        if not self.prebuild_vertical_base:
            return None
        self._wait_event(self._vertical_ready)
        if self._vertical_error is not None:
            if self._cancel_check is not None and self._cancel_check():
                raise RuntimeError("Tác vụ đã bị hủy trong lúc dựng khung dọc 9:16.")
            return None
        return self._vertical_path

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self._stop_event.set()
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
