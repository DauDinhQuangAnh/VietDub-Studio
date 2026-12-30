"""Tach nhac nen & hieu ung goc (instrumental + SFX) khoi loi noi goc cua video
bang mo hinh AI UVR-MDX-NET-Inst_HQ_3 (chay thuan tren ONNX Runtime + NumPy,
khong can PyTorch hay librosa).

Khi bat `preserve_original_music=True`, pipeline se:
1. Trich audio stereo 44.1kHz tu video goc.
2. Chay UVR-MDX-NET-Inst_HQ_3.onnx theo tung chunk co crossfade muot de loai bo
   ~95-98% giong noi nuoc ngoai goc ma giu nguyen nhac nen + hieu ung am thanh.
3. Dua track `original_instrumental.wav` vao bo tron Smart Auto-Ducking cua
   `audio_mixer.py` de tu dong ha nhe khi giong long tieng Viet dang noi va
   noi len tro lai o nhung doan nghi / chuyen canh / demo.

Neu khong tai duoc model (vi du mat mang), tu dong fallback sang bo khu giong
trung tam bang FFmpeg (`stereotools`) de tac vu khong bao gio bi loi.
"""

from __future__ import annotations

import gc
import os
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

from pipeline.infrastructure.gpu_guard import gpu_slot
from pipeline.infrastructure.onnx_runtime import (
    build_onnx_providers,
    onnx_cuda_available,
    onnx_gpu_mem_limit_mb,
)
from pipeline.infrastructure.resource_guard import (
    cpu_heavy_slot,
    run_cancellable_subprocess,
    uvr_cpu_threads,
)

MODEL_FILENAME = "UVR-MDX-NET-Inst_HQ_3.onnx"
MODEL_URLS = (
    "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR-MDX-NET-Inst_HQ_3.onnx",
    "https://huggingface.co/Politrees/UVR_resources/resolve/main/models/MDXNet/UVR-MDX-NET-Inst_HQ_3.onnx",
)
MIN_VALID_MODEL_BYTES = 40 * 1024 * 1024  # ~63.8 MB

# Sieu tham so chuan cua UVR-MDX-NET-Inst_HQ_3.onnx
SAMPLE_RATE = 44100
N_FFT = 6144
HOP_LENGTH = 1024
DIM_F = 3072
DEFAULT_DIM_T = 256
COMPENSATE = 1.02
DEFAULT_UVR_GPU_MEM_LIMIT_MB = 1536


def default_model_cache_path() -> Path:
    """Luu model trong HF_HOME (/root/.cache/huggingface trong Docker) de duoc
    giu lai vinh vien qua volume `hf_cache`, chi tai dung 1 lan duy nhat.
    """
    cache_root = Path(os.getenv("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
    return cache_root / "uvr_models" / MODEL_FILENAME


def ensure_mdx_model(model_path: Path | None = None) -> Path:
    """Tai model UVR-MDX-NET-Inst_HQ_3.onnx neu chua co trong cache."""
    target = model_path or default_model_cache_path()
    if target.is_file() and target.stat().st_size >= MIN_VALID_MODEL_BYTES:
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".onnx.tmp")
    last_err: Exception | None = None

    for url in MODEL_URLS:
        try:
            print(f"[bgm] Đang tải mô hình AI tách nhạc nền gốc ({MODEL_FILENAME}, ~64 MB)...")
            with requests.get(url, stream=True, timeout=(15, 180)) as resp:
                resp.raise_for_status()
                with tmp_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            fh.write(chunk)
            if tmp_path.stat().st_size >= MIN_VALID_MODEL_BYTES:
                os.replace(tmp_path, target)
                print(
                    f"[bgm] Đã tải và lưu cache mô hình AI tách nhạc nền "
                    f"({target.stat().st_size / (1024 * 1024):.1f} MB)."
                )
                return target
            tmp_path.unlink(missing_ok=True)
        except Exception as exc:
            last_err = exc
            tmp_path.unlink(missing_ok=True)

    raise RuntimeError(f"Không thể tải mô hình AI tách nhạc nền {MODEL_FILENAME}: {last_err}")


_SESSION_CACHE_LOCK = threading.Lock()
_SESSION_CACHE: dict[tuple[str, int, bool], tuple[object, threading.Lock]] = {}


def clear_mdx_session_cache() -> None:
    """Xoa cache phien ONNX trong tien trinh (dung cho test hoac giai phong RAM)."""
    with _SESSION_CACHE_LOCK:
        _SESSION_CACHE.clear()


def _evict_mdx_cuda_sessions() -> None:
    """Giai phong phien CUDA UVR sau khi tach xong de tra ~2.4 GB VRAM cho TTS/Whisper/NVENC."""
    with _SESSION_CACHE_LOCK:
        cuda_keys = [key for key in _SESSION_CACHE if key[2]]
        for key in cuda_keys:
            _SESSION_CACHE.pop(key, None)
    if cuda_keys:
        gc.collect()


def _get_or_create_mdx_session(
    resolved_model: Path,
    *,
    threads: int,
    use_cuda: bool | None = None,
) -> tuple[object, bool, threading.Lock]:
    """Tai va giu cache phien ONNX UVR MDX-Net theo tien trinh worker de tranh
    nap lai file ~64 MB va toi uu hoa do thi o moi tac vu.
    """
    import onnxruntime as ort

    effective_cuda = (
        onnx_cuda_available(env_var="UVR_DEVICE") if use_cuda is None else bool(use_cuda)
    )
    cache_key = (str(resolved_model), int(threads), effective_cuda)

    with _SESSION_CACHE_LOCK:
        cached = _SESSION_CACHE.get(cache_key)
        if cached is not None:
            session, run_lock = cached
            return session, effective_cuda, run_lock

    sess_opts = ort.SessionOptions()
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess_opts.intra_op_num_threads = int(threads)
    sess_opts.inter_op_num_threads = 1
    sess_opts.add_session_config_entry("session.intra_op.allow_spinning", "0")

    providers = build_onnx_providers(
        effective_cuda,
        gpu_mem_limit_mb=onnx_gpu_mem_limit_mb(
            "UVR_GPU_MEM_LIMIT_MB", default_mb=DEFAULT_UVR_GPU_MEM_LIMIT_MB
        ),
    )
    try:
        session = ort.InferenceSession(
            str(resolved_model), sess_options=sess_opts, providers=providers
        )
    except Exception as exc:
        if not effective_cuda:
            raise
        print(f"[bgm] Không thể khởi tạo UVR MDX-Net trên GPU CUDA ({exc}) — chuyển về CPU.")
        effective_cuda = False
        cache_key = (str(resolved_model), int(threads), False)
        session = ort.InferenceSession(
            str(resolved_model), sess_options=sess_opts, providers=["CPUExecutionProvider"]
        )

    get_providers = getattr(session, "get_providers", None)
    if effective_cuda and callable(get_providers):
        effective_cuda = "CUDAExecutionProvider" in set(get_providers())
    run_lock = threading.Lock()

    with _SESSION_CACHE_LOCK:
        cached = _SESSION_CACHE.get(cache_key)
        if cached is not None:
            return cached[0], effective_cuda, cached[1]
        _SESSION_CACHE[cache_key] = (session, run_lock)
        return session, effective_cuda, run_lock


@lru_cache(maxsize=8)
def _periodic_hann(n_fft: int) -> np.ndarray:
    """Cua so Hann tuan hoan giong het torch.hann_window(n_fft, periodic=True)."""
    win = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    win.setflags(write=False)
    return win


@lru_cache(maxsize=16)
def _cola_window_sum(num_frames: int, n_fft: int, hop_length: int) -> np.ndarray:
    """Tinh truoc tong binh phuong cua so Hann (COLA) de tai su dung giua cac chunk."""
    win = _periodic_hann(n_fft)
    win_sq = win * win
    out_len = (num_frames - 1) * hop_length + n_fft
    win_sum = np.zeros(out_len, dtype=np.float32)
    for i in range(num_frames):
        pos = i * hop_length
        win_sum[pos : pos + n_fft] += win_sq
    win_sum.setflags(write=False)
    return win_sum


def stft_stereo(
    audio: np.ndarray,
    n_fft: int = N_FFT,
    hop_length: int = HOP_LENGTH,
    window: np.ndarray | None = None,
) -> np.ndarray:
    """STFT stereo thuan NumPy (center=True, reflect pad) khop chuan torch.stft.

    Input:  (2, num_samples) float32
    Output: (2, n_fft // 2 + 1, num_frames) complex64
    """
    win = window if window is not None else _periodic_hann(n_fft)
    pad = n_fft // 2
    padded = np.pad(audio, ((0, 0), (pad, pad)), mode="reflect")
    # sliding_window_view -> (2, num_frames, n_fft)
    frames = np.lib.stride_tricks.sliding_window_view(padded, n_fft, axis=1)[:, ::hop_length, :]
    windowed = frames * win[None, None, :]
    spec = np.fft.rfft(windowed, n=n_fft, axis=-1).astype(np.complex64)
    return np.transpose(spec, (0, 2, 1))


def istft_stereo(
    spec: np.ndarray,
    length: int,
    n_fft: int = N_FFT,
    hop_length: int = HOP_LENGTH,
    window: np.ndarray | None = None,
) -> np.ndarray:
    """iSTFT stereo thuan NumPy voi chuan hoa COLA (window^2) khop chuan torch.istft.

    Input:  (2, n_fft // 2 + 1, num_frames) complex64
    Output: (2, length) float32
    """
    win = window if window is not None else _periodic_hann(n_fft)
    pad = n_fft // 2
    num_frames = spec.shape[2]
    # irfft -> (2, num_frames, n_fft)
    frames = np.fft.irfft(np.transpose(spec, (0, 2, 1)), n=n_fft, axis=-1).astype(np.float32)
    frames *= win[None, None, :]

    out_len = (num_frames - 1) * hop_length + n_fft
    output = np.zeros((2, out_len), dtype=np.float32)

    for i in range(num_frames):
        pos = i * hop_length
        output[:, pos : pos + n_fft] += frames[:, i, :]

    if window is None or window is _periodic_hann(n_fft):
        win_sum = _cola_window_sum(num_frames, n_fft, hop_length)
    else:
        win_sum = np.zeros(out_len, dtype=np.float32)
        win_sq = win * win
        for i in range(num_frames):
            pos = i * hop_length
            win_sum[pos : pos + n_fft] += win_sq

    valid = win_sum > 1e-8
    output[:, valid] /= win_sum[valid]
    return output[:, pad : pad + length]


def _build_chunk_blend_window(chunk_samples: int, fade_samples: int) -> np.ndarray:
    """Cua so hinh thang muot de ghep noi cac chunk khong co tieng tach."""
    win = np.ones(chunk_samples, dtype=np.float32)
    fade = min(fade_samples, chunk_samples // 4)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        win[:fade] = ramp
        win[-fade:] = ramp[::-1]
    return win


def _separate_array_mdx(
    audio: np.ndarray,
    session,
    *,
    n_fft: int = N_FFT,
    hop_length: int = HOP_LENGTH,
    dim_f: int = DIM_F,
    compensate: float = COMPENSATE,
    cancel_check: Callable[[], bool] | None = None,
) -> np.ndarray:
    """Chay suy luan MDX-Net theo tung chunk stereo co overlap crossfade."""
    input_meta = session.get_inputs()[0]
    input_name = input_meta.name
    shape = input_meta.shape
    dim_t = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else DEFAULT_DIM_T

    chunk_samples = (dim_t - 1) * hop_length
    fade_samples = 16384  # ~0.37s crossfade mem giua 2 chunk
    step_samples = max(hop_length, chunk_samples - fade_samples)

    total_samples = audio.shape[1]
    pad_left = fade_samples
    pad_right = chunk_samples + fade_samples
    padded = np.pad(audio, ((0, 0), (pad_left, pad_right)), mode="constant")

    acc = np.zeros_like(padded, dtype=np.float32)
    weights = np.zeros(padded.shape[1], dtype=np.float32)

    hann = _periodic_hann(n_fft)
    blend_win = _build_chunk_blend_window(chunk_samples, fade_samples)
    full_bins = n_fft // 2 + 1

    starts = list(range(0, total_samples + pad_left, step_samples))
    total_chunks = len(starts)
    last_log_pct = -1

    for idx, start in enumerate(starts):
        if cancel_check is not None and cancel_check():
            raise RuntimeError("Tác vụ đã bị hủy khi đang tách nhạc nền gốc.")

        chunk = padded[:, start : start + chunk_samples]
        if chunk.shape[1] < chunk_samples:
            chunk = np.pad(chunk, ((0, 0), (0, chunk_samples - chunk.shape[1])), mode="constant")

        spec = stft_stereo(chunk, n_fft=n_fft, hop_length=hop_length, window=hann)
        spec_trim = spec[:, :dim_f, :dim_t]
        if spec_trim.shape[2] < dim_t:
            spec_trim = np.pad(
                spec_trim, ((0, 0), (0, 0), (0, dim_t - spec_trim.shape[2])), mode="constant"
            )

        # Pack [L_real, L_imag, R_real, R_imag] -> (1, 4, dim_f, dim_t)
        tensor = np.stack(
            [
                spec_trim[0].real,
                spec_trim[0].imag,
                spec_trim[1].real,
                spec_trim[1].imag,
            ],
            axis=0,
        )[None, ...].astype(np.float32)

        pred = session.run(None, {input_name: tensor})[0][0]  # (4, dim_f, dim_t)
        pred_spec = np.zeros((2, full_bins, pred.shape[2]), dtype=np.complex64)
        pred_spec[0, :dim_f, :] = pred[0] + 1j * pred[1]
        pred_spec[1, :dim_f, :] = pred[2] + 1j * pred[3]

        inst_chunk = istft_stereo(
            pred_spec, length=chunk_samples, n_fft=n_fft, hop_length=hop_length, window=hann
        )
        inst_chunk *= float(compensate)

        end = min(start + chunk_samples, padded.shape[1])
        seg_len = end - start
        w = blend_win[:seg_len]
        acc[:, start:end] += inst_chunk[:, :seg_len] * w[None, :]
        weights[start:end] += w

        pct = int(((idx + 1) / max(1, total_chunks)) * 100)
        if pct >= last_log_pct + 25 or idx + 1 == total_chunks:
            last_log_pct = pct
            print(f"[bgm] Tách lời gốc AI (UVR MDX-Net): {idx + 1}/{total_chunks} đoạn ({pct}%)...")

    valid = weights > 1e-8
    acc[:, valid] /= weights[valid]
    result = acc[:, pad_left : pad_left + total_samples]
    return np.clip(result, -1.0, 1.0)


def _fallback_ffmpeg_vocal_suppress(
    source_video: Path,
    output_wav: Path,
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    """Du phong nhanh bang FFmpeg neu khong the tai/chay ONNX: giam manh kenh
    giua (noi dat micro nguoi noi) va giu lai nhac nen stereo 2 ben.
    """
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    run_cancellable_subprocess(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source_video),
            "-vn",
            "-af",
            "stereotools=mlev=0.06:slev=1.15,highpass=f=45,lowpass=f=15000",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(output_wav),
        ],
        cancel_check=cancel_check,
        cancel_message="Tác vụ đã bị hủy khi đang tách nhạc nền gốc.",
    )
    return output_wav


def extract_original_instrumental(
    source_video: Path,
    output_wav: Path,
    *,
    model_path: Path | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    """Tach track nhac nen + hieu ung am thanh goc (khong co loi noi goc) tu
    `source_video` va luu ra `output_wav` (stereo 48kHz san sang de tron).
    """
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_stereo = output_wav.with_name(f"{output_wav.stem}_src44k.wav")
    inst_44k = output_wav.with_name(f"{output_wav.stem}_inst44k.wav")

    try:
        started = time.monotonic()
        run_cancellable_subprocess(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(source_video),
                "-vn",
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_f32le",
                str(raw_stereo),
            ],
            cancel_check=cancel_check,
            cancel_message="Tác vụ đã bị hủy khi đang tách nhạc nền gốc.",
        )

        resolved_model = ensure_mdx_model(model_path)
        want_cuda = onnx_cuda_available(env_var="UVR_DEVICE")
        slot_ctx = gpu_slot("cuda") if want_cuda else cpu_heavy_slot(cancel_check=cancel_check)
        used_cuda = False
        with slot_ctx:
            session, used_cuda, run_lock = _get_or_create_mdx_session(
                resolved_model, threads=uvr_cpu_threads(), use_cuda=want_cuda
            )
            try:
                with run_lock:
                    audio_t, sr = sf.read(str(raw_stereo), dtype="float32", always_2d=True)
                    if audio_t.shape[1] == 1:
                        audio_t = np.repeat(audio_t, 2, axis=1)
                    audio = audio_t[:, :2].T  # (2, samples)

                    inst = _separate_array_mdx(audio, session, cancel_check=cancel_check)
                    sf.write(str(inst_44k), inst.T, sr, subtype="PCM_16")
            finally:
                session = None
                if used_cuda:
                    _evict_mdx_cuda_sessions()

        # Chuyen ve 48kHz stereo dong bo voi chuoi mastering cua audio_mixer.py
        run_cancellable_subprocess(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(inst_44k),
                "-ar",
                "48000",
                "-ac",
                "2",
                str(output_wav),
            ],
            cancel_check=cancel_check,
            cancel_message="Tác vụ đã bị hủy khi đang tách nhạc nền gốc.",
        )
        elapsed = time.monotonic() - started
        device_label = "GPU CUDA" if used_cuda else "CPU"
        print(
            f"[bgm] Đã tách xong nhạc nền & hiệu ứng gốc bằng AI UVR MDX-Net ({device_label}) "
            f"trong {elapsed:.1f}s (loại bỏ lời nói gốc)."
        )
        return output_wav
    except Exception as exc:
        if "đã bị hủy" in str(exc):
            raise
        print(
            f"[bgm] Cảnh báo: không chạy được AI tách nhạc nền ({exc}) — "
            "chuyển sang bộ lọc tách nhạc nền dự phòng FFmpeg."
        )
        return _fallback_ffmpeg_vocal_suppress(source_video, output_wav, cancel_check=cancel_check)
    finally:
        raw_stereo.unlink(missing_ok=True)
        inst_44k.unlink(missing_ok=True)
