"""Shared ONNX Runtime execution-provider selection with safe CUDA detection.

Why this module exists:
- `onnxruntime-gpu` reports `"CUDAExecutionProvider"` in `get_available_providers()` even inside
  CPU-only containers (such as `api`, which has no NVIDIA device passthrough).
- Checking both ORT provider availability AND actual CUDA device presence ensures GPU workers
  accelerate UVR MDX-Net and ZeroTTS on CUDA while CPU-only containers stay silent and clean.
"""

from __future__ import annotations

import os
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any

_PRELOAD_LOCK = threading.Lock()
_PRELOADED = False

_VALID_DEVICES = frozenset({"auto", "cuda", "cpu"})


def onnx_device_preference(env_var: str | None = None) -> str:
    """Resolve requested ONNX device (`auto` | `cuda` | `cpu`) from environment variables."""
    for name in (env_var, "VIETDUB_ONNX_DEVICE"):
        if not name:
            continue
        raw = os.environ.get(name, "").strip().lower()
        if raw in _VALID_DEVICES:
            return raw
    return "auto"


def _preload_cuda_dlls_once() -> None:
    global _PRELOADED
    if _PRELOADED:
        return
    with _PRELOAD_LOCK:
        if _PRELOADED:
            return
        with suppress(Exception):
            import onnxruntime as ort

            preload = getattr(ort, "preload_dlls", None)
            if callable(preload):
                preload(cuda=True, cudnn=True)
        _PRELOADED = True


def cuda_device_available() -> bool:
    """Return True only if an actual NVIDIA CUDA device is accessible to this process."""
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:
        pass

    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        pass

    return os.name != "nt" and Path("/dev/nvidia0").exists()


def onnx_cuda_available(
    device_override: str | None = None,
    *,
    env_var: str | None = None,
) -> bool:
    """Return True when ONNX Runtime can safely execute models on CUDA in this process."""
    pref = (device_override or "").strip().lower() or onnx_device_preference(env_var)
    if pref == "cpu":
        return False

    try:
        import onnxruntime as ort
    except Exception:
        return False

    _preload_cuda_dlls_once()
    try:
        available = set(ort.get_available_providers())
    except Exception:
        return False

    if "CUDAExecutionProvider" not in available:
        return False
    return cuda_device_available()


def onnx_gpu_mem_limit_mb(
    env_var: str | None = None,
    *,
    default_mb: int | None = None,
) -> int | None:
    """Resolve optional CUDA arena VRAM cap in MiB (`0` disables the explicit cap)."""
    for name in (env_var, "VIETDUB_ONNX_GPU_MEM_LIMIT_MB"):
        if not name:
            continue
        raw = os.environ.get(name, "").strip()
        if not raw:
            continue
        try:
            val = int(raw)
        except ValueError:
            continue
        return val if val > 0 else None
    return default_mb if (default_mb is not None and default_mb > 0) else None


def build_onnx_providers(
    use_cuda: bool,
    *,
    gpu_mem_limit_mb: int | None = None,
) -> list[Any]:
    """Build ONNX Runtime provider list tuned for 6 GB laptop GPUs (no greedy VRAM arena)."""
    if not use_cuda:
        return ["CPUExecutionProvider"]

    cuda_opts: dict[str, str] = {
        "device_id": "0",
        "arena_extend_strategy": "kSameAsRequested",
        "cudnn_conv_algo_search": "HEURISTIC",
        "cudnn_conv_use_max_workspace": "0",
        "do_copy_in_default_stream": "1",
    }
    if gpu_mem_limit_mb is not None and int(gpu_mem_limit_mb) > 0:
        cuda_opts["gpu_mem_limit"] = str(int(gpu_mem_limit_mb) * 1024 * 1024)
    return [("CUDAExecutionProvider", cuda_opts), "CPUExecutionProvider"]
