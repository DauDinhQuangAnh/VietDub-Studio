"""Unit tests for ONNX CUDA detection, UVR GPU session, and ZeroTTS GPU fallback."""

from __future__ import annotations

import sys
import types
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np

from pipeline.application import speech_synthesis as synth_mod
from pipeline.application.dubbing_workflow import DubRenderOptions
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure import local_vi_tts, onnx_runtime, vocal_separator


def test_onnx_cuda_requires_both_ort_provider_and_gpu_device(monkeypatch):
    fake_ort = SimpleNamespace(
        get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.delenv("VIETDUB_ONNX_DEVICE", raising=False)
    monkeypatch.delenv("LOCAL_TTS_DEVICE", raising=False)

    monkeypatch.setattr(onnx_runtime, "cuda_device_available", lambda: True)
    assert onnx_runtime.onnx_cuda_available() is True

    # CPU-only container (like `api`): onnxruntime-gpu wheel still lists CUDAExecutionProvider
    # even though no physical GPU is attached -> must safely return False.
    monkeypatch.setattr(onnx_runtime, "cuda_device_available", lambda: False)
    assert onnx_runtime.onnx_cuda_available() is False

    # Explicit CPU override disables CUDA even when GPU is present.
    monkeypatch.setattr(onnx_runtime, "cuda_device_available", lambda: True)
    monkeypatch.setenv("LOCAL_TTS_DEVICE", "cpu")
    assert onnx_runtime.onnx_cuda_available(env_var="LOCAL_TTS_DEVICE") is False
    assert onnx_runtime.onnx_cuda_available(env_var="UVR_DEVICE") is True


def test_build_onnx_providers_sets_vram_safe_cuda_options():
    cpu_provs = onnx_runtime.build_onnx_providers(False)
    assert cpu_provs == ["CPUExecutionProvider"]

    cuda_provs = onnx_runtime.build_onnx_providers(True, gpu_mem_limit_mb=2048)
    assert len(cuda_provs) == 2
    ep_name, ep_opts = cuda_provs[0]
    assert ep_name == "CUDAExecutionProvider"
    assert ep_opts["arena_extend_strategy"] == "kSameAsRequested"
    assert ep_opts["cudnn_conv_algo_search"] == "HEURISTIC"
    assert ep_opts["cudnn_conv_use_max_workspace"] == "0"
    assert ep_opts["gpu_mem_limit"] == str(2048 * 1024 * 1024)
    assert cuda_provs[1] == "CPUExecutionProvider"


def test_onnx_gpu_mem_limit_mb_respects_env_and_disable_zero(monkeypatch):
    monkeypatch.delenv("UVR_GPU_MEM_LIMIT_MB", raising=False)
    monkeypatch.delenv("VIETDUB_ONNX_GPU_MEM_LIMIT_MB", raising=False)
    assert onnx_runtime.onnx_gpu_mem_limit_mb("UVR_GPU_MEM_LIMIT_MB", default_mb=1536) == 1536

    monkeypatch.setenv("VIETDUB_ONNX_GPU_MEM_LIMIT_MB", "1800")
    assert onnx_runtime.onnx_gpu_mem_limit_mb("UVR_GPU_MEM_LIMIT_MB", default_mb=1536) == 1800

    monkeypatch.setenv("UVR_GPU_MEM_LIMIT_MB", "1200")
    assert onnx_runtime.onnx_gpu_mem_limit_mb("UVR_GPU_MEM_LIMIT_MB", default_mb=1536) == 1200

    monkeypatch.setenv("UVR_GPU_MEM_LIMIT_MB", "0")
    assert onnx_runtime.onnx_gpu_mem_limit_mb("UVR_GPU_MEM_LIMIT_MB", default_mb=1536) is None
    assert vocal_separator.DEFAULT_UVR_GPU_MEM_LIMIT_MB == 1536
    assert local_vi_tts.DEFAULT_LOCAL_TTS_GPU_MEM_LIMIT_MB == 3584


def test_zerotts_backend_uses_cuda_and_falls_back_cleanly_on_error(monkeypatch, tmp_path):
    model_dir = tmp_path / "ZeroTTS" / "onnx"
    model_dir.mkdir(parents=True)
    (model_dir / "prefix_step.onnx").write_bytes(b"fake")

    calls: list[list] = []

    class _FakeZeroTTS:
        sample_rate = 48_000

        def __init__(self, *, model_dir, providers, intra_op_num_threads, warmup):
            calls.append(providers)
            if providers != ["CPUExecutionProvider"] and len(calls) == 2:
                raise RuntimeError("CUDA OOM test")
            self.prefix_step_sess = SimpleNamespace(
                get_providers=lambda: (
                    ["CUDAExecutionProvider", "CPUExecutionProvider"]
                    if providers != ["CPUExecutionProvider"]
                    else ["CPUExecutionProvider"]
                )
            )

        def list_voices(self):
            return ["tiendat"]

    fake_pkg = types.ModuleType("zerotts")
    fake_synth = types.ModuleType("zerotts.synthesizer")
    fake_synth.ZeroTTS = _FakeZeroTTS
    fake_pkg.synthesizer = fake_synth
    monkeypatch.setitem(sys.modules, "zerotts", fake_pkg)
    monkeypatch.setitem(sys.modules, "zerotts.synthesizer", fake_synth)

    # First init succeeds on CUDA
    backend_gpu = local_vi_tts.ZeroTTSOnnxBackend(tmp_path, threads=4, use_cuda=True)
    assert backend_gpu.uses_cuda is True
    assert calls[0][0][0] == "CUDAExecutionProvider"

    # Second init simulates CUDA error -> seamlessly falls back to CPU
    backend_fallback = local_vi_tts.ZeroTTSOnnxBackend(tmp_path, threads=4, use_cuda=True)
    assert backend_fallback.uses_cuda is False
    assert calls[-1] == ["CPUExecutionProvider"]


def test_mdx_session_uses_cuda_and_falls_back_on_error(monkeypatch, tmp_path):
    created_providers: list[list] = []

    class _FakeSessionOptions:
        def __init__(self):
            self.graph_optimization_level = None
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0

        def add_session_config_entry(self, key: str, value: str) -> None:
            del key, value

    class _FakeSession:
        def __init__(self, path: str, sess_options, providers):
            del path, sess_options
            created_providers.append(providers)
            if providers != ["CPUExecutionProvider"]:
                raise RuntimeError("simulated CUDA init error")

        def get_providers(self):
            return ["CPUExecutionProvider"]

    fake_ort = SimpleNamespace(
        SessionOptions=_FakeSessionOptions,
        GraphOptimizationLevel=SimpleNamespace(ORT_ENABLE_ALL="all"),
        InferenceSession=_FakeSession,
        get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"],
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)

    vocal_separator.clear_mdx_session_cache()
    try:
        model = tmp_path / "UVR-MDX-NET-Inst_HQ_3.onnx"
        model.write_bytes(b"fake")
        _sess, used_cuda, _lock = vocal_separator._get_or_create_mdx_session(
            model, threads=4, use_cuda=True
        )
        assert used_cuda is False
        assert created_providers[0][0][0] == "CUDAExecutionProvider"
        assert created_providers[1] == ["CPUExecutionProvider"]
    finally:
        vocal_separator.clear_mdx_session_cache()


def test_evict_mdx_cuda_sessions_only_drops_cuda_entries():
    vocal_separator.clear_mdx_session_cache()
    try:
        vocal_separator._SESSION_CACHE[("model.onnx", 4, True)] = (object(), object())
        vocal_separator._SESSION_CACHE[("model.onnx", 4, False)] = (object(), object())
        vocal_separator._evict_mdx_cuda_sessions()
        assert ("model.onnx", 4, True) not in vocal_separator._SESSION_CACHE
        assert ("model.onnx", 4, False) in vocal_separator._SESSION_CACHE
    finally:
        vocal_separator.clear_mdx_session_cache()


def test_synthesize_pass_acquires_gpu_slot_when_zerotts_uses_cuda(monkeypatch, tmp_path):
    acquired: list[str] = []

    @contextmanager
    def _fake_gpu_slot(device="cuda"):
        acquired.append(f"gpu:{device}")
        yield

    @contextmanager
    def _fake_cpu_slot(**_kw):
        acquired.append("cpu")
        yield 0

    class _FakeSynth:
        _handles_own_retries = True

        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def synthesize(self, _text, output_path):
            import soundfile as sf

            output_path.parent.mkdir(parents=True, exist_ok=True)
            t = np.linspace(0.0, 0.5, 24_000, endpoint=False)
            wav = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
            sf.write(str(output_path), wav, 48_000, subtype="PCM_16")
            return output_path

    monkeypatch.setattr(synth_mod, "gpu_slot", _fake_gpu_slot)
    monkeypatch.setattr(synth_mod, "cpu_heavy_slot", _fake_cpu_slot)
    monkeypatch.setattr(synth_mod, "local_tts_uses_cuda", lambda eng: eng == "zerotts")

    segs = [SubtitleSegment(start=0.0, end=2.0, text="Xin chào mọi người.")]
    clips, ok = synth_mod.synthesize_pass(
        synth_mod.Providers(local=_FakeSynth),
        engine="zerotts",
        segments=segs,
        target_language="vi",
        options=DubRenderOptions(voice="local:tien-dat"),
        voice_by_speaker={None: "local:tien-dat"},
        segment_dir=tmp_path / "segs",
        cache_dir=tmp_path / "cache",
        abort_on_failure=False,
    )
    assert ok is True
    assert len(clips) == 1
    assert acquired == ["gpu:cuda"]
