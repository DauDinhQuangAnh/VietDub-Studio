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

import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from pipeline.application.media_prep import (
    INSTRUMENTAL_CACHE_NAME,
    VERTICAL_BASE_CACHE_NAME,
    MediaPrepHandle,
    instrumental_cache_key,
    vertical_base_cache_key,
)
from pipeline.application.pacing_engine import (
    DEFAULT_MIN_BASE_TEMPO,
    ClipPlacement,
    PacingPlan,
    PacingStats,
    plan_adaptive_pacing,
)
from pipeline.application.quality_gate import evaluate_dub_quality, write_quality_report
from pipeline.application.speech_synthesis import (
    Providers,
    engine_order,
    rendered_voice_label,
    synthesize_pass,
)
from pipeline.application.speech_synthesis import (
    _clean_text_for_speech as _clean_text_for_speech,
)
from pipeline.application.stage_cache import StageCache, atomic_write, file_hash, key
from pipeline.domain.local_voices import (
    LOCAL_ENGINES,
    is_local_voice,
    normalize_local_voice_id,
)
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.domain.voice_profiles import HTX_CLEAR_SOURCE_PITCH, HTX_CLEAR_VOICE
from pipeline.export.subtitle_export import (
    SubtitleStyle,
    tiktok_vertical_subtitle_style,
    to_ass,
)
from pipeline.infrastructure.audio_mixer import (
    build_dub_track,
    burn_subtitles,
    mux_audio_into_video,
    preset_voice_filter,
)
from pipeline.infrastructure.audio_timing import (
    probe_duration_seconds,
    probe_video_dimensions,
    time_stretch_to_duration,
    trim_clip_silence,
)
from pipeline.infrastructure.edge_tts import (
    EDGE_VOICE_PROFILE,
    OUTPUT_SAMPLE_RATE,
    VOICE_OPTIONS,
    default_voice,
)
from pipeline.infrastructure.gemini_translator import extract_dynamic_pronunciations
from pipeline.infrastructure.gemini_tts import GEMINI_TTS_PROFILE
from pipeline.infrastructure.gtts_tts import GTTS_TONE_PROFILE
from pipeline.infrastructure.htx_clear import CLEAR_PROFILE, apply_clear_voice
from pipeline.infrastructure.local_vi_tts import LOCAL_TTS_PROFILE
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
    preserve_original_music: bool = False
    original_music_volume: float = 1.0
    original_music_ducking: bool = False
    prefer_quality: bool = False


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


def _build_speaker_voice_map(
    segments: list[SubtitleSegment],
    language: str,
    voice: str | None,
    custom_map: dict[str, str] | None = None,
) -> dict[str | None, str]:
    """Gan 1 giong doc rieng cho tung nguoi noi (speaker) khac nhau trong
    video - uu tien dung `custom_map` neu nguoi dung da choi giong rieng.
    """
    custom_map = {k: (normalize_local_voice_id(v) or v) for k, v in (custom_map or {}).items()}
    resolved_default = normalize_local_voice_id(voice) or default_voice(language)
    if resolved_default == HTX_CLEAR_VOICE:
        if language != "vi":
            raise ValueError("HTX Clear chỉ hỗ trợ tiếng Việt.")
        return {seg.speaker: HTX_CLEAR_VOICE for seg in segments}
    if is_local_voice(resolved_default):
        if language != "vi":
            raise ValueError("Giọng offline VieNeu/ZeroTTS chỉ hỗ trợ tiếng Việt.")
        return {seg.speaker: resolved_default for seg in segments}
    other_voices = [
        v
        for v in VOICE_OPTIONS[language].values()
        if v not in (resolved_default, HTX_CLEAR_VOICE) and not is_local_voice(v)
    ]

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
    providers: Providers | None = None,
    stage_cache: StageCache | None = None,
    on_bgm_stage: Callable[[], None] | None = None,
    media_prep: MediaPrepHandle | None = None,
) -> Path:
    providers = providers or Providers()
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

    use_clear = not use_cloned_voice and options.voice == HTX_CLEAR_VOICE
    if not use_clear and HTX_CLEAR_VOICE in voice_by_speaker.values():
        raise ValueError("Hãy chọn HTX Clear cho toàn bộ video thay vì từng người nói.")
    engine_chain = engine_order(
        use_cloned_voice, voice_by_speaker, segments, prefer_quality=options.prefer_quality
    )
    dub_track_path = work_dir / f"dub_track_{target_language}.wav"
    speech_parts = [
        "voice-v3",
        stage_cache.source if stage_cache else None,
        target_language,
        segments,
        engine_chain,
        voice_by_speaker,
        options.pronunciation,
        options.pitch_hz,
        options.rate_percent,
        options.auto_pacing,
        file_hash(options.custom_voice_ref_audio) if use_cloned_voice else None,
    ]
    if engine_chain[0] == "edge":
        speech_parts.append(EDGE_VOICE_PROFILE)
    if engine_chain[0] in LOCAL_ENGINES:
        speech_parts.append(LOCAL_TTS_PROFILE)
    if "gemini" in engine_chain:
        speech_parts.append(GEMINI_TTS_PROFILE)
    if engine_chain[0] == "gtts":
        # Track gTTS chi duoc dung lai khi gTTS la engine chinh (TTS_ENGINE=gtts): doi tong thi
        # dung track moi. Chuoi khac khong doi khoa (track du phong da khong duoc dung lai).
        speech_parts.append(GTTS_TONE_PROFILE)
    if use_clear:
        speech_parts.extend([CLEAR_PROFILE, HTX_CLEAR_SOURCE_PITCH])
    speech_key = key(*speech_parts)

    def _made_by_primary_engine(data: dict) -> bool:
        # Track luu tu luot phai dung giong du phong (Edge/Gemini sap -> gTTS) khong duoc dung
        # lai: stage_cache chung moi phien ban, chay lai phai thu engine chinh. Cau da tao van
        # lay tu tts_cache nen chi ton thoi gian cho cac cau con thieu.
        engine = data.get("engine")
        if engine in (None, engine_chain[0]):
            return True
        print(
            f"[cache] Bỏ qua track lồng tiếng đã lưu bằng giọng dự phòng '{engine}' -> thử lại "
            f"'{engine_chain[0]}' (câu đã tạo vẫn lấy từ cache)."
        )
        return False

    saved = stage_cache and stage_cache.load(
        "pacing.json", speech_key, "dub_track.wav", accept=_made_by_primary_engine
    )
    if saved:
        dub_track_path = stage_cache.path("dub_track.wav", speech_key)
        total_duration = saved["duration"]
        used_engine = saved["engine"]
        raw_clips = [(idx, segments[idx], dub_track_path) for idx in saved["indices"]]
        plan = saved["plan"]
        pacing_plan = (
            PacingPlan(
                [ClipPlacement(**row) for row in plan["placements"]], PacingStats(**plan["stats"])
            )
            if plan
            else None
        )
        options = replace(options, pronunciation=saved["pronunciation"])
    else:
        # Tu dong trich xuat phien am tieng Viet cho ten rieng / hang cong nghe la
        # chua co trong tu dien tinh (chi dung cho audio TTS, khong doi phu de).
        if target_language == "vi" and not use_cloned_voice:
            dynamic_terms = extract_dynamic_pronunciations(
                [s.text for s in segments], options.pronunciation, target_language="vi"
            )
            if dynamic_terms:
                merged_pron = {**dynamic_terms, **options.pronunciation}
                options = replace(options, pronunciation=merged_pron)
                print(f"[pronunciation] Đã bổ sung {len(dynamic_terms)} thuật ngữ mới cho TTS.")

        raw_clips: list[tuple[int, SubtitleSegment, Path]] = []
        used_engine = engine_chain[0]
        for idx, engine in enumerate(engine_chain):
            has_fallback = idx + 1 < len(engine_chain)
            clips, completed = synthesize_pass(
                providers,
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
            if next_engine == "gtts":
                print(
                    "[dub] Cảnh báo: giọng Neural nam không dùng được, phải lồng tiếng bằng "
                    "gTTS dự phòng (đã hạ tông về dải giọng nam, chất lượng thấp hơn NamMinh). "
                    "Nên chạy lại phiên bản mới khi Edge TTS ổn định."
                )

        total_duration = _total_duration(work_dir, source_video)
        pacing_plan: PacingPlan | None = None
        if options.auto_pacing:
            print(f"[pacing] Đang căn nhịp tốc độ theo lời gốc cho {len(raw_clips)} đoạn thoại...")
            fitted_clips, pacing_plan = _plan_and_fit_clips_with_adaptive_pacing(
                raw_clips, total_duration, user_rate_percent=options.rate_percent
            )
        else:
            fitted_clips = _fit_clips_to_timeline(raw_clips, total_duration)
        print("[audio] Đang ghép track lồng tiếng toàn video...")
        if options.auto_pacing:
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

        if use_clear:
            print("[audio] Đang cân chỉnh cao độ và âm sắc HTX Clear...")
            measured = apply_clear_voice(dub_track_path, options.pitch_hz, cancel_check)
            if measured:
                print(f"[audio] Cao độ trung vị của HTX Clear đạt {measured:.1f} Hz.")

        if stage_cache:
            stage_cache.save(
                "pacing.json",
                speech_key,
                {
                    "duration": total_duration,
                    "engine": used_engine,
                    "plan": pacing_plan,
                    "indices": [i for i, _, _ in raw_clips],
                    "pronunciation": options.pronunciation,
                },
                "dub_track.wav",
                dub_track_path,
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    output_path = out_dir / f"{stem}.{target_language}.dubbed.{options.output_format}"
    use_mastering = options.broadcast_mastering
    mastering_voice = None if use_cloned_voice else options.voice

    prepared_bgm: Path | None = None
    effective_original_volume = options.original_volume
    bgm_mux_kwargs: dict = {}

    dims = probe_video_dimensions(source_video)
    needs_vertical = bool(dims and dims[0] > dims[1])

    vertical_base: Path | None = None
    if needs_vertical and not options.burn_subtitles:
        if media_prep is not None:
            vertical_base = media_prep.wait_vertical_base()
        if vertical_base is None and stage_cache is not None:
            vert_key = vertical_base_cache_key(stage_cache.source)
            if stage_cache.load("vertical_base.json", vert_key, VERTICAL_BASE_CACHE_NAME):
                vertical_base = stage_cache.path(VERTICAL_BASE_CACHE_NAME, vert_key)

    use_prebaked_vertical = bool(
        needs_vertical
        and not options.burn_subtitles
        and vertical_base is not None
        and vertical_base.is_file()
    )
    mux_video_source = vertical_base if use_prebaked_vertical and vertical_base else source_video
    needs_final_video_pass = options.burn_subtitles or (
        needs_vertical and not use_prebaked_vertical
    )

    intermediate = (
        work_dir / f"dubbed_nosub.{options.output_format}"
        if needs_final_video_pass
        else output_path
    )
    mix_parts = [
        "clean-mix-v4-aac192" if options.preserve_original_music else "clean-mix-v2-aac192",
        "vertical-prebaked-v1" if use_prebaked_vertical else "source-frame",
        speech_key,
        file_hash(dub_track_path) if stage_cache else None,
        options.original_volume,
        options.dub_volume,
        options.ducking,
        options.broadcast_mastering,
        options.preserve_original_music,
        options.original_music_volume,
        options.original_music_ducking,
        options.output_format,
    ]
    # Reuse dry speech, but never reuse a mix mastered with an older preset EQ.
    preset_filter = preset_voice_filter(mastering_voice)
    if use_mastering and preset_filter:
        mix_parts.append(preset_filter)
    mix_key = key(*mix_parts)
    media = f"clean.{options.output_format}"
    if stage_cache and stage_cache.load("mix.json", mix_key, media):
        clean = stage_cache.path(media, mix_key)
        if needs_final_video_pass:
            intermediate = clean
        else:
            atomic_write(output_path, clean)
    else:
        if options.preserve_original_music:
            instrumental_key = instrumental_cache_key(stage_cache.source if stage_cache else None)
            name = INSTRUMENTAL_CACHE_NAME
            if media_prep is not None:
                prepared_bgm = media_prep.wait_instrumental()
                if prepared_bgm is not None and prepared_bgm.is_file():
                    print(
                        "[bgm] Dùng nhạc nền gốc AI (UVR MDX-Net) đã tách xong trên luồng nền "
                        f"(âm lượng {int(round(options.original_music_volume * 100))}%, "
                        f"auto-ducking={'Bật' if options.original_music_ducking else 'Tắt'})."
                    )
            if prepared_bgm is None or not prepared_bgm.is_file():
                if on_bgm_stage is not None:
                    on_bgm_stage()
                print(
                    "[bgm] Đang tách lời gốc bằng AI (UVR MDX-Net) để giữ nguyên nhạc nền & "
                    f"hiệu ứng gốc (âm lượng {int(round(options.original_music_volume * 100))}%, "
                    f"auto-ducking={'Bật' if options.original_music_ducking else 'Tắt'})..."
                )
                if stage_cache and stage_cache.load("instrumental.json", instrumental_key, name):
                    prepared_bgm = stage_cache.path(name, instrumental_key)
                else:
                    prepared_bgm = extract_original_instrumental(
                        source_video, work_dir / name, cancel_check=cancel_check
                    )
                    if stage_cache:
                        stage_cache.save(
                            "instrumental.json", instrumental_key, True, name, prepared_bgm
                        )
            # Giu dung % giong goc nguoi dung chon (0% = xoa sach giong goc; >0% = hoa
            # thoang thoang giong goc cung nhac nen da tach). Vi track goc = giong goc +
            # nhac nen (dong pha 0 ms voi track UVR), tru phan nhac da co trong track goc
            # de tong nhac nen giu dung muc `original_music_volume`.
            effective_original_volume = max(0.0, min(1.0, float(options.original_volume)))
            effective_music_volume = max(
                0.0,
                min(1.25, float(options.original_music_volume)) - effective_original_volume,
            )
            bgm_mux_kwargs = {
                "bgm_path": prepared_bgm,
                "bgm_volume": effective_music_volume,
                "bgm_ducking": bool(options.original_music_ducking),
                "bgm_ducking_strength": "subtle",
                "bgm_leveling": True,
            }

        mux_audio_into_video(
            mux_video_source,
            dub_track_path,
            intermediate,
            original_volume=effective_original_volume,
            dub_volume=options.dub_volume,
            ducking=options.ducking,
            broadcast_mastering=use_mastering,
            mastering_voice=mastering_voice,
            **bgm_mux_kwargs,
        )
        if stage_cache and probe_video_dimensions(intermediate):
            stage_cache.save("mix.json", mix_key, True, media, intermediate)

    if options.burn_subtitles:
        ass_path = work_dir / f"burn_{target_language}.ass"
        burn_segments = _build_synced_hardsub_segments(segments, raw_clips, pacing_plan)
        burn_style, convert_vertical = tiktok_vertical_subtitle_style(options.subtitle_style, dims)
        ass_path.write_text(to_ass(burn_segments, burn_style), encoding="utf-8")
        frame_note = "khổ dọc 9:16" if convert_vertical else "giữ khung dọc"
        print(
            f"[render] Đang gắn phụ đề Cổ điển ({frame_note}, font {burn_style.font}, "
            f"chất lượng {options.render_quality}) — bước này render lại khung hình..."
        )
        burn_kwargs = {"vertical_9x16": True} if convert_vertical else {}
        burn_subtitles(
            intermediate, ass_path, output_path, quality=options.render_quality, **burn_kwargs
        )
        print("[render] Đã render xong video khổ dọc 9:16 gắn phụ đề Cổ điển!")
    elif needs_vertical and not use_prebaked_vertical:
        from pipeline.infrastructure.resource_guard import cpu_heavy_slot
        from pipeline.infrastructure.tiktok_publisher import convert_to_vertical_9x16

        print("[render] Đang chuyển video sang khổ dọc 9:16 chuẩn TikTok (không gắn phụ đề)...")
        with cpu_heavy_slot(cancel_check=cancel_check):
            convert_to_vertical_9x16(intermediate, output_path, cancel_check=cancel_check)
        print("[render] Đã xuất video khổ dọc 9:16!")
    elif use_prebaked_vertical:
        print("[render] Đã ghép âm thanh vào khung dọc 9:16 dựng sẵn (không cần render lại video)!")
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
        report.setdefault("metrics", {}).update(
            tts_engine=used_engine,
            tts_fallback=used_engine != engine_chain[0],
            tts_voice=rendered_voice_label(
                used_engine,
                voice_by_speaker.values(),
                target_language,
                options.rate_percent,
                options.pitch_hz,
            ),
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
