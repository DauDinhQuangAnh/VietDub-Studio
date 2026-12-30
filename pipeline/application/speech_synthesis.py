"""Tổng hợp giọng đọc lồng tiếng hoàn toàn cục bộ trên máy (ZeroTTS & VieNeu v3 Turbo ONNX)."""

from __future__ import annotations

import hashlib
import shutil
import time
import wave
from collections.abc import Callable
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pipeline.application.pronunciation import apply_pronunciation
from pipeline.application.stage_cache import atomic_write, file_hash
from pipeline.domain.local_voices import (
    DEFAULT_LOCAL_ZEROTTS_VOICE,
    LOCAL_ENGINES,
    is_local_voice,
    local_voice_engine,
    local_voice_spec,
    normalize_local_voice_id,
)
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.gpu_guard import gpu_slot
from pipeline.infrastructure.local_vi_tts import (
    LOCAL_TTS_PROFILE,
    LocalViTTSSynthesizer,
    local_tts_uses_cuda,
)
from pipeline.infrastructure.resource_guard import cpu_heavy_slot
from pipeline.infrastructure.vieneu_tts import VieNeuCloneSynthesizer

if TYPE_CHECKING:
    from pipeline.application.dubbing_workflow import DubRenderOptions

MAX_SYNTHESIZE_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 0.6
ERROR_LOG_CHARS = 160
CANCELLED_MESSAGE = "Tác vụ đã bị hủy trong quá trình lồng tiếng."


@dataclass(frozen=True)
class Providers:
    clone: Callable = VieNeuCloneSynthesizer
    local: Callable = LocalViTTSSynthesizer


def rendered_voice_label(engine: str, voices, language: str, rate: int, pitch: int) -> str:
    if engine == "clone":
        return "Giọng cá nhân"
    labels = set()
    engine_name = LOCAL_ENGINES.get(engine, engine)
    for voice in set(voices):
        spec = local_voice_spec(voice)
        labels.add(
            f"{spec.name} ({engine_name})" if spec is not None else f"{voice} ({engine_name})"
        )
    return ", ".join(sorted(labels))


def engine_order(use_cloned_voice, voice_by_speaker, segments, *, prefer_quality=False):
    del segments, prefer_quality
    if use_cloned_voice:
        return ["clone"]

    local_engines = {
        eng
        for v in voice_by_speaker.values()
        if (eng := local_voice_engine(v if isinstance(v, str) else None)) is not None
    }
    if not local_engines:
        default_engine = local_voice_engine(DEFAULT_LOCAL_ZEROTTS_VOICE) or "zerotts"
        return [default_engine]
    if len(local_engines) > 1 or any(
        not is_local_voice(v if isinstance(v, str) else None) for v in voice_by_speaker.values()
    ):
        raise ValueError("Hãy chọn cùng một nhóm giọng offline cho toàn bộ video.")
    return [next(iter(local_engines))]


def _clean_text_for_speech(text: str) -> str:
    """Bỏ ngắt dòng hiển thị phụ đề trước khi đưa câu vào TTS để giọng đọc liền mạch."""
    return " ".join(text.split())


def valid_audio(path):
    try:
        with wave.open(str(path), "rb") as stream:
            frames = stream.getnframes()
            return (
                frames > 0
                and len(stream.readframes(frames))
                == frames * stream.getsampwidth() * stream.getnchannels()
            )
    except (OSError, EOFError, wave.Error):
        return False


def cache_audio(src, dst):
    if valid_audio(src):
        atomic_write(dst, src)
        atomic_write(dst.with_suffix(".sha256"), file_hash(src).encode())


def cached_audio(path):
    checksum = path.with_suffix(".sha256")
    try:
        return valid_audio(path) and (
            not checksum.exists() or file_hash(path) == checksum.read_text()
        )
    except (ValueError, OSError):
        return False


def _synthesize_with_retry(tts: object, text: str, output_path: Path) -> bool:
    attempts = 1 if getattr(tts, "_handles_own_retries", False) else MAX_SYNTHESIZE_ATTEMPTS
    for attempt in range(1, attempts + 1):
        try:
            tts.synthesize(text, output_path)
            return True
        except Exception as exc:
            if attempt == attempts:
                detail = " ".join(f"{type(exc).__name__}: {exc}".split())[:ERROR_LOG_CHARS]
                print(f"[dub] Bỏ qua câu lỗi ({detail}).")
                return False
            time.sleep(RETRY_BACKOFF_SECONDS)
    return False


def synthesize_pass(
    providers: Providers,
    engine: str,
    segments: list[SubtitleSegment],
    target_language: str,
    options: DubRenderOptions,
    voice_by_speaker: dict[str | None, str],
    segment_dir: Path,
    cache_dir: Path,
    abort_on_failure: bool,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[list[tuple[int, SubtitleSegment, Path]], bool]:
    """Chạy 1 lượt TTS đồng nhất hoàn toàn cục bộ cho toàn bộ video."""
    use_cloned_voice = engine == "clone"
    raw_clips: list[tuple[int, SubtitleSegment, Path]] = []

    with ExitStack() as stack:
        if use_cloned_voice or local_tts_uses_cuda(engine):
            stack.enter_context(gpu_slot())
        else:
            stack.enter_context(cpu_heavy_slot(cancel_check=cancel_check))
        synthesizers: dict[str, object] = {}
        clone_key = file_hash(options.custom_voice_ref_audio) if use_cloned_voice else None
        cloned_tts = (
            stack.enter_context(providers.clone(options.custom_voice_ref_audio))
            if use_cloned_voice and options.custom_voice_ref_audio is not None
            else None
        )
        entries: list[tuple[int, SubtitleSegment, str, str, object, Path, Path]] = []
        for i, seg in enumerate(segments):
            text = _clean_text_for_speech(seg.text)
            if options.pronunciation:
                text = apply_pronunciation(text, options.pronunciation)
            if not text:
                continue

            if cloned_tts is not None:
                tts = cloned_tts
                seg_voice = f"clone:{clone_key}"
                cache_profile = f"{options.rate_percent}|{options.pitch_hz}"
            else:
                raw_v = normalize_local_voice_id(voice_by_speaker.get(seg.speaker))
                if not is_local_voice(raw_v):
                    raw_v = DEFAULT_LOCAL_ZEROTTS_VOICE
                seg_voice = raw_v or DEFAULT_LOCAL_ZEROTTS_VOICE
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.local(
                            voice=seg_voice,
                            language=target_language,
                            rate_percent=options.rate_percent,
                            pitch_hz=options.pitch_hz,
                        )
                    )
                tts = synthesizers[seg_voice]
                # Adaptive pacing điều chỉnh tốc độ ở bước ghép track nên đổi rate_percent
                # vẫn tái sử dụng được clip ONNX đã sinh trong tts_cache.
                cache_profile = LOCAL_TTS_PROFILE

            raw_clip = segment_dir / f"{i:05d}_raw.wav"
            cache_key = hashlib.md5(
                f"{engine}|{text}|{seg_voice}|{cache_profile}".encode()
            ).hexdigest()
            cached_file = cache_dir / f"{cache_key}.wav"
            entries.append((i, seg, text, seg_voice, tts, raw_clip, cached_file))

        ready_indices: set[int] = set()
        uncached_by_voice: dict[str, list[tuple[int, str, object, Path, Path]]] = {}
        for i, _seg, text, seg_voice, tts, raw_clip, cached_file in entries:
            if cached_audio(cached_file):
                shutil.copy(cached_file, raw_clip)
                ready_indices.add(i)
            else:
                uncached_by_voice.setdefault(seg_voice, []).append(
                    (i, text, tts, raw_clip, cached_file)
                )

        total_entries = len(entries)
        cached_count = len(ready_indices)
        uncached_count = total_entries - cached_count
        print(
            f"[tts] Bắt đầu tổng hợp giọng đọc ({engine}): {total_entries} câu "
            f"({cached_count} từ cache, {uncached_count} cần tạo mới)..."
        )
        for _seg_voice, group in uncached_by_voice.items():
            for step_no, (i_idx, txt, tts_obj, clip_p, cache_p) in enumerate(group, start=1):
                if cancel_check is not None and cancel_check():
                    raise RuntimeError(CANCELLED_MESSAGE)
                ok = _synthesize_with_retry(tts_obj, txt, clip_p)
                if not ok:
                    if abort_on_failure:
                        return [], False
                    continue
                ready_indices.add(i_idx)
                with suppress(OSError):
                    cache_audio(clip_p, cache_p)
                if step_no % 5 == 0 or step_no == len(group):
                    print(
                        f"[tts] Đã tạo giọng ({engine}): {len(ready_indices)}/{total_entries} câu"
                    )

        for i, seg, _, _, _, raw_clip, _ in entries:
            if i in ready_indices:
                raw_clips.append((i, seg, raw_clip))

    if not entries or len(raw_clips) != len(entries):
        if abort_on_failure:
            return [], False
        raise RuntimeError("Thiếu đoạn âm thanh lồng tiếng.")
    return raw_clips, True
