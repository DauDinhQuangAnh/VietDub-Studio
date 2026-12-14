"""Unit tests cho bo tach nhac nen goc AI (pipeline/infrastructure/vocal_separator.py)."""

from types import SimpleNamespace

import numpy as np

from pipeline.infrastructure.vocal_separator import (
    DIM_F,
    HOP_LENGTH,
    N_FFT,
    _separate_array_mdx,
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
