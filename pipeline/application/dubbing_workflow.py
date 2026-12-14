"""Dieu phoi long tieng (dubbing): synthesize giong doc cho tung segment DA
DICH, dat clip vao dung timeline, roi mux (ghep) vao video goc thay the
audio cu. Clip TTS dai hon khoang trong toi cau ke tiep se duoc TANG TOC CO
GIOI HAN (ffmpeg atempo, toi da MAX_TEMPO_FACTOR) de giam chong lan/troi dan
ve sau - xem _fit_target_duration. Khac voi co che stretch cu (da bo
2026-07-03 vi ep khop CUNG [start, end] lam giong nghe do): chi tang toc khi
THUC SU tran sang cau sau, va khong bao gio vuot nguong nghe tu nhien.

Mac dinh dung giong co san (edge-tts, khong clone) - neu video co
nhieu nguoi noi (`SubtitleSegment.speaker` tu diarization), TU DONG gan moi
nguoi noi 1 giong khac nhau (xem `_build_speaker_voice_map`) thay vi ca video
dung chung 1 giong. Neu `DubRenderOptions.custom_voice_ref_audio` duoc dat
(giong nguoi dung tu clone o trang "Giong cua toi" - xem HANDOFF.md muc 6p),
dung 1 giong CLONE DUY NHAT (VieNeu-TTS, tts_vieneu.py) cho TOAN BO video
thay the hoan toan co che nhieu-giong o tren. Buoc nay chay SAU buoc dich
(application/translate.py), tach rieng vi la hanh dong tuy chon nguoi dung
kich hoat tu Editor (xem worker/jobs/tasks.py: dub_job).

Sau khi mux xong, XOA toan bo `work_dir` (audio trung gian cua ca buoc
transcribe lan cac clip TTS/track am thanh tam) - chi giu lai file ket qua
trong `out_dir` (phu de + video da long tieng). Xem HANDOFF.md Phase 5b,
quyet dinh don file 2026-07-03.
"""

import hashlib
import os
import shutil
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path

from pipeline.application.pacing_engine import (
    DEFAULT_MIN_BASE_TEMPO,
    PacingPlan,
    plan_adaptive_pacing,
)
from pipeline.application.pronunciation import apply_pronunciation
from pipeline.application.quality_gate import evaluate_dub_quality, write_quality_report
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.export.subtitle_export import SubtitleStyle, to_ass
from pipeline.infrastructure.audio_mixer import (
    BackgroundMusicOptions,
    build_dub_track,
    burn_subtitles,
    mux_audio_into_video,
    prepare_bgm_track,
)
from pipeline.infrastructure.audio_timing import (
    probe_duration_seconds,
    probe_video_dimensions,
    time_stretch_to_duration,
    trim_clip_silence,
)
from pipeline.infrastructure.edge_tts import (
    EDGE_BATCH_SIZE,
    OUTPUT_SAMPLE_RATE,
    VOICE_OPTIONS,
    EdgeTTSSynthesizer,
    default_voice,
    resolve_voice_profile,
)
from pipeline.infrastructure.gemini_translator import extract_dynamic_pronunciations
from pipeline.infrastructure.gemini_tts import GeminiTTSSynthesizer, resolve_gemini_voice
from pipeline.infrastructure.gtts_tts import GoogleTranslateTTSSynthesizer
from pipeline.infrastructure.vieneu_tts import VieNeuCloneSynthesizer
from pipeline.infrastructure.vocal_separator import extract_original_instrumental

MAX_SYNTHESIZE_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 0.6

# Chi tang toc clip khi tran qua khoang trong QUA nguong nay (tranh re-encode
# vo ich cho phan tran vai chuc ms khong ai nghe thay).
FIT_TOLERANCE = 1.05
# Tran nguong tang toc nghe con tu nhien - vuot nguong nay tha chap nhan
# chong lan con lai (duoc tron cong trong build_dub_track) con hon giong doc
# nhanh bat thuong (ly do co che stretch cu bi bo, xem HANDOFF.md 2026-07-03).
MAX_TEMPO_FACTOR = 1.45


@dataclass
class DubRenderOptions:
    """Toan bo tuy chon render cua buoc long tieng - gom tu wizard Upload
    (giong/toc do/cao do o buoc Giong doc, am luong/ducking o buoc Am thanh,
    hardsub o buoc Phu de, dinh dang o buoc Xuat). Mac dinh = hanh vi cu
    (giong mac dinh, xoa tieng goc, khong hardsub, mp4).
    """

    voice: str | None = None
    rate_percent: int = 0
    pitch_hz: int = 0
    original_volume: float = 0.0  # 0 = xoa tieng goc hoan toan
    dub_volume: float = 1.0
    ducking: bool = False
    output_format: str = "mp4"  # mp4 | mkv
    burn_subtitles: bool = False
    subtitle_style: SubtitleStyle = field(default_factory=SubtitleStyle)
    render_quality: str = "balanced"  # fast | balanced | high (chi khi hardsub)
    # Tu = cach doc rieng cho TTS (vd. "SQL" -> "ét quy eo") - CHI anh huong
    # audio, khong doi phu de xuat ra. Da gop san mac dinh JSON + override
    # rieng cua job (xem application/pronunciation.py, worker/jobs/tasks.py).
    pronunciation: dict[str, str] = field(default_factory=dict)
    # Neu co, dung VieNeu-TTS (tts_vieneu.py) CLONE giong tu file audio nay
    # cho TOAN BO video thay vi edge-tts (bo qua voice/rate_percent/pitch_hz
    # va co che nhieu-giong-theo-nguoi-noi o tren - clone hien chi ho tro 1
    # giong duy nhat/video, xem HANDOFF.md muc 6p).
    custom_voice_ref_audio: Path | None = None
    speaker_voice_map: dict[str, str] = field(default_factory=dict)
    auto_pacing: bool = True
    broadcast_mastering: bool = True
    background_music: BackgroundMusicOptions | None = None
    preserve_original_music: bool = False
    original_music_volume: float = 0.95
    original_music_ducking: bool = True


def _build_synced_hardsub_segments(
    segments: list[SubtitleSegment],
    raw_clips: list[tuple[int, SubtitleSegment, Path]],
    pacing_plan: PacingPlan | None,
) -> list[SubtitleSegment]:
    """Dong bo timestamp phu de gan cung khop tung ms voi vi tri phat giong
    long tieng thuc te sau khi pacing da day/can nhip, tuyet doi khong chong
    chom len cau ke tiep.
    """
    if not raw_clips or pacing_plan is None or not pacing_plan.placements:
        return segments
    if len(pacing_plan.placements) != len(raw_clips):
        return segments

    synced: list[SubtitleSegment] = []
    placements = pacing_plan.placements
    for idx, ((_, seg, _), pl) in enumerate(zip(raw_clips, placements, strict=True)):
        start_sec = max(0.0, float(pl.start_sec))
        placed_dur = (
            float(pl.target_duration_sec)
            if pl.target_duration_sec is not None
            else float(pl.raw_duration_sec)
        )
        end_sec = start_sec + max(0.25, placed_dur)
        if idx + 1 < len(placements):
            next_start = max(start_sec + 0.15, float(placements[idx + 1].start_sec) - 0.03)
            end_sec = min(end_sec, next_start)
        synced.append(
            SubtitleSegment(
                start=start_sec,
                end=max(start_sec + 0.15, end_sec),
                text=seg.text,
                speaker=seg.speaker,
            )
        )
    return synced or segments


def _total_duration(work_dir: Path, source_video: Path) -> float:
    denoised_audio = work_dir / "audio_denoised.wav"
    if denoised_audio.exists():
        import soundfile as sf

        info = sf.info(str(denoised_audio))
        return info.frames / info.samplerate
    return probe_duration_seconds(source_video)


def _clean_text_for_speech(text: str) -> str:
    """`optimize_segments()` (application/optimize.py) chen `\\n` vao text de
    ngat dong HIEN THI tren phu de (vd. toi da 42 ky tu/dong) - dua thang
    chuoi co `\\n` do vao TTS lam giong doc bi ngat quang/loi giua chung. TTS
    chi can 1 cau lien tuc, khong lien quan gi toi cach ngat dong phu de.
    """
    return " ".join(text.split())


def _build_speaker_voice_map(
    segments: list[SubtitleSegment],
    language: str,
    voice: str | None,
    custom_map: dict[str, str] | None = None,
) -> dict[str | None, str]:
    """Gan 1 giong doc rieng cho tung nguoi noi (speaker) khac nhau trong
    video - uu tien dung `custom_map` neu nguoi dung da choi giong rieng.
    """
    custom_map = custom_map or {}
    resolved_default = voice or default_voice(language)
    other_voices = [v for v in VOICE_OPTIONS[language].values() if v != resolved_default]

    voice_by_speaker: dict[str | None, str] = {}
    for seg in segments:
        if seg.speaker in voice_by_speaker:
            continue
        if seg.speaker and seg.speaker in custom_map:
            voice_by_speaker[seg.speaker] = custom_map[seg.speaker]
        elif not voice_by_speaker:
            voice_by_speaker[seg.speaker] = resolved_default
        elif other_voices:
            index = (len(voice_by_speaker) - 1) % len(other_voices)
            voice_by_speaker[seg.speaker] = other_voices[index]
        else:
            voice_by_speaker[seg.speaker] = resolved_default
    return voice_by_speaker


def _clip_duration_seconds(path: Path) -> float:
    import soundfile as sf

    info = sf.info(str(path))
    return info.frames / info.samplerate


def _fit_target_duration(clip_duration: float, window_seconds: float) -> float | None:
    """Tinh thoi luong muc tieu de tang toc 1 clip TTS cho vua khoang trong
    toi cau ke tiep. Tra None neu khong can dung gi (clip da vua, hoac chi
    tran trong nguong FIT_TOLERANCE). Neu can tang toc qua MAX_TEMPO_FACTOR
    moi vua, chi tang toi da MAX_TEMPO_FACTOR (chap nhan chong lan con lai) -
    giu giong doc trong nguong nghe tu nhien. Ham thuan, test duoc rieng.
    """
    if window_seconds <= 0 or clip_duration <= window_seconds * FIT_TOLERANCE:
        return None
    return max(window_seconds, clip_duration / MAX_TEMPO_FACTOR)


def _fit_clips_to_timeline(
    clips: list[tuple[int, SubtitleSegment, Path]], total_duration: float
) -> list[tuple[float, Path]]:
    """Tang toc (co gioi han) cac clip TTS dai hon khoang trong den cau ke
    tiep de giam chong lan giua cac cau va troi dan ve sau trong video dai.
    Khoang trong tinh toi START cua clip ke tiep (khong ep khop [start, end]
    cua chinh segment - cau sau cach xa thi cau truoc duoc noi thong tha).
    Loi ffmpeg khi stretch chi lam mat toi uu cua 1 clip (dung ban raw),
    khong lam fail ca job.
    """
    fitted: list[tuple[float, Path]] = []
    overflow_count = 0
    for index, (i, seg, clip_path) in enumerate(clips):
        next_start = clips[index + 1][1].start if index + 1 < len(clips) else total_duration
        window = next_start - seg.start
        clip_duration = _clip_duration_seconds(clip_path)
        target = _fit_target_duration(clip_duration, window)
        if target is not None:
            fit_path = clip_path.with_name(f"{i:05d}_fit.wav")
            try:
                time_stretch_to_duration(clip_path, fit_path, target)
                clip_path = fit_path
            except Exception as exc:
                print(f"[dub] Khong tang toc duoc clip {i}: {exc}")
            if target > window:
                overflow_count += 1
        fitted.append((seg.start, clip_path))
    if overflow_count:
        print(
            f"[dub] {overflow_count} clip tran qua khung thoi gian (se duoc tron chong lan tu dong)"
        )
    return fitted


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


def _synthesize_pass(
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
        synthesizers: dict[str, object] = {}
        cloned_tts = (
            stack.enter_context(VieNeuCloneSynthesizer(options.custom_voice_ref_audio))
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
                seg_voice = f"clone:{options.custom_voice_ref_audio}"
                cache_profile = f"{options.rate_percent}|{options.pitch_hz}"
            elif engine == "gtts":
                raw_v = voice_by_speaker[seg.speaker]
                _, _, _, gtts_pitch, gtts_speed = resolve_voice_profile(
                    raw_v, options.rate_percent, options.pitch_hz
                )
                seg_voice = f"gtts:{target_language}:{gtts_pitch:.2f}:{gtts_speed:.2f}"
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        GoogleTranslateTTSSynthesizer(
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
                    synthesizers[seg_voice] = stack.enter_context(
                        GeminiTTSSynthesizer(voice=g_voice)
                    )
                tts = synthesizers[seg_voice]
                cache_profile = f"{options.rate_percent}|{options.pitch_hz}"
            else:
                seg_voice = voice_by_speaker[seg.speaker]
                resolved_voice, eff_rate, eff_pitch, _, _ = resolve_voice_profile(
                    seg_voice, options.rate_percent, options.pitch_hz
                )
                if seg_voice not in synthesizers:
                    synthesizers[seg_voice] = stack.enter_context(
                        EdgeTTSSynthesizer(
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
            if cached_file.exists() and cached_file.stat().st_size > 0:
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
                            shutil.copy(clip_p, cache_p)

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
                                shutil.copy(clip_p, cache_p)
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
                                    shutil.copy(clip_p, cache_p)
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
                            shutil.copy(clip_p, cache_p)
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
                        shutil.copy(clip_p, cache_p)
                    if step_no % 5 == 0 or step_no == len(group):
                        print(
                            f"[tts] Đã tạo giọng ({engine}): "
                            f"{len(ready_indices)}/{total_entries} câu"
                        )

        for i, seg, _, _, _, raw_clip, _ in entries:
            if i in ready_indices:
                raw_clips.append((i, seg, raw_clip))

    return raw_clips, True


def _plan_and_fit_clips_with_adaptive_pacing(
    clips: list[tuple[int, SubtitleSegment, Path]],
    total_duration: float,
    user_rate_percent: int = 0,
) -> tuple[list[tuple[float, Path]], PacingPlan]:
    """Cat khoang lang thua o dau/cuoi moi clip, phan tich mat do toan video
    bang `plan_adaptive_pacing`, tang toc muot deu va day nhe chong lan.
    """
    if not clips:
        empty_plan = plan_adaptive_pacing([], [], total_duration)
        return [], empty_plan

    def _trim_one(item: tuple[int, SubtitleSegment, Path]):
        i, seg, raw_path = item
        trim_path = raw_path.with_name(f"{i:05d}_trim.wav")
        try:
            removed = trim_clip_silence(raw_path, trim_path)
            if trim_path.exists() and trim_path.stat().st_size > 0:
                return i, seg, trim_path, removed
        except Exception:
            pass
        return i, seg, raw_path, 0.0

    trimmed_clips: list[tuple[int, SubtitleSegment, Path]] = []
    total_trimmed_sec = 0.0
    if len(clips) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(clips))) as pool:
            for i, seg, out_p, removed in pool.map(_trim_one, clips):
                total_trimmed_sec += removed
                trimmed_clips.append((i, seg, out_p))
    else:
        for item in clips:
            i, seg, out_p, removed = _trim_one(item)
            total_trimmed_sec += removed
            trimmed_clips.append((i, seg, out_p))

    clip_durs = [_clip_duration_seconds(p) for _, _, p in trimmed_clips]
    seg_starts = [seg.start for _, seg, _ in trimmed_clips]
    seg_ends = [seg.end for _, seg, _ in trimmed_clips]

    # Chong le the / keo chu o cac video noi cham: luon giu san toc do gon
    # (>= 1.06x, hoac theo rate_percent nguoi dung chon toi da 1.22x).
    if user_rate_percent < 0:
        min_base = 1.0
    elif user_rate_percent > 0:
        min_base = min(1.22, max(DEFAULT_MIN_BASE_TEMPO, 1.0 + user_rate_percent * 0.01))
    else:
        min_base = max(DEFAULT_MIN_BASE_TEMPO, 1.06)
    plan = plan_adaptive_pacing(
        clip_durations=clip_durs,
        seg_starts=seg_starts,
        seg_ends=seg_ends,
        total_duration=total_duration,
        min_base_tempo=min_base,
    )

    def _stretch_one(pair) -> tuple[float, Path]:
        (i, _seg, clip_path), placement = pair
        out_path = clip_path
        if placement.target_duration_sec is not None:
            fit_path = clip_path.with_name(f"{i:05d}_fit.wav")
            try:
                time_stretch_to_duration(clip_path, fit_path, placement.target_duration_sec)
                out_path = fit_path
            except Exception as exc:
                print(f"[dub] Khong tang toc duoc clip {i}: {exc}")
        return (placement.start_sec, out_path)

    paired = list(zip(trimmed_clips, plan.placements, strict=True))
    if len(paired) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(paired))) as pool:
            fitted = list(pool.map(_stretch_one, paired))
    else:
        fitted = [_stretch_one(p) for p in paired]

    st = plan.stats
    print(
        f"[pacing] base={st.base_tempo:.2f}x | avg={st.avg_tempo:.2f}x | "
        f"max={st.max_tempo_used:.2f}x | density={st.speech_density_ratio:.2f} | "
        f"trimmed_silence={total_trimmed_sec:.1f}s | nudged={st.nudged_count} | "
        f"overflows={st.overflow_count}"
    )
    return fitted, plan


def _fit_clips_with_adaptive_pacing(
    clips: list[tuple[int, SubtitleSegment, Path]],
    total_duration: float,
    user_rate_percent: int = 0,
) -> list[tuple[float, Path]]:
    fitted, _ = _plan_and_fit_clips_with_adaptive_pacing(
        clips, total_duration, user_rate_percent=user_rate_percent
    )
    return fitted


def dub_and_export(
    segments: list[SubtitleSegment],
    target_language: str,
    source_video: Path,
    work_dir: Path,
    out_dir: Path,
    stem: str,
    options: DubRenderOptions | None = None,
    cancel_check: Callable[[], bool] | None = None,
    on_bgm_stage: Callable[[], None] | None = None,
) -> Path:
    options = options or DubRenderOptions()
    segment_dir = work_dir / f"dub_{target_language}_segments"
    segment_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = (
        work_dir.parent.parent / "output"
        if work_dir.parent.name.startswith("output_")
        else work_dir.parent
    ) / "tts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    use_cloned_voice = options.custom_voice_ref_audio is not None
    voice_by_speaker = (
        {}
        if use_cloned_voice
        else _build_speaker_voice_map(
            segments, target_language, options.voice, options.speaker_voice_map
        )
    )

    is_real_edge = EdgeTTSSynthesizer.__name__ == "EdgeTTSSynthesizer"
    preferred = os.environ.get("TTS_ENGINE", "auto").strip().lower()

    # Tu dong trich xuat phien am tieng Viet cho ten rieng / hang cong nghe la
    # chua co trong tu dien tinh (chi dung cho audio TTS, khong doi phu de).
    if is_real_edge and target_language == "vi" and not use_cloned_voice:
        dynamic_terms = extract_dynamic_pronunciations(
            [s.text for s in segments], options.pronunciation, target_language="vi"
        )
        if dynamic_terms:
            merged_pron = {**dynamic_terms, **options.pronunciation}
            options = replace(options, pronunciation=merged_pron)
            print(f"[pronunciation] Đã tự động bổ sung {len(dynamic_terms)} thuật ngữ mới cho TTS.")

    has_gemini_voice = any(
        isinstance(v, str) and v.startswith("gemini:") for v in voice_by_speaker.values()
    )

    if use_cloned_voice:
        engine_chain = ["clone"]
    elif not is_real_edge:
        # Giu nguyen hanh vi goc khi unit test inject FakeTTS vao EdgeTTSSynthesizer
        engine_chain = ["edge"]
    elif has_gemini_voice:
        engine_chain = ["gemini", "edge", "gtts"]
    elif preferred in {"gtts", "gemini", "edge"}:
        engine_chain = [preferred]
    else:
        # Uu tien Edge Neural TTS (vi-VN-NamMinhNeural); chi fallback sang Gemini TTS
        # cho clip ngan (<= 35 cau) de tranh bi gioi han 3 RPM mien phi (~60 phut/100 cau).
        has_gemini_key = bool(
            (os.environ.get("GEMINI_API_KEY") or "").strip()
            or (os.environ.get("GEMINI_BACKUP_API_KEY") or "").strip()
        )
        use_gemini_fallback = has_gemini_key and len(segments) <= 35
        engine_chain = ["edge", "gemini", "gtts"] if use_gemini_fallback else ["edge", "gtts"]

    raw_clips: list[tuple[int, SubtitleSegment, Path]] = []
    used_engine = engine_chain[0]
    for idx, engine in enumerate(engine_chain):
        has_fallback = idx + 1 < len(engine_chain)
        clips, completed = _synthesize_pass(
            engine=engine,
            segments=segments,
            target_language=target_language,
            options=options,
            voice_by_speaker=voice_by_speaker,
            segment_dir=segment_dir,
            cache_dir=cache_dir,
            abort_on_failure=has_fallback,
            cancel_check=cancel_check,
        )
        if completed:
            raw_clips = clips
            used_engine = engine
            break
        next_engine = engine_chain[idx + 1]
        print(
            f"[dub] Engine '{engine}' không ổn định - chạy lại toàn bộ bằng "
            f"'{next_engine}' để giữ đồng nhất 1 giọng."
        )

    total_duration = _total_duration(work_dir, source_video)
    pacing_plan: PacingPlan | None = None
    if options.auto_pacing and is_real_edge:
        print(
            f"[pacing] Đang căn nhịp tốc độ khớp người nói gốc cho {len(raw_clips)} đoạn thoại..."
        )
        fitted_clips, pacing_plan = _plan_and_fit_clips_with_adaptive_pacing(
            raw_clips, total_duration, user_rate_percent=options.rate_percent
        )
    else:
        fitted_clips = _fit_clips_to_timeline(raw_clips, total_duration)
    dub_track_path = work_dir / f"dub_track_{target_language}.wav"
    print("[audio] Đang ghép track lồng tiếng toàn video...")
    if options.auto_pacing and is_real_edge:
        build_dub_track(
            fitted_clips,
            total_duration,
            OUTPUT_SAMPLE_RATE,
            dub_track_path,
            normalize_peak=True,
            prevent_overlap=True,
        )
    else:
        build_dub_track(fitted_clips, total_duration, OUTPUT_SAMPLE_RATE, dub_track_path)

    out_dir.mkdir(parents=True, exist_ok=True)
    output_path = out_dir / f"{stem}.{target_language}.dubbed.{options.output_format}"
    use_mastering = options.broadcast_mastering and is_real_edge

    prepared_bgm: Path | None = None
    bgm_opts = options.background_music
    effective_original_volume = options.original_volume
    bgm_mux_kwargs: dict = {}

    if bgm_opts is not None:
        if on_bgm_stage is not None:
            on_bgm_stage()
        end_desc = f"{bgm_opts.trim_end_sec:.1f}s" if bgm_opts.trim_end_sec else "hết bài"
        duck_desc = f"Bật ({bgm_opts.ducking_strength})" if bgm_opts.ducking else "Tắt"
        print(
            f"[bgm] Đang chuẩn bị nhạc nền '{bgm_opts.path.name}' "
            f"(cắt {bgm_opts.trim_start_sec:.1f}s → {end_desc}, "
            f"âm lượng {int(round(bgm_opts.volume * 100))}%, "
            f"lặp={'Bật' if bgm_opts.loop else 'Tắt'}, ducking={duck_desc})..."
        )
        prepared_bgm = prepare_bgm_track(bgm_opts, total_duration, work_dir / "bgm_prepared.wav")
        print("[bgm] Đã cắt ghép và căn mượt track nhạc nền sẵn sàng trộn thông minh.")
        bgm_mux_kwargs = {
            "bgm_path": prepared_bgm,
            "bgm_volume": bgm_opts.volume,
            "bgm_ducking": bgm_opts.ducking,
            "bgm_ducking_strength": bgm_opts.ducking_strength,
        }
    elif options.preserve_original_music:
        if on_bgm_stage is not None:
            on_bgm_stage()
        print(
            "[bgm] Đang tách lời gốc bằng AI (UVR MDX-Net) để giữ nguyên nhạc nền & "
            f"hiệu ứng gốc (âm lượng {int(round(options.original_music_volume * 100))}%, "
            f"auto-ducking={'Bật' if options.original_music_ducking else 'Tắt'})..."
        )
        prepared_bgm = extract_original_instrumental(
            source_video,
            work_dir / "original_instrumental.wav",
            cancel_check=cancel_check,
        )
        # Da tach rieng track nhac nen goc sach loi noi -> tat tieng goc tho
        effective_original_volume = 0.0
        bgm_mux_kwargs = {
            "bgm_path": prepared_bgm,
            "bgm_volume": max(0.05, min(1.25, float(options.original_music_volume))),
            "bgm_ducking": bool(options.original_music_ducking),
            "bgm_ducking_strength": "subtle",
        }

    if options.burn_subtitles:
        # Mux ra file trung gian trong work_dir, roi gan cung phu de (styled
        # ASS sinh tu chinh segments da dich) vao file cuoi cung - buoc nay
        # re-encode video nen cham hon han mux thuong.
        print(
            "[audio] Đang phối âm & chuẩn hóa phát sóng (-14 LUFS)..."
            if use_mastering
            else "[audio] Đang ghép âm thanh vào video trung gian..."
        )
        intermediate = work_dir / f"dubbed_nosub.{options.output_format}"
        mux_audio_into_video(
            source_video,
            dub_track_path,
            intermediate,
            original_volume=effective_original_volume,
            dub_volume=options.dub_volume,
            ducking=options.ducking,
            broadcast_mastering=use_mastering,
            **bgm_mux_kwargs,
        )
        ass_path = work_dir / f"burn_{target_language}.ass"
        burn_segments = _build_synced_hardsub_segments(segments, raw_clips, pacing_plan)
        burn_style = options.subtitle_style
        dims = probe_video_dimensions(source_video)
        if dims is not None:
            vw, vh = dims
            burn_style = replace(burn_style, play_res_x=vw, play_res_y=vh)
        ass_path.write_text(to_ass(burn_segments, burn_style), encoding="utf-8")
        print(
            f"[render] Đang gắn phụ đề cứng ({options.subtitle_style.animation}, "
            f"font {options.subtitle_style.font}, chất lượng {options.render_quality}) — "
            "bước này render lại khung hình nên có thể mất vài phút..."
        )
        burn_subtitles(intermediate, ass_path, output_path, quality=options.render_quality)
        print("[render] Đã render xong video gắn phụ đề cứng!")
    else:
        print(
            "[render] Đang phối âm chuẩn hóa phát sóng (-14 LUFS) và xuất video..."
            if use_mastering
            else "[render] Đang ghép âm thanh và xuất video đầu ra..."
        )
        mux_audio_into_video(
            source_video,
            dub_track_path,
            output_path,
            original_volume=effective_original_volume,
            dub_volume=options.dub_volume,
            ducking=options.ducking,
            broadcast_mastering=use_mastering,
            **bgm_mux_kwargs,
        )
        print("[render] Đã xuất xong video lồng tiếng!")

    if is_real_edge:
        try:
            eval_segments = [seg for _, seg, _ in raw_clips] if raw_clips else segments
            report = evaluate_dub_quality(
                segments=eval_segments,
                placements=pacing_plan.placements if pacing_plan is not None else None,
                pacing_stats=pacing_plan.stats if pacing_plan is not None else None,
                output_video=output_path,
                tts_engine=used_engine,
                prevent_overlap=options.auto_pacing,
                total_duration=total_duration,
                pronunciation_map=options.pronunciation,
            )
            write_quality_report(report, out_dir)
            print(
                f"[quality] score={report['overall_score']}/100 "
                f"(Grade {report['grade']}) passed={report['passed']}"
            )
        except Exception as exc:
            print(f"[quality] Không thể tạo báo cáo chất lượng: {exc}")

    shutil.rmtree(work_dir, ignore_errors=True)
    return output_path
