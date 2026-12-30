"""Production offline Vietnamese TTS adapter (VieNeu v3 Turbo ONNX INT8 & ZeroTTS ONNX).

Key properties:
- ZeroTTS ONNX accelerates on GPU CUDA when available (`onnxruntime-gpu`) with safe CPU fallback;
  VieNeu v3 Turbo INT8 runs on ONNX Runtime CPU (torch-free).
- No monkey-patching (`unittest.mock.patch`) and no external `voice-studio` dependency.
- Thread-safe process-wide model cache so weights stay warm across jobs and voice previews.
- Vietnamese text normalization (percentages, currency, temperatures, ratios, punctuation).
- Anti-repetition & duration sanity guard: detects silent/runaway/post-silence echo takes and
  retries with fresh sampling seeds, selecting the cleanest valid clip.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Protocol

import numpy as np

from pipeline.domain.local_voices import (
    DEFAULT_LOCAL_ZEROTTS_VOICE,
    SAMPLE_SENTENCE_VI,
    LocalVoiceSpec,
    is_local_voice,
    local_voice_engine,
    local_voice_spec,
    normalize_local_voice_id,
)
from pipeline.infrastructure.audio_mixer import FINAL_LIMITER, preset_voice_filter
from pipeline.infrastructure.onnx_runtime import (
    build_onnx_providers,
    onnx_cuda_available,
    onnx_device_preference,
    onnx_gpu_mem_limit_mb,
)

LOCAL_TTS_PROFILE = "local-onnx-v1"
MAX_ANOMALY_RETRIES = 2
DEFAULT_LOCAL_THREADS = 4
DEFAULT_LOCAL_TTS_GPU_MEM_LIMIT_MB = 3584

_CURRENCY_USD_RE = re.compile(r"\$\s*(\d+(?:[.,]\d+)?)")
_PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_TEMP_C_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*°\s*C\b", re.IGNORECASE)
_TEMP_F_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*°\s*F\b", re.IGNORECASE)
_RATIO_RE = re.compile(r"\b(\d{1,2})\s*:\s*(\d{1,2})\b")
_SLASH_NUM_RE = re.compile(r"\b(\d{1,3})\s*/\s*(\d{1,3})\b")
_DECIMAL_COMMA_RE = re.compile(r"(\d+),(\d+)")
_WORD_RE = re.compile(r"\w+", re.UNICODE)


def resolve_models_dir(models_dir: Path | None = None) -> Path:
    if models_dir is not None:
        return Path(models_dir)
    configured = os.environ.get("LOCAL_TTS_MODELS_DIR", "").strip()
    if configured:
        return Path(configured)
    storage_root = Path(os.environ.get("STORAGE_DIR", "storage"))
    return storage_root / "local_tts_models"


def local_tts_threads() -> int:
    raw = os.environ.get("LOCAL_TTS_THREADS", "").strip()
    if not raw:
        return DEFAULT_LOCAL_THREADS
    try:
        return max(1, min(16, int(raw)))
    except ValueError:
        return DEFAULT_LOCAL_THREADS


def local_tts_device() -> str:
    return onnx_device_preference("LOCAL_TTS_DEVICE")


def local_tts_uses_cuda(engine_kind: str) -> bool:
    """Return True when the given local TTS engine will accelerate inference on CUDA."""
    if engine_kind != "zerotts":
        return False
    return onnx_cuda_available(local_tts_device())


def _vietnamese_number_str(token: str) -> str:
    """Convert `12.5` or `12,5` into `12 phẩy 5` while keeping thousands like `1,000` clean."""
    if "," in token:
        parts = token.split(",")
        if len(parts) == 2 and len(parts[1]) == 3 and parts[1].isdigit():
            return "".join(parts)
        return token.replace(",", " phẩy ")
    if "." in token:
        parts = token.split(".")
        if len(parts) == 2 and len(parts[1]) == 3 and parts[1].isdigit():
            return "".join(parts)
        return token.replace(".", " phẩy ")
    return token


def prepare_vietnamese_tts_text(text: str) -> str:
    """Normalize symbols, units, and whitespace for offline Vietnamese neural TTS."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    cleaned = cleaned.replace("…", "...").replace("—", ", ").replace("–", ", ")
    cleaned = re.sub(r"[`*_#]+", "", cleaned)
    cleaned = _TEMP_C_RE.sub(lambda m: f"{_vietnamese_number_str(m.group(1))} độ C", cleaned)
    cleaned = _TEMP_F_RE.sub(lambda m: f"{_vietnamese_number_str(m.group(1))} độ F", cleaned)
    cleaned = _CURRENCY_USD_RE.sub(lambda m: f"{_vietnamese_number_str(m.group(1))} đô la", cleaned)
    cleaned = _PERCENT_RE.sub(lambda m: f"{_vietnamese_number_str(m.group(1))} phần trăm", cleaned)
    cleaned = _RATIO_RE.sub(lambda m: f"{m.group(1)} {m.group(2)}", cleaned)
    cleaned = _SLASH_NUM_RE.sub(lambda m: f"{m.group(1)} trên {m.group(2)}", cleaned)
    cleaned = re.sub(r"\bUSD\b", "đô la", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = _DECIMAL_COMMA_RE.sub(
        lambda m: f"{m.group(1)} phẩy {m.group(2)}" if len(m.group(2)) != 3 else m.group(0),
        cleaned,
    )
    return " ".join(cleaned.split())


def _trim_edge_silence(
    audio: np.ndarray,
    sample_rate: int,
    *,
    pad_sec: float = 0.045,
) -> np.ndarray:
    """Trim excessive leading/trailing dead air while preserving consonant releases."""
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    peak = float(np.max(np.abs(arr)))
    if peak < 1e-4:
        return arr
    threshold = max(0.008, peak * 0.03)
    active = np.flatnonzero(np.abs(arr) >= threshold)
    if active.size == 0:
        return arr
    pad = int(round(pad_sec * sample_rate))
    start = max(0, int(active[0]) - pad)
    end = min(arr.size, int(active[-1]) + pad + 1)
    return arr[start:end]


def _word_count(text: str) -> int:
    return max(1, len(_WORD_RE.findall(text)))


def _active_speech_islands(
    audio: np.ndarray, sample_rate: int, frame_ms: int = 20
) -> list[tuple[float, float]]:
    """Return active `(start_sec, end_sec)` speech regions from short-time RMS energy."""
    frame_len = max(1, int(round(sample_rate * frame_ms / 1000.0)))
    n_frames = audio.size // frame_len
    if n_frames == 0:
        return []
    frames = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    peak_rms = float(np.max(rms)) if rms.size else 0.0
    if peak_rms < 1e-4:
        return []
    threshold = max(0.012, peak_rms * 0.08)
    active = rms >= threshold

    islands: list[tuple[float, float]] = []
    frame_sec = frame_len / float(sample_rate)
    in_island = False
    start_idx = 0
    for idx, is_active in enumerate(active):
        if is_active and not in_island:
            start_idx = idx
            in_island = True
        elif not is_active and in_island:
            islands.append((start_idx * frame_sec, idx * frame_sec))
            in_island = False
    if in_island:
        islands.append((start_idx * frame_sec, n_frames * frame_sec))
    return islands


def detect_audio_anomaly(audio: np.ndarray, sample_rate: int, text: str) -> str | None:
    """Detect empty, silent, runaway, or post-silence repeated-phrase audio takes.

    Returns a short machine-readable reason when a retry is warranted, or `None` if clean.
    """
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0 or not np.isfinite(arr).all():
        return "empty_or_non_finite"

    peak = float(np.max(np.abs(arr)))
    rms = float(np.sqrt(np.mean(arr * arr)))
    if peak < 1e-3 or rms < 5e-4:
        return "silent"

    trimmed = _trim_edge_silence(arr, sample_rate)
    duration = trimmed.size / float(sample_rate)
    words = _word_count(text)

    min_expected = max(0.16, words * 0.075)
    if duration < min_expected:
        return "too_short"

    max_expected = max(3.2, words * 0.65 + 1.8)
    if duration > max_expected * 1.45:
        return "too_long"

    # Catch trailing post-silence echo/repetition (e.g. "Cung xem nha! [pause] Cong xem nha!")
    # on short/medium lines where autoregressive EOS fires late and restarts the phrase.
    if words <= 14:
        islands = _active_speech_islands(trimmed, sample_rate)
        if len(islands) >= 2:
            # Merge tiny gaps (< 100 ms) between syllables inside one word/clause.
            merged: list[tuple[float, float]] = [islands[0]]
            for start, end in islands[1:]:
                prev_start, prev_end = merged[-1]
                if start - prev_end < 0.10:
                    merged[-1] = (prev_start, end)
                else:
                    merged.append((start, end))

            if len(merged) >= 2:
                gap = merged[-1][0] - merged[-2][1]
                tail_dur = merged[-1][1] - merged[-1][0]
                body_dur = merged[-2][1] - merged[0][0]
                # Count explicit sentence pauses inside the text itself (e.g. "A. B!").
                clause_breaks = len(re.findall(r"[.!?;:]\s+\S", text.strip()))
                expected_tight = max(1.6, words * 0.44 + 0.65)
                if (
                    gap >= 0.28
                    and tail_dur >= 0.28
                    and body_dur >= 0.35
                    and duration > expected_tight
                    and len(merged) > clause_breaks + 1
                ):
                    return "trailing_repetition"

    return None


def _take_penalty(audio: np.ndarray, sample_rate: int, text: str, reason: str | None) -> float:
    """Lower is better. Used to pick the cleanest take if all attempts had soft warnings."""
    if reason in {"empty_or_non_finite", "silent"}:
        return 1e9
    trimmed = _trim_edge_silence(audio, sample_rate)
    duration = trimmed.size / float(sample_rate)
    target = max(0.5, _word_count(text) * 0.28 + 0.3)
    base_penalty = 0.0 if reason is None else 100.0
    if reason == "trailing_repetition":
        base_penalty = 200.0
    elif reason == "too_long":
        base_penalty = 300.0
    return base_penalty + abs(duration - target)


class LocalTTSBackend(Protocol):
    sample_rate: int

    def synthesize_waveform(
        self, text: str, voice_name: str, *, seed: int | None = None
    ) -> tuple[np.ndarray, int]: ...


class VieNeuOnnxBackend:
    """Direct ONNX Runtime INT8 backend for VieNeu-TTS v3 Turbo (no mock patches)."""

    def __init__(self, models_dir: Path, threads: int = DEFAULT_LOCAL_THREADS):
        import vieneu
        from vieneu._v3_turbo_engine.onnx_runtime_lite import OnnxV3LiteEngine
        from vieneu_utils.core_utils import strip_encoder_pad_frame

        root = models_dir / "VieNeu-TTS-v3-Turbo"
        onnx_dir = root / "onnx_int8"
        codec_dir = models_dir / "ZeroTTS" / "onnx" / "codec"

        if not (onnx_dir / "vieneu_prefill.onnx").is_file():
            raise FileNotFoundError(f"Thiếu mô hình VieNeu v3 Turbo ONNX INT8 tại {onnx_dir}")
        if not (codec_dir / "moss_audio_tokenizer_decode_full.onnx").is_file():
            raise FileNotFoundError(f"Thiếu bộ giải mã MOSS codec ONNX tại {codec_dir}")

        self._lock = threading.Lock()
        self.uses_cuda = False
        self.engine = OnnxV3LiteEngine(
            checkpoint_path=str(root),
            onnx_dir=str(onnx_dir),
            codec_dir=str(codec_dir),
            threads=threads,
        )
        self.engine.babble_retries = 2
        self.sample_rate = int(getattr(self.engine, "SAMPLE_RATE", 48_000))
        self._presets: dict[str, dict] = {}
        self._aliases: dict[str, str] = {}

        package_voices = Path(vieneu.__file__).parent / "assets" / "voices_v3_turbo.json"
        repo_voices = root / "voices_v3_turbo.json"
        for voices_file in (package_voices, repo_voices):
            if not voices_file.is_file():
                continue
            data = json.loads(voices_file.read_text(encoding="utf-8"))
            for name, entry in data.get("presets", {}).items():
                emb = entry.get("speaker_emb")
                codes = entry.get("codes")
                if emb is None:
                    continue
                self._presets[name] = {
                    "gender": str(entry.get("gender", "")).lower(),
                    "speaker_emb": np.asarray(emb, dtype=np.float32),
                    "codes": (
                        strip_encoder_pad_frame(np.asarray(codes, dtype=np.int64))
                        if codes is not None
                        else None
                    ),
                }
                for alias in entry.get("aliases") or []:
                    if alias and alias != name:
                        self._aliases[str(alias)] = name

    def _resolve_preset(self, voice_name: str) -> dict:
        canonical = voice_name if voice_name in self._presets else self._aliases.get(voice_name)
        preset = self._presets.get(canonical or "")
        if preset is None:
            raise ValueError(
                f"Không tìm thấy giọng VieNeu '{voice_name}'. Có sẵn: {sorted(self._presets)}"
            )
        if preset.get("gender") and preset["gender"] != "male":
            raise ValueError(f"Giọng VieNeu '{voice_name}' không phải giọng nam.")
        return preset

    def synthesize_waveform(
        self, text: str, voice_name: str, *, seed: int | None = None
    ) -> tuple[np.ndarray, int]:
        from vieneu_utils.core_utils import (
            gaps_to_silence,
            join_audio_chunks,
            max_expected_frames,
        )
        from vieneu_utils.phonemize_text import (
            normalize_to_chunks_v3_with_gaps,
            phonemize_text_with_emotions,
        )

        preset = self._resolve_preset(voice_name)
        chunks, gaps = normalize_to_chunks_v3_with_gaps(text, max_chars=256)
        if not chunks:
            return np.zeros(0, dtype=np.float32), self.sample_rate

        wavs: list[np.ndarray] = []
        with self._lock:
            if seed is not None:
                np.random.seed(seed % (2**32 - 1))
            for chunk in chunks:
                phonemes = phonemize_text_with_emotions(chunk)
                cap = min(300, max_expected_frames(phonemes))
                wav = self.engine.infer(
                    phonemes=phonemes,
                    speaker_emb=preset["speaker_emb"],
                    ref_codes=preset["codes"],
                    use_ref_codes=True,
                    temperature=0.78,
                    top_k=25,
                    top_p=0.95,
                    max_new_frames=cap,
                    repetition_penalty=1.22,
                )
                wavs.append(np.asarray(wav, dtype=np.float32).reshape(-1))

        joined = join_audio_chunks(wavs, self.sample_rate, silence_ps=gaps_to_silence(gaps))
        return np.asarray(joined, dtype=np.float32).reshape(-1), self.sample_rate


class ZeroTTSOnnxBackend:
    """Direct ONNX Runtime backend for ZeroTTS (GPU CUDA when available, safe CPU fallback)."""

    def __init__(
        self,
        models_dir: Path,
        threads: int = DEFAULT_LOCAL_THREADS,
        *,
        use_cuda: bool | None = None,
    ):
        from zerotts.synthesizer import ZeroTTS

        model_dir = models_dir / "ZeroTTS"
        if not (model_dir / "onnx" / "prefix_step.onnx").is_file():
            raise FileNotFoundError(f"Thiếu mô hình ZeroTTS ONNX tại {model_dir}")

        self._lock = threading.Lock()
        want_cuda = local_tts_uses_cuda("zerotts") if use_cuda is None else bool(use_cuda)
        providers = build_onnx_providers(
            want_cuda,
            gpu_mem_limit_mb=onnx_gpu_mem_limit_mb(
                "LOCAL_TTS_GPU_MEM_LIMIT_MB", default_mb=DEFAULT_LOCAL_TTS_GPU_MEM_LIMIT_MB
            ),
        )
        try:
            self._model = ZeroTTS(
                model_dir=model_dir,
                providers=providers,
                intra_op_num_threads=threads,
                warmup=True,
            )
        except Exception as exc:
            if not want_cuda:
                raise
            print(f"[tts-local] Không thể khởi tạo ZeroTTS trên GPU CUDA ({exc}) — chuyển về CPU.")
            want_cuda = False
            self._model = ZeroTTS(
                model_dir=model_dir,
                providers=["CPUExecutionProvider"],
                intra_op_num_threads=threads,
                warmup=True,
            )

        prefix_sess = getattr(self._model, "prefix_step_sess", None)
        get_providers = getattr(prefix_sess, "get_providers", None)
        if want_cuda and callable(get_providers):
            self.uses_cuda = "CUDAExecutionProvider" in set(get_providers())
        else:
            self.uses_cuda = want_cuda

        device_label = "GPU CUDA" if self.uses_cuda else f"CPU ({threads} luồng)"
        print(f"[tts-local] Đã nạp mô hình ZeroTTS trên {device_label}.")
        self.sample_rate = int(getattr(self._model, "sample_rate", 48_000))
        self._available_voices = set(self._model.list_voices())

    def synthesize_waveform(
        self, text: str, voice_name: str, *, seed: int | None = None
    ) -> tuple[np.ndarray, int]:
        if voice_name not in self._available_voices:
            raise ValueError(
                f"Không tìm thấy giọng ZeroTTS '{voice_name}'. "
                f"Có sẵn: {sorted(self._available_voices)}"
            )
        words = _word_count(text)
        # 12.5 frames/sec: cap runaway decoding while leaving generous room for natural phrasing.
        max_frames = max(48, min(500, int(words * 12 + 45)))
        with self._lock:
            if seed is not None:
                np.random.seed(seed % (2**32 - 1))
            audio = self._model.synthesize(
                text,
                voice=voice_name,
                max_frames=max_frames,
                audio_repetition_penalty=1.25,
            )
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.reshape(-1)
        return arr, self.sample_rate


_BACKEND_LOCK = threading.Lock()
_BACKEND_CACHE: dict[tuple[str, str, bool], LocalTTSBackend] = {}


def get_local_tts_backend(engine_kind: str, models_dir: Path | None = None) -> LocalTTSBackend:
    """Return a cached, thread-safe ONNX backend instance for `vieneu` or `zerotts`."""
    resolved_dir = resolve_models_dir(models_dir).resolve()
    want_cuda = local_tts_uses_cuda(engine_kind)
    cache_key = (engine_kind, str(resolved_dir), want_cuda)
    with _BACKEND_LOCK:
        cached = _BACKEND_CACHE.get(cache_key)
        if cached is not None:
            return cached
        threads = local_tts_threads()
        if engine_kind == "vieneu":
            backend: LocalTTSBackend = VieNeuOnnxBackend(resolved_dir, threads=threads)
        elif engine_kind == "zerotts":
            backend = ZeroTTSOnnxBackend(resolved_dir, threads=threads, use_cuda=want_cuda)
        else:
            raise ValueError(f"Engine TTS cục bộ không hỗ trợ: {engine_kind}")
        _BACKEND_CACHE[cache_key] = backend
        return backend


def clear_local_tts_cache() -> None:
    """Reset the in-process ONNX backend cache (used in tests)."""
    with _BACKEND_LOCK:
        _BACKEND_CACHE.clear()


def _base_seed(voice_id: str, text: str) -> int:
    digest = hashlib.blake2b(f"{voice_id}|{text}".encode(), digest_size=4).digest()
    return int.from_bytes(digest, "big")


def _write_pcm16_wav(audio: np.ndarray, sample_rate: int, output_path: Path) -> None:
    import soundfile as sf

    output_path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(np.asarray(audio, dtype=np.float32).reshape(-1), -1.0, 1.0)
    sf.write(str(output_path), clipped, sample_rate, subtype="PCM_16")


class LocalViTTSSynthesizer:
    """Adapter compatible with `speech_synthesis.synthesize_pass` for offline Vietnamese voices."""

    _handles_own_retries = True

    def __init__(
        self,
        voice: str,
        language: str = "vi",
        rate_percent: int = 0,
        pitch_hz: int = 0,
        *,
        models_dir: Path | None = None,
        backend: LocalTTSBackend | None = None,
        max_anomaly_retries: int = MAX_ANOMALY_RETRIES,
    ):
        spec = local_voice_spec(voice)
        if spec is None:
            raise ValueError(f"Giọng '{voice}' không thuộc nhóm giọng offline Tiếng Việt.")
        if language != "vi":
            raise ValueError("Giọng offline VieNeu/ZeroTTS chỉ hỗ trợ tiếng Việt.")
        self.spec: LocalVoiceSpec = spec
        self.voice = spec.id
        self.engine_kind = spec.engine
        self.language = language
        self.rate_percent = rate_percent
        self.pitch_hz = pitch_hz
        self._models_dir = models_dir
        self._backend = backend
        self._max_anomaly_retries = max(0, int(max_anomaly_retries))

    def __enter__(self) -> LocalViTTSSynthesizer:
        if self._backend is None:
            self._backend = get_local_tts_backend(self.engine_kind, self._models_dir)
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def _ensure_backend(self) -> LocalTTSBackend:
        if self._backend is None:
            self._backend = get_local_tts_backend(self.engine_kind, self._models_dir)
        return self._backend

    def synthesize(self, text: str, output_path: Path) -> Path:
        prepared = prepare_vietnamese_tts_text(text)
        if not prepared:
            raise ValueError("Đoạn thoại rỗng sau khi chuẩn hóa cho TTS offline.")

        backend = self._ensure_backend()
        seed0 = _base_seed(self.spec.id, prepared)
        best_audio: np.ndarray | None = None
        best_sr = int(getattr(backend, "sample_rate", 48_000))
        best_penalty = float("inf")
        best_reason: str | None = None

        total_attempts = 1 + self._max_anomaly_retries
        for attempt in range(total_attempts):
            seed = seed0 + attempt * 7919
            audio, sr = backend.synthesize_waveform(prepared, self.spec.model_voice, seed=seed)
            reason = detect_audio_anomaly(audio, sr, prepared)
            penalty = _take_penalty(audio, sr, prepared, reason)
            if penalty < best_penalty:
                best_audio = audio
                best_sr = sr
                best_penalty = penalty
                best_reason = reason
            if reason is None:
                break
            if attempt + 1 < total_attempts:
                print(
                    f"[tts] Giọng offline {self.spec.name} phát hiện bất thường ({reason}), "
                    f"thử lại lần {attempt + 2}/{total_attempts}..."
                )

        if best_audio is None or best_reason in {"empty_or_non_finite", "silent"}:
            raise RuntimeError(
                f"Giọng offline {self.spec.name} không tạo được âm thanh hợp lệ ({best_reason})."
            )

        trimmed = _trim_edge_silence(best_audio, best_sr)
        _write_pcm16_wav(trimmed, best_sr, Path(output_path))
        return Path(output_path)


def _wav_to_mp3_bytes(wav_path: Path, voice_filter: str | None = None) -> bytes:
    audio_args = ["-af", f"{voice_filter},{FINAL_LIMITER}"] if voice_filter else []
    mp3_path = wav_path.with_suffix(".preview.mp3")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(wav_path), *audio_args, "-b:a", "128k", str(mp3_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return mp3_path.read_bytes()
    finally:
        mp3_path.unlink(missing_ok=True)


def synthesize_sample_with_engine(
    language: str,
    voice: str | None = None,
    rate_percent: int = 0,
    pitch_hz: int = 0,
    *,
    text: str | None = None,
    engine: str = "auto",
    broadcast_mastering: bool = True,
) -> tuple[bytes, str]:
    """Tạo mẫu nghe thử MP3 hoàn toàn bằng giọng Tiếng Việt offline trên máy."""
    normalized = normalize_local_voice_id(voice)
    resolved_voice = normalized if is_local_voice(normalized) else DEFAULT_LOCAL_ZEROTTS_VOICE
    local_engine = local_voice_engine(resolved_voice) or "zerotts"
    if language != "vi" or engine not in {"auto", local_engine}:
        raise ValueError("Giọng offline chỉ hỗ trợ nghe thử trực tiếp bằng tiếng Việt.")

    voice_filter = preset_voice_filter(resolved_voice) if broadcast_mastering else None
    sample_text = text or SAMPLE_SENTENCE_VI
    with tempfile.TemporaryDirectory() as folder:
        tmp_wav = Path(folder) / "sample.wav"
        with LocalViTTSSynthesizer(
            voice=resolved_voice,
            language="vi",
            rate_percent=rate_percent,
            pitch_hz=pitch_hz,
        ) as local_tts:
            local_tts.synthesize(sample_text, tmp_wav)
        sample_filter = voice_filter
        if rate_percent:
            tempo = max(0.5, min(2.0, 1.0 + rate_percent * 0.01))
            tempo_filter = f"atempo={tempo:.3f}"
            sample_filter = f"{tempo_filter},{sample_filter}" if sample_filter else tempo_filter
        return _wav_to_mp3_bytes(tmp_wav, sample_filter), local_engine


def synthesize_sample(
    language: str,
    voice: str | None = None,
    rate_percent: int = 0,
    pitch_hz: int = 0,
    *,
    text: str | None = None,
) -> bytes:
    audio, _ = synthesize_sample_with_engine(
        language, voice, rate_percent, pitch_hz, text=text
    )
    return audio
