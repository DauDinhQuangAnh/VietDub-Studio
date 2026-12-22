from __future__ import annotations

import hashlib
import os
import random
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
from pipeline.domain.local_voices import (
    LOCAL_ENGINES,
    is_local_voice,
    local_voice_engine,
    local_voice_spec,
    normalize_local_voice_id,
)
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.domain.voice_profiles import HTX_CLEAR_VOICE, clear_target_hz
from pipeline.infrastructure.edge_tts import (
    EDGE_BATCH_SIZE,
    EDGE_GATE,
    EDGE_VOICE_PROFILE,
    EdgeTTSSynthesizer,
    edge_voice_for,
    resolve_voice_profile,
)
from pipeline.infrastructure.gemini_translator import resolve_gemini_api_keys
from pipeline.infrastructure.gemini_tts import (
    GEMINI_TTS_PROFILE,
    GeminiTTSSynthesizer,
    plan_tts_batches,
    resolve_gemini_voice,
)
from pipeline.infrastructure.gpu_guard import gpu_slot
from pipeline.infrastructure.gtts_tts import GTTS_TONE_PROFILE, GoogleTranslateTTSSynthesizer
from pipeline.infrastructure.local_vi_tts import LOCAL_TTS_PROFILE, LocalViTTSSynthesizer
from pipeline.infrastructure.resource_guard import cpu_heavy_slot
from pipeline.infrastructure.vieneu_tts import VieNeuCloneSynthesizer

if TYPE_CHECKING:
    from pipeline.application.dubbing_workflow import DubRenderOptions

MAX_SYNTHESIZE_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 0.6
# Edge TTS: chua tao duoc cau MOI nao sau chung nay giay (gom ca cac lan thu lai) thi coi nhu
# Microsoft dang chan giong nay va chuyen engine, khong treo job.
EDGE_PROBE_BUDGET_SEC = 35.0
# So cau lien tiep loi (moi cau da thu lai trong adapter) truoc khi bo Edge.
EDGE_MAX_CONSECUTIVE_FAILS = 3
# 2 cau lien tiep loi: ha con 1 ket noi va nghi chung nay giay (co jitter) roi moi thu tiep.
EDGE_COOLDOWN_SEC = 4.0
# Nghi ngan (co jitter) giua 2 ket noi Edge lien tiep.
EDGE_PAUSE_SEC = 0.25
# Gemini TTS mien phi chi ~3 request/phut: mac dinh chi dung lam du phong cho video ngan.
GEMINI_TTS_MAX_SEGMENTS = 35
ERROR_LOG_CHARS = 160
# Gemini TTS: 2 nhom lien tiep tach khong duoc thi doc tung cau (do ton quota).
GEMINI_BATCH_MAX_FAILURES = 2

# Dong ho/sleep tach rieng de test gia lap thoi gian.
_now = time.monotonic
_sleep = time.sleep


def _pause(seconds: float) -> None:
    _sleep(seconds * random.uniform(0.8, 1.2))


def _gemini_tts_max_segments() -> int:
    try:
        return max(0, int(os.environ.get("GEMINI_TTS_MAX_SEGMENTS", GEMINI_TTS_MAX_SEGMENTS)))
    except ValueError:
        return GEMINI_TTS_MAX_SEGMENTS


@dataclass(frozen=True)
class Providers:
    edge: Callable = EdgeTTSSynthesizer
    clone: Callable = VieNeuCloneSynthesizer
    gtts: Callable = GoogleTranslateTTSSynthesizer
    gemini: Callable = GeminiTTSSynthesizer
    local: Callable = LocalViTTSSynthesizer


def rendered_voice_label(engine: str, voices, language: str, rate: int, pitch: int) -> str:
    if engine == "clone":
        return "Giọng cá nhân"
    labels = set()
    for voice in set(voices):
        if engine in LOCAL_ENGINES:
            spec = local_voice_spec(voice)
            labels.add(
                f"{spec.name} ({LOCAL_ENGINES[engine]})"
                if spec is not None
                else f"{voice} ({LOCAL_ENGINES[engine]})"
            )
        elif engine == "gtts" and voice == HTX_CLEAR_VOICE:
            labels.add(f"HTX Clear · {clear_target_hz(pitch)} Hz")
        elif engine == "gtts":
            scale = resolve_voice_profile(voice, rate, pitch)[3]
            labels.add(f"{language} · {scale:.3f}×")
        elif engine == "gemini":
            labels.add(resolve_gemini_voice(voice))
        elif engine == "edge":
            labels.add(resolve_voice_profile(edge_voice_for(voice, language), rate, pitch)[0])
    return ", ".join(sorted(labels))


def engine_order(use_cloned_voice, voice_by_speaker, segments, *, prefer_quality=False):
    preferred = os.environ.get("TTS_ENGINE", "auto").strip().lower()
    has_gemini_voice = any(
        isinstance(v, str) and v.startswith("gemini:") for v in voice_by_speaker.values()
    )
    local_engines = {
        eng
        for v in voice_by_speaker.values()
        if (eng := local_voice_engine(v if isinstance(v, str) else None)) is not None
    }

    if use_cloned_voice:
        engine_chain = ["clone"]
    elif local_engines:
        if len(local_engines) > 1 or any(
            not is_local_voice(v if isinstance(v, str) else None) for v in voice_by_speaker.values()
        ):
            raise ValueError("Hãy chọn cùng một nhóm giọng offline cho toàn bộ video.")
        engine_chain = [next(iter(local_engines))]
    elif HTX_CLEAR_VOICE in voice_by_speaker.values():
        # Named profile, not a fallback: its timbre relies on the same Vietnamese source.
        engine_chain = ["gtts"]
    elif has_gemini_voice:
        engine_chain = ["gemini", "edge", "gtts"]
    elif preferred in {"gtts", "gemini", "edge"}:
        engine_chain = [preferred]
    else:
        # Chuoi giong NAM: Edge NamMinh -> Gemini TTS (giong nam Studio, xoay khoa chinh/du
        # phong) -> gTTS (da ha tong ve dai nam, xem resolve_voice_profile). Gemini TTS mien phi
        # ~3 RPM nen mac dinh chi du phong cho clip <= 35 cau (doi qua GEMINI_TTS_MAX_SEGMENTS).
        has_gemini_key = bool(resolve_gemini_api_keys())
        use_gemini_fallback = has_gemini_key and (
            prefer_quality or len(segments) <= _gemini_tts_max_segments()
        )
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
                detail = " ".join(f"{type(exc).__name__}: {exc}".split())[:ERROR_LOG_CHARS]
                print(f"[dub] Bỏ qua câu lỗi ({detail}).")
                return False
            time.sleep(RETRY_BACKOFF_SECONDS)
    return False


CANCELLED_MESSAGE = "Tác vụ đã bị hủy trong quá trình lồng tiếng."


def _synthesize_edge_group(
    group: list[tuple[int, str, object, Path, Path]],
    ready_indices: set[int],
    total_entries: int,
    cancel_check: Callable[[], bool] | None,
    abort_on_failure: bool,
) -> bool:
    """Tong hop 1 nhom cau Edge TTS (cung giong); False = nen bo Edge, chuyen engine du phong.

    - Dang tham do (chua co cau MOI nao thanh cong): het EDGE_PROBE_BUDGET_SEC hoac
      EDGE_MAX_CONSECUTIVE_FAILS cau lien tiep loi thi ket luan Edge chet. Adapter cung dung thu
      lai khi vuot moc nay (`deadline`), nen tong thoi gian cho Edge sap chi ~35-40 giay.
    - Che do gop nhom loi khong tinh vao bo dem dung som; nhom dau tien loi -> doc tung cau.
    - 2 cau lien tiep loi: ha con 1 ket noi + nghi EDGE_COOLDOWN_SEC truoc khi ket luan.
    """
    tts = group[0][2]
    synths = list({id(item[2]): item[2] for item in group}.values())
    started = _now()
    deadline = started + EDGE_PROBE_BUDGET_SEC
    fresh_ok = 0
    streak = 0
    failed: list[tuple[int, str, object, Path, Path]] = []

    def set_deadline(value: float | None) -> None:
        for synth in synths:
            if hasattr(synth, "deadline"):
                synth.deadline = value

    def check_cancel() -> None:
        if cancel_check is not None and cancel_check():
            raise RuntimeError(CANCELLED_MESSAGE)

    def commit(items) -> None:
        nonlocal fresh_ok, streak
        if fresh_ok == 0:
            set_deadline(None)  # Edge con song: cac cau sau duoc thu lai day du
        fresh_ok += len(items)
        streak = 0
        for i_idx, _, _, clip_p, cache_p in items:
            ready_indices.add(i_idx)
            with suppress(OSError):
                cache_audio(clip_p, cache_p)

    def try_batch(items, attempts: int) -> bool:
        try:
            pairs = [(txt, clip_p) for _, txt, _, clip_p, _ in items]
            return bool(tts.synthesize_batch(pairs, attempts=attempts))
        except Exception:
            return False

    def give_up_reason() -> str | None:
        if fresh_ok == 0:
            if streak >= EDGE_MAX_CONSECUTIVE_FAILS or _now() >= deadline:
                return (
                    f"[tts] Edge TTS không tạo được câu nào sau {_now() - started:.0f} giây "
                    f"thăm dò ({len(failed)} câu lỗi, xem lý do ở dòng lỗi phía trên) -> "
                    "chuyển sang giọng nam dự phòng."
                )
            return None
        tried = fresh_ok + len(failed)
        if streak >= EDGE_MAX_CONSECUTIVE_FAILS or (
            len(failed) >= 6 and tried >= 8 and len(failed) > fresh_ok
        ):
            return (
                f"[tts] Edge TTS lỗi quá nhiều ({len(failed)}/{tried} câu) -> "
                "dừng sớm để chuyển sang giọng dự phòng ổn định."
            )
        return None

    def run_single(item) -> bool:
        """Doc 1 cau; False neu nen bo Edge."""
        nonlocal streak
        check_cancel()
        _pause(EDGE_PAUSE_SEC)
        if _synthesize_with_retry(item[2], item[1], item[3]):
            commit([item])
            return True
        failed.append(item)
        streak += 1
        reason = give_up_reason() if abort_on_failure else None
        if reason:
            print(reason)
            return False
        if streak >= 2:
            EDGE_GATE.throttle()
            if fresh_ok or _now() + EDGE_COOLDOWN_SEC < deadline:
                print(
                    f"[tts] Edge TTS lỗi {streak} câu liên tiếp -> giữ 1 kết nối, "
                    f"nghỉ {EDGE_COOLDOWN_SEC:.0f} giây rồi thử tiếp."
                )
                _pause(EDGE_COOLDOWN_SEC)
        return True

    if abort_on_failure:
        set_deadline(deadline)
    try:
        chunks = [
            group[start : start + EDGE_BATCH_SIZE]
            for start in range(0, len(group), EDGE_BATCH_SIZE)
        ]
        batch_enabled = True
        batch_fails = 0
        for c_idx, chunk in enumerate(chunks):
            check_cancel()
            if c_idx:
                _pause(EDGE_PAUSE_SEC)
            pending = [chunk]
            if batch_enabled:
                if try_batch(chunk, 2 if fresh_ok else 1):
                    commit(chunk)
                    print(
                        f"[tts] Đã tạo giọng nhóm {c_idx + 1}/{len(chunks)} "
                        f"({len(ready_indices)} câu sẵn sàng)"
                    )
                    continue
                batch_fails += 1
                if fresh_ok == 0 or batch_fails >= 2:
                    batch_enabled = False
                    print(
                        "[tts] Edge TTS không ổn định ở chế độ gộp nhóm -> đọc từng câu "
                        "(không tính vào giới hạn dừng sớm)."
                    )
                elif len(chunk) >= 4:
                    half = len(chunk) // 2
                    pending = [chunk[:half], chunk[half:]]
            for sub in pending:
                if batch_enabled and len(sub) > 1 and sub is not chunk:
                    _pause(EDGE_PAUSE_SEC)
                    if try_batch(sub, 1):
                        commit(sub)
                        continue
                for item in sub:
                    if not run_single(item):
                        return False
            print(
                f"[tts] Đã tạo giọng nhóm {c_idx + 1}/{len(chunks)} "
                f"({len(ready_indices)} câu sẵn sàng)"
            )

        # Hoi phuc cuoi chi khi Edge dang on dinh va chi rot le te (<= 30%).
        if failed and abort_on_failure and len(failed) / max(1, total_entries) > 0.30:
            print(
                f"[tts] Edge TTS lỗi {len(failed)}/{total_entries} câu (quá 30%) -> "
                "chuyển sang giọng dự phòng."
            )
            return False
        still_failed = failed
        for round_no in range(1, 3):
            if not still_failed:
                break
            print(
                f"[tts] Đang khôi phục {len(still_failed)} câu bị ngắt kết nối "
                f"(vòng {round_no}/2) để giữ 100% giọng Neural chuẩn..."
            )
            _pause(3.5 * round_no)
            failed, streak = [], 0
            for item in still_failed:
                if not run_single(item):
                    return False
            still_failed = failed
        return not (abort_on_failure and still_failed)
    finally:
        set_deadline(None)


def _synthesize_gemini_group(
    group: list[tuple[int, str, object, Path, Path]],
    ready_indices: set[int],
    total_entries: int,
    cancel_check: Callable[[], bool] | None,
    abort_on_failure: bool,
) -> bool:
    """Gemini TTS doc lien tung nhom <= 5 cau trong 1 request (cung 1 hoi doc -> cung 1 chat
    giong, it request hon 5 lan), tach theo khoang lang; nhom tach khong chac chan thi doc
    tung cau (van cung chi dan phong cach + temperature/seed + model da khoa).
    Tra ve False khi phai bo engine (abort_on_failure va co cau loi)."""
    tts = group[0][2]
    can_batch = getattr(tts, "can_batch", lambda: True)
    batch_failures = 0
    for start, end in plan_tts_batches([item[1] for item in group]):
        if cancel_check is not None and cancel_check():
            raise RuntimeError(CANCELLED_MESSAGE)
        chunk = group[start:end]
        if len(chunk) > 1 and batch_failures < GEMINI_BATCH_MAX_FAILURES and can_batch():
            if tts.synthesize_batch([(item[1], item[3]) for item in chunk]):
                batch_failures = 0
                for i_idx, _txt, _tts, clip_p, cache_p in chunk:
                    ready_indices.add(i_idx)
                    with suppress(OSError):
                        cache_audio(clip_p, cache_p)
                print(f"[tts] Đã tạo giọng (gemini): {len(ready_indices)}/{total_entries} câu")
                continue
            batch_failures += 1
            if batch_failures == GEMINI_BATCH_MAX_FAILURES:
                print(
                    "[tts] Gemini TTS: gộp nhóm không tách được liên tiếp -> đọc từng câu "
                    "cho phần còn lại (vẫn khóa cùng chỉ dẫn giọng và model)."
                )
        for i_idx, txt, tts_obj, clip_p, cache_p in chunk:
            if cancel_check is not None and cancel_check():
                raise RuntimeError(CANCELLED_MESSAGE)
            if not _synthesize_with_retry(tts_obj, txt, clip_p):
                if abort_on_failure:
                    return False
                continue
            ready_indices.add(i_idx)
            with suppress(OSError):
                cache_audio(clip_p, cache_p)
        print(f"[tts] Đã tạo giọng (gemini): {len(ready_indices)}/{total_entries} câu")
    return True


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
        elif engine in LOCAL_ENGINES:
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
            elif engine == "gtts":
                raw_v = voice_by_speaker[seg.speaker]
                _, _, _, gtts_pitch, gtts_speed = resolve_voice_profile(
                    raw_v, options.rate_percent, options.pitch_hz
                )
                seg_voice = f"gtts:{target_language}:{gtts_pitch:.3f}:{gtts_speed:.3f}"
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.gtts(
                            language=target_language,
                            pitch_scale=gtts_pitch,
                            speed_scale=gtts_speed,
                        )
                    )
                tts = synthesizers[seg_voice]
                cache_profile = f"{GTTS_TONE_PROFILE}|{gtts_pitch:.3f}|{gtts_speed:.3f}"
            elif engine in LOCAL_ENGINES:
                raw_v = (
                    normalize_local_voice_id(voice_by_speaker[seg.speaker])
                    or voice_by_speaker[seg.speaker]
                )
                seg_voice = raw_v
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.local(
                            voice=raw_v,
                            language=target_language,
                            rate_percent=options.rate_percent,
                            pitch_hz=options.pitch_hz,
                        )
                    )
                tts = synthesizers[seg_voice]
                # Adaptive pacing dieu chinh toc do o buoc ghep track, nen doi rate_percent
                # van dung lai duoc clip ONNX da sinh trong tts_cache.
                cache_profile = LOCAL_TTS_PROFILE
            elif engine == "gemini":
                g_voice = resolve_gemini_voice(voice_by_speaker[seg.speaker])
                seg_voice = f"gemini:{g_voice}"
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.gemini(
                            voice=g_voice,
                            language=target_language,
                            rate_percent=options.rate_percent,
                            pitch_hz=options.pitch_hz,
                        )
                    )
                tts = synthesizers[seg_voice]
                # Tag phien ban chi dan giong: clip cu (khong khoa tong) khong bi dung lai.
                cache_profile = f"{GEMINI_TTS_PROFILE}|{options.rate_percent}|{options.pitch_hz}"
            else:
                seg_voice = voice_by_speaker[seg.speaker]
                edge_voice = edge_voice_for(seg_voice, target_language)
                resolved_voice, eff_rate, eff_pitch, _, _ = resolve_voice_profile(
                    edge_voice, options.rate_percent, options.pitch_hz
                )
                if seg_voice not in synthesizers:
                    if edge_voice != seg_voice:
                        print(
                            f"[tts] Giọng {seg_voice} chỉ Gemini đọc được -> Edge dự phòng dùng "
                            f"giọng nam {resolved_voice}."
                        )
                    synthesizers[seg_voice] = stack.enter_context(
                        providers.edge(
                            target_language,
                            voice=seg_voice,
                            rate_percent=options.rate_percent,
                            pitch_hz=options.pitch_hz,
                        )
                    )
                tts = synthesizers[seg_voice]
                cache_profile = f"{EDGE_VOICE_PROFILE}|{resolved_voice}|{eff_rate}|{eff_pitch}"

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

        # 2. Tong hop cac cau chua cache: Edge TTS gop nhom 5 cau tuan tu (SentenceBoundary),
        # tham do + thu lai co backoff trong _synthesize_edge_group; gTTS chay 4 luong.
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
                if not _synthesize_edge_group(
                    group, ready_indices, total_entries, cancel_check, abort_on_failure
                ):
                    return [], False
            elif engine == "gemini" and hasattr(sample_tts, "synthesize_batch") and len(group) > 1:
                if not _synthesize_gemini_group(
                    group, ready_indices, total_entries, cancel_check, abort_on_failure
                ):
                    return [], False
            elif engine == "gtts" and len(group) > 1:
                # Chay song song 4 luong cho gTTS + ffmpeg rubberband (tang toc ~3.5x)
                def _run_gtts_item(item):
                    i_idx, txt, tts_obj, clip_p, cache_p = item
                    if cancel_check is not None and cancel_check():
                        raise RuntimeError(CANCELLED_MESSAGE)
                    ok = _synthesize_with_retry(tts_obj, txt, clip_p)
                    return i_idx, ok, clip_p, cache_p

                workers = min(4, len(group))
                done_steps = 0
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [pool.submit(_run_gtts_item, it) for it in group]
                    for fut in as_completed(futures):
                        if cancel_check is not None and cancel_check():
                            raise RuntimeError(CANCELLED_MESSAGE)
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
