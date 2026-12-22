"""Unit tests cho bo tach nhac nen goc AI (pipeline/infrastructure/vocal_separator.py)."""

from types import SimpleNamespace

import numpy as np

from pipeline.infrastructure.vocal_separator import (
    DIM_F,
    HOP_LENGTH,
    N_FFT,
    _get_or_create_mdx_session,
    _separate_array_mdx,
    clear_mdx_session_cache,
    istft_stereo,
    stft_stereo,
)


def test_stft_istft_roundtrip_is_numerically_exact():
    rng = np.random.default_rng(123)
    signal = (rng.standard_normal((2, 44100 * 2)) * 0.4).astype(np.float32)

    spec = stft_stereo(signal, n_fft=N_FFT, hop_length=HOP_LENGTH)
    assert spec.shape[0] == 2
    assert spec.shape[1] == N_FFT // 2 + 1

    reconstructed = istft_stereo(spec, length=signal.shape[1], n_fft=N_FFT, hop_length=HOP_LENGTH)
    assert reconstructed.shape == signal.shape
    max_err = float(np.max(np.abs(signal - reconstructed)))
    assert max_err < 1e-4


def test_separate_array_mdx_chunked_identity_preserves_length_and_signal():
    class _IdentitySession:
        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=["batch", 4, DIM_F, 64])]

        def run(self, _outputs, feeds):
            tensor = feeds["input"]
            assert tensor.shape == (1, 4, DIM_F, 64)
            return [tensor * 0.5]

    rng = np.random.default_rng(7)
    # Tao 3.5 giay stereo de ep chay qua nhieu chunk co overlap crossfade
    t = np.linspace(0.0, 3.5, int(44100 * 3.5), dtype=np.float32)
    left = 0.3 * np.sin(2.0 * np.pi * 440.0 * t)
    right = 0.25 * np.sin(2.0 * np.pi * 660.0 * t)
    audio = np.stack([left, right], axis=0).astype(np.float32)
    # Them chut nhieu nhe de test do muot crossfade
    audio += (rng.standard_normal(audio.shape) * 0.005).astype(np.float32)

    out = _separate_array_mdx(audio, _IdentitySession(), compensate=1.0)
    assert out.shape == audio.shape
    # Phai xap xi 0.5 * audio o phan giua (bo qua bien rat nho cua cua so)
    mid = slice(8000, -8000)
    err = float(np.mean(np.abs(out[:, mid] - 0.5 * audio[:, mid])))
    assert err < 0.01


def test_mdx_session_is_cached_per_model_and_threads(monkeypatch, tmp_path):
    import sys

    created: list[tuple[str, int]] = []

    class _FakeSessionOptions:
        def __init__(self):
            self.graph_optimization_level = None
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0
            self.entries: dict[str, str] = {}

        def add_session_config_entry(self, key: str, value: str) -> None:
            self.entries[key] = value

    class _FakeGraphOpt:
        ORT_ENABLE_ALL = "all"

    class _FakeSession:
        def __init__(self, path: str, sess_options, providers):
            created.append((path, sess_options.intra_op_num_threads))
            self.providers = providers

    fake_ort = SimpleNamespace(
        SessionOptions=_FakeSessionOptions,
        GraphOptimizationLevel=_FakeGraphOpt,
        InferenceSession=_FakeSession,
        get_available_providers=lambda: ["CPUExecutionProvider"],
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)

    clear_mdx_session_cache()
    try:
        model_file = tmp_path / "UVR-MDX-NET-Inst_HQ_3.onnx"
        model_file.write_bytes(b"fake")

        sess1, cuda1, lock1 = _get_or_create_mdx_session(model_file, threads=4)
        sess2, cuda2, lock2 = _get_or_create_mdx_session(model_file, threads=4)

        assert sess1 is sess2
        assert lock1 is lock2
        assert cuda1 is False and cuda2 is False
        assert len(created) == 1

        clear_mdx_session_cache()
        sess3, _, _ = _get_or_create_mdx_session(model_file, threads=4)
        assert sess3 is not sess1
        assert len(created) == 2
    finally:
        clear_mdx_session_cache()
