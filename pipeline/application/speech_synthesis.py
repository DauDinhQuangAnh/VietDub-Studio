from __future__ import annotations

import hashlib
import os
import shutil
import time
import wave
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pipeline.application.pronunciation import apply_pronunciation
from pipeline.application.stage_cache import atomic_write, file_hash
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.edge_tts import (
    EDGE_BATCH_SIZE,
    EdgeTTSSynthesizer,
    resolve_voice_profile,
)
from pipeline.infrastructure.gemini_translator import resolve_gemini_api_keys
from pipeline.infrastructure.gemini_tts import GeminiTTSSynthesizer, resolve_gemini_voice
from pipeline.infrastructure.gpu_guard import gpu_slot
from pipeline.infrastructure.gtts_tts import GoogleTranslateTTSSynthesizer
from pipeline.infrastructure.vieneu_tts import VieNeuCloneSynthesizer

if TYPE_CHECKING:
    from pipeline.application.dubbing_workflow import DubRenderOptions

MAX_SYNTHESIZE_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 0.6


@dataclass(frozen=True)
class Providers:
    edge: Callable = EdgeTTSSynthesizer
    clone: Callable = VieNeuCloneSynthesizer
    gtts: Callable = GoogleTranslateTTSSynthesizer
    gemini: Callable = GeminiTTSSynthesizer


def engine_order(use_cloned_voice, voice_by_speaker, segments):
    preferred = os.environ.get("TTS_ENGINE", "auto").strip().lower()
    has_gemini_voice = any(
        isinstance(v, str) and v.startswith("gemini:") for v in voice_by_speaker.values()
    )

    if use_cloned_voice:
        engine_chain = ["clone"]
    elif has_gemini_voice:
        engine_chain = ["gemini", "edge", "gtts"]
    elif preferred in {"gtts", "gemini", "edge"}:
        engine_chain = [preferred]
    else:
        # Uu tien Edge Neural TTS (vi-VN-NamMinhNeural); chi fallback sang Gemini TTS
        # cho clip ngan (<= 35 cau) de tranh bi gioi han 3 RPM mien phi (~60 phut/100 cau).
        has_gemini_key = bool(resolve_gemini_api_keys())
        use_gemini_fallback = has_gemini_key and len(segments) <= 35
        engine_chain = ["edge", "gemini", "gtts"] if use_gemini_fallback else ["edge", "gtts"]

    return engine_chain


def _clean_text_for_speech(text: str) -> str:
    """`optimize_segments()` (application/optimize.py) chen `\\n` vao text de
    ngat dong HIEN THI tren phu de (vd. toi da 42 ky tu/dong) - dua thang
    chuoi co `\\n` do vao TTS lam giong doc bi ngat quang/loi giua chung. TTS
    chi can 1 cau lien tuc, khong lien quan gi toi cach ngat dong phu de.
    """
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


def _synthesize_with_retry(tts: EdgeTTSSynthesizer, text: str, output_path: Path) -> bool:
    """Thu tong hop 1 cau thoai; khong nhan doi vong lap retry neu adapter da tu
    xu ly retry ben trong (tranh Edge TTS mat 16x timeout = 3 phut cho 1 cau).
    """
    attempts = 1 if getattr(tts, "_handles_own_retries", False) else MAX_SYNTHESIZE_ATTEMPTS
    for attempt in range(1, attempts + 1):
        try:
            tts.synthesize(text, output_path)
            return True
        except Exception as exc:
            if attempt == attempts:
                print(f"[dub] Bo qua segment sau {attempt} lan loi: {exc}")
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
    """Chay 1 luot TTS DONG NHAT 1 engine duy nhat cho toan bo video, tranh
    tinh trang giong doc bi nhay qua lai giua 2-3 engine trong cung 1 clip.
    Tra ve (danh sach clip, da_hoan_tat_khong_loi).
    """
    use_cloned_voice = engine == "clone"
    raw_clips: list[tuple[int, SubtitleSegment, Path]] = []

    with ExitStack() as stack:
        if use_cloned_voice:
            stack.enter_context(gpu_slot())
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
            elif engine == "gtts":
                raw_v = voice_by_speaker[seg.speaker]
                _, _, _, gtts_pitch, gtts_speed = resolve_voice_profile(
                    raw_v, options.rate_percent, options.pitch_hz
                )
                seg_voice = f"gtts:{target_language}:{gtts_pitch:.2f}:{gtts_speed:.2f}"
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.gtts(
                            language=target_language,
                            pitch_scale=gtts_pitch,
                            speed_scale=gtts_speed,
                        )
                    )
                tts = synthesizers[seg_voice]
                cache_profile = f"{gtts_pitch:.2f}|{gtts_speed:.2f}"
            elif engine == "gemini":
                g_voice = resolve_gemini_voice(voice_by_speaker[seg.speaker])
                seg_voice = f"gemini:{g_voice}"
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(providers.gemini(voice=g_voice))
                tts = synthesizers[seg_voice]
                cache_profile = f"{options.rate_percent}|{options.pitch_hz}"
            else:
                seg_voice = voice_by_speaker[seg.speaker]
                resolved_voice, eff_rate, eff_pitch, _, _ = resolve_voice_profile(
                    seg_voice, options.rate_percent, options.pitch_hz
                )
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.edge(
                            target_language,
                            voice=seg_voice,
                            rate_percent=options.rate_percent,
                            pitch_hz=options.pitch_hz,
                        )
                    )
                tts = synthesizers[seg_voice]
                cache_profile = f"{resolved_voice}|{eff_rate}|{eff_pitch}"

            raw_clip = segment_dir / f"{i:05d}_raw.wav"
            cache_key = hashlib.md5(
                f"{engine}|{text}|{seg_voice}|{cache_profile}".encode()
            ).hexdigest()
            cached_file = cache_dir / f"{cache_key}.wav"
            entries.append((i, seg, text, seg_voice, tts, raw_clip, cached_file))

        # 1. Phuc hoi cac cau da co trong cache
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

        # 2. Tong hop cac cau chua cache: voi Edge TTS that, gop batch gon (8 cau)
        # tuan tu bang SentenceBoundary de tranh Microsoft chan ket noi dong thoi;
        # neu 1 batch loi thi chia doi (bisect) 1 lan truoc khi roi ve tung cau.
        total_entries = len(entries)
        cached_count = len(ready_indices)
        uncached_count = total_entries - cached_count
        print(
            f"[tts] Bắt đầu tổng hợp giọng đọc ({engine}): {total_entries} câu "
            f"({cached_count} từ cache, {uncached_count} cần tạo mới)..."
        )
        for _seg_voice, group in uncached_by_voice.items():
            sample_tts = group[0][2]
            if engine == "edge" and hasattr(sample_tts, "synthesize_batch") and len(group) > 1:
                chunks = [
                    group[start : start + EDGE_BATCH_SIZE]
                    for start in range(0, len(group), EDGE_BATCH_SIZE)
                ]

                def _try_batch(ch, tts_ref=sample_tts) -> bool:
                    try:
                        return bool(
                            tts_ref.synthesize_batch([(txt, clip_p) for _, txt, _, clip_p, _ in ch])
                        )
                    except Exception:
                        return False

                def _commit_chunk(ch) -> None:
                    for i_idx, _, _, clip_p, cache_p in ch:
                        ready_indices.add(i_idx)
                        with suppress(OSError):
                            cache_audio(clip_p, cache_p)

                batch_enabled = True
                consecutive_batch_fails = 0
                failed_items: list[tuple[int, str, object, Path, Path]] = []
                consecutive_single_fails = 0

                for c_idx, chunk in enumerate(chunks):
                    if cancel_check is not None and cancel_check():
                        raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")
                    if c_idx > 0:
                        time.sleep(0.2)
                    if batch_enabled and _try_batch(chunk):
                        consecutive_batch_fails = 0
                        consecutive_single_fails = 0
                        _commit_chunk(chunk)
                        print(
                            f"[tts] Đã tạo giọng nhóm {c_idx + 1}/{len(chunks)} "
                            f"({len(ready_indices)}/{total_entries} câu)"
                        )
                        continue

                    if batch_enabled:
                        consecutive_batch_fails += 1
                        if consecutive_batch_fails >= 2:
                            batch_enabled = False
                            print(
                                "[tts] Edge TTS không ổn định ở chế độ gộp nhóm -> "
                                "chuyển thẳng sang đọc từng câu nhanh để tránh chờ lâu."
                            )

                    # Chi chia doi 1 lan neu batch chua bi tat
                    sub_chunks = (
                        [chunk[: len(chunk) // 2], chunk[len(chunk) // 2 :]]
                        if batch_enabled and len(chunk) >= 4
                        else [chunk]
                    )
                    for sub in sub_chunks:
                        if batch_enabled and len(sub) > 1:
                            time.sleep(0.3)
                            if _try_batch(sub):
                                consecutive_single_fails = 0
                                _commit_chunk(sub)
                                continue
                        for i_idx, txt, tts_obj, clip_p, cache_p in sub:
                            if cancel_check is not None and cancel_check():
                                raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")
                            time.sleep(0.25)
                            ok = _synthesize_with_retry(tts_obj, txt, clip_p)
                            if not ok:
                                consecutive_single_fails += 1
                                failed_items.append((i_idx, txt, tts_obj, clip_p, cache_p))
                                # Huy nhanh neu Microsoft dang chan/rot hang loat
                                # (tranh treo 30-45 phut thu tung cau chet).
                                total_tried = len(ready_indices) + len(failed_items)
                                too_many_fails = (
                                    len(failed_items) >= 6
                                    and total_tried >= 8
                                    and len(failed_items) > len(ready_indices)
                                )
                                if abort_on_failure and (
                                    (len(ready_indices) == 0 and consecutive_single_fails >= 3)
                                    or consecutive_single_fails >= 5
                                    or too_many_fails
                                ):
                                    print(
                                        f"[tts] Edge TTS lỗi quá nhiều "
                                        f"({len(failed_items)}/{total_tried} câu) "
                                        "-> dừng sớm để chuyển sang giọng dự phòng ổn định."
                                    )
                                    return [], False
                                continue
                            consecutive_single_fails = 0
                            ready_indices.add(i_idx)
                            with suppress(OSError):
                                cache_audio(clip_p, cache_p)
                    print(
                        f"[tts] Đã tạo giọng nhóm {c_idx + 1}/{len(chunks)} "
                        f"({len(ready_indices)}/{total_entries} câu)"
                    )

                # Vong hoi phuc cuoi chi chay khi Edge TTS dang on dinh va chi rot le te <= 30%;
                # neu da rot > 30% thi bo qua hoi phuc va chuyen engine ngay (tranh mat 30-45 phut).
                if failed_items:
                    if abort_on_failure and (len(failed_items) / max(1, total_entries)) > 0.30:
                        return [], False
                    still_failed = list(failed_items)
                    for round_no in range(1, 3):
                        if not still_failed:
                            break
                        print(
                            f"[tts] Đang khôi phục {len(still_failed)} câu bị ngắt kết nối "
                            f"(vòng {round_no}/2) để giữ 100% giọng Neural chuẩn..."
                        )
                        time.sleep(3.5 * round_no)
                        next_failed: list[tuple[int, str, object, Path, Path]] = []
                        for i_idx, txt, tts_obj, clip_p, cache_p in still_failed:
                            if cancel_check is not None and cancel_check():
                                raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")
                            if _synthesize_with_retry(tts_obj, txt, clip_p):
                                ready_indices.add(i_idx)
                                with suppress(OSError):
                                    cache_audio(clip_p, cache_p)
                            else:
                                next_failed.append((i_idx, txt, tts_obj, clip_p, cache_p))
                            time.sleep(0.5)
                        still_failed = next_failed
                    # Chi coi pass Edge that bai neu con hon 20% so cau bi loi sau hoi phuc
                    if (
                        abort_on_failure
                        and still_failed
                        and (len(still_failed) / max(1, total_entries)) > 0.20
                    ):
                        return [], False
            elif engine == "gtts" and len(group) > 1:
                # Chay song song 4 luong cho gTTS + ffmpeg rubberband (tang toc ~3.5x)
                def _run_gtts_item(item):
                    i_idx, txt, tts_obj, clip_p, cache_p = item
                    if cancel_check is not None and cancel_check():
                        raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")
                    ok = _synthesize_with_retry(tts_obj, txt, clip_p)
                    return i_idx, ok, clip_p, cache_p

                workers = min(4, len(group))
                done_steps = 0
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [pool.submit(_run_gtts_item, it) for it in group]
                    for fut in as_completed(futures):
                        if cancel_check is not None and cancel_check():
                            raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")
                        i_idx, ok, clip_p, cache_p = fut.result()
                        done_steps += 1
                        if not ok:
                            if abort_on_failure:
                                return [], False
                            continue
                        ready_indices.add(i_idx)
                        with suppress(OSError):
                            cache_audio(clip_p, cache_p)
                        if done_steps % 10 == 0 or done_steps == len(group):
                            print(
                                f"[tts] Đã tạo giọng ({engine}): "
                                f"{len(ready_indices)}/{total_entries} câu"
                            )
            else:
                for step_no, (i_idx, txt, tts_obj, clip_p, cache_p) in enumerate(group, start=1):
                    if cancel_check is not None and cancel_check():
                        raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")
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
                            f"[tts] Đã tạo giọng ({engine}): "
                            f"{len(ready_indices)}/{total_entries} câu"
                        )

        for i, seg, _, _, _, raw_clip, _ in entries:
            if i in ready_indices:
                raw_clips.append((i, seg, raw_clip))

    if not entries or len(raw_clips) != len(entries):
        if abort_on_failure:
            return [], False
        raise RuntimeError("Thiếu đoạn âm thanh lồng tiếng.")
    return raw_clips, True
