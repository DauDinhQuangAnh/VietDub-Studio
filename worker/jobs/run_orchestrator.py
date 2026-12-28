import time
from contextlib import ExitStack, suppress
from dataclasses import fields as dataclass_fields
from pathlib import Path

from pipeline.application import dubbing_workflow as _dubbing_workflow
from pipeline.application.cached_subtitles import SubtitleStages, recognition_key
from pipeline.application.dubbing_workflow import DubRenderOptions, dub_and_export
from pipeline.application.job_logger import (
    append_job_log,
    capture_job_stdout,
    stage_label_vi,
)
from pipeline.application.job_versioning import finalize_active_version
from pipeline.application.media_prep import MediaPrepHandle
from pipeline.application.pronunciation import resolve_pronunciation_glossary
from pipeline.application.stage_cache import StageCache, atomic_write, encode, file_hash, key
from pipeline.application.transcription_workflow import TranscriptionPipeline
from pipeline.application.translation_workflow import translate_and_export
from pipeline.domain.job_options import normalize_options
from pipeline.export.subtitle_export import FORMAT_WRITERS, SubtitleStyle
from pipeline.infrastructure.faster_whisper_transcriber import FasterWhisperTranscriber
from pipeline.infrastructure.groq_transcriber import CloudGroqTranscriber
from pipeline.infrastructure.media_audio import trim_media
from pipeline.infrastructure.media_downloader import download_video
from pipeline.pipeline_settings import PipelineConfig
from worker.db.database_models import Job, JobStatus
from worker.jobs.job_repository import JobRepository
from worker.jobs.schedule_repository import add_item
from worker.voices.voice_repository import CustomVoiceRepository


def resolve_stage_cache_source_key(
    cache_root: Path,
    input_path: str | Path,
    source: dict | None = None,
    *,
    config=None,
    options: dict | None = None,
) -> str:
    """Stable StageCache source key based only on media bytes and trim length.

    Excludes mutable metadata such as `source.download.title` or URL tracking parameters
    so renaming/re-encoding a title never invalidates STT, translation, TTS, or UVR caches.
    Falls back to legacy `source-v1` only when an existing cached transcript already lives there.
    """
    src = source or {}
    digest = file_hash(input_path)
    trim = src.get("trim_seconds")
    stable_key = key("source-v2", digest, trim)
    if config is not None and options is not None:
        stable_rec = recognition_key(stable_key, config, options)
        if (cache_root / stable_rec / "transcript.json").is_file():
            return stable_key
        # source-v1 predates uploader. Recreate the original lookup without mutating options.
        download = src.get("download")
        if isinstance(download, dict):
            download = {k: v for k, v in download.items() if k != "uploader"}
        legacy_key = key("source-v1", digest, trim, download)
        legacy_rec = recognition_key(legacy_key, config, options)
        if (cache_root / legacy_rec / "transcript.json").is_file():
            return legacy_key
    return stable_key


def _resolve_custom_voice_ref_audio(custom_voice_id: str | None) -> Path | None:
    """Doc `ref_audio_path` cua 1 giong da clone tu DB - dung boi ca
    `process_video_job` (wizard) lan `dub_job` (Editor). Tra None neu khong
    co id hoac giong da bi xoa (roi ve edge-tts thay vi lam fail job)."""
    if not custom_voice_id:
        return None
    voice = CustomVoiceRepository().get(custom_voice_id)
    return Path(voice.ref_audio_path) if voice else None


def _build_subtitle_style(raw_style: object) -> SubtitleStyle:
    """Loc cac key hop le cua SubtitleStyle de key thua/cu tu UI khong gay TypeError."""
    if not isinstance(raw_style, dict):
        return SubtitleStyle()
    allowed_fields = {f.name for f in dataclass_fields(SubtitleStyle)}
    filtered = {k: v for k, v in raw_style.items() if k in allowed_fields and v is not None}
    return SubtitleStyle(**filtered)


def _build_dub_options(options: dict) -> DubRenderOptions:
    options = normalize_options(options)
    dubbing = options["dubbing"]
    audio = options.get("audio") or {}
    subtitle = options.get("subtitle") or {}
    output = options.get("output") or {}
    translation = options.get("translation") or {}
    target_language = dubbing.get("target_language", "vi")
    raw_mastering = audio.get("broadcast_mastering")
    broadcast_mastering = True if raw_mastering is None else bool(raw_mastering)
    return DubRenderOptions(
        voice=dubbing.get("voice"),
        rate_percent=int(dubbing.get("rate_percent", 0)),
        pitch_hz=int(dubbing.get("pitch_hz", 0)),
        prefer_quality=bool(dubbing.get("prefer_quality", False)),
        original_volume=float(audio.get("original_volume", 0.0)),
        dub_volume=float(audio.get("dub_volume", 1.0)),
        ducking=bool(audio.get("ducking", False)),
        output_format=output.get("format", "mp4"),
        burn_subtitles=bool(subtitle.get("burn_in", False)),
        subtitle_style=_build_subtitle_style(subtitle.get("style")),
        render_quality=output.get("quality", "balanced"),
        pronunciation=resolve_pronunciation_glossary(
            target_language,
            translation.get("pronunciation", ""),
            translation.get("pronunciation_domains"),
        ),
        custom_voice_ref_audio=_resolve_custom_voice_ref_audio(dubbing.get("custom_voice_id")),
        broadcast_mastering=broadcast_mastering,
        preserve_original_music=bool(audio.get("preserve_original_music", False)),
        original_music_volume=max(0.0, min(1.25, float(audio.get("original_music_volume", 1.0)))),
        original_music_ducking=bool(audio.get("original_music_ducking", False)),
    )


def _resolve_input(job: Job, source: dict) -> Path:
    """Chuan bi file input: tai tu URL neu chua co cache san, cat ngan neu bat trim."""
    job_dir = Path(job.output_dir).parent
    input_path = Path(job.input_path)

    download = source.get("download") or {}
    if source.get("input_mode") == "download" and download.get("url"):
        if input_path.is_file() and input_path.stat().st_size > 0:
            mb = input_path.stat().st_size / (1024 * 1024)
            print(f"[download] Dùng lại tệp video gốc đã lưu sẵn ({mb:.1f} MB), bỏ qua tải lại.")
        else:
            input_path.parent.mkdir(exist_ok=True, parents=True)
            download_video(download["url"], download.get("quality", "best"), input_path)

    trim_seconds = source.get("trim_seconds")
    if trim_seconds:
        trimmed = job_dir / f"_trimmed_{job.active_run_id}_{trim_seconds}s{input_path.suffix}"
        trim_media(input_path, trimmed, trim_seconds)
        return trimmed
    return input_path


def _cleanup_downloaded_input(job: Job) -> None:
    """Chi don tep cat tam (_trimmed_*); giu lai tep nguon goc trong thu muc job de
    tao phien ban v2/v3 nhanh chong ma khong phai tai lai tu YouTube (xoa job se xoa ca thu muc).
    """
    job_dir = Path(job.output_dir).parent
    for path in job_dir.glob(f"_trimmed_{job.active_run_id}_*"):
        if path.is_file():
            with suppress(OSError):
                path.unlink()


class _JobCancelledError(RuntimeError):
    """Raised internally when a running job has been cancelled or deleted."""


def run(job_id: str, options: dict | None = None, task_id=None) -> None:
    """Chay het flow trong 1 job: transcribe -> (dich -> long tieng -> render
    neu bat) theo `options` tu wizard Upload. `job.stage` cap nhat xuyen suot
    de Dashboard hien tien do.
    """
    options = normalize_options(options or {})
    repo = JobRepository()
    job = repo.get(job_id)
    if job is None:
        return

    job_dir = Path(job.output_dir).parent
    rid = task_id or job.active_run_id
    if not rid or not repo.claim(job_id, rid):
        return
    log_dir = Path(job.output_dir) / "_logs"
    beat = repo.heartbeat(job.id, rid)
    pending = None

    def cancelled():
        current = repo.get(job_id)
        return not current or current.active_run_id != rid or current.status != JobStatus.RUNNING

    def finish(db):
        finalize_active_version(job_dir, Path(job.output_dir), status="done")
        if pending:
            add_item(db, pending)

    job_started_at = time.monotonic()
    stage_state = {"name": "starting", "started_at": job_started_at}

    append_job_log(
        log_dir,
        stage="starting",
        message=f"Bắt đầu xử lý tác vụ: {job.filename}",
        level="info",
    )

    def _guard_cancelled() -> None:
        if cancelled():
            raise _JobCancelledError("Tác vụ đã bị hủy hoặc xóa.")

    def on_stage(name: str) -> None:
        _guard_cancelled()
        now_m = time.monotonic()
        prev_name = stage_state["name"]
        if prev_name and prev_name != name:
            elapsed = now_m - stage_state["started_at"]
            append_job_log(
                log_dir,
                stage=prev_name,
                message=f"Hoàn tất công đoạn '{stage_label_vi(prev_name)}' trong {elapsed:.1f}s.",
                level="success",
            )
        stage_state["name"] = name
        stage_state["started_at"] = now_m
        if not repo.update_status(job_id, status=JobStatus.RUNNING, stage=name, run_id=rid):
            raise _JobCancelledError()
        append_job_log(
            log_dir,
            stage=name,
            message=f"Đang chạy công đoạn: {stage_label_vi(name)}...",
            level="info",
        )

    try:
        with capture_job_stdout(log_dir, lambda: stage_state["name"]):
            config = PipelineConfig.from_env()
            source = options.get("source") or {}
            downloaded_source = source.get("input_mode") == "download"
            if downloaded_source:
                on_stage("download")
                dl_url = (source.get("download") or {}).get("url", "")
                append_job_log(log_dir, "download", f"Đang tải video từ: {dl_url}")
            input_path = _resolve_input(job, source)
            if downloaded_source and input_path.is_file():
                mb = input_path.stat().st_size / (1024 * 1024)
                append_job_log(
                    log_dir,
                    "download",
                    f"Đã chuẩn bị tệp đầu vào: {input_path.name} ({mb:.1f} MB)",
                    level="success",
                )

            execution_mode = options.get("execution_mode") or config.execution_mode
            forced_language = source.get("source_language")
            device_desc = (
                f" · Thiết bị: {config.device.upper()}"
                if execution_mode != "CLOUD_FREE_API"
                else ""
            )
            src_lang_label = forced_language or "Tự nhận diện"
            append_job_log(
                log_dir,
                stage_state["name"],
                f"Chế độ: {execution_mode}{device_desc} · Ngôn ngữ nguồn: {src_lang_label}",
            )

            if execution_mode == "CLOUD_FREE_API":
                transcriber_factory = lambda: CloudGroqTranscriber(language=forced_language)  # noqa: E731
            elif forced_language:
                transcriber_factory = lambda: FasterWhisperTranscriber(  # noqa: E731
                    config.whisper_model,
                    config.whisper_compute_type,
                    config.device,
                    language=forced_language,
                )
            else:
                transcriber_factory = None

            work_dir = Path(job.output_dir) / "_work"
            pipeline = TranscriptionPipeline(
                config=config, work_dir=work_dir, transcriber_factory=transcriber_factory
            )
            cache_root = job_dir / "stage_cache"
            cache = StageCache(
                cache_root,
                resolve_stage_cache_source_key(
                    cache_root, job.input_path, source, config=config, options=options
                ),
            )
            stages = SubtitleStages(
                cache, config, options, Path(job.output_dir), Path(job.input_path).stem
            )
            dubbing = options.get("dubbing") or {}
            subtitle_cfg = options.get("subtitle") or {}
            audio_cfg = options.get("audio") or {}
            translate_only = bool((options.get("meta") or {}).get("translate_only"))

            with ExitStack() as prep_stack:
                media_prep: MediaPrepHandle | None = None
                if dubbing.get("enabled") and not translate_only:
                    from pipeline.infrastructure.audio_timing import probe_video_dimensions

                    src_dims = probe_video_dimensions(input_path)
                    prebuild_vertical = bool(
                        src_dims
                        and src_dims[0] > src_dims[1]
                        and not bool(subtitle_cfg.get("burn_in", False))
                    )
                    media_prep = prep_stack.enter_context(
                        MediaPrepHandle(
                            source_video=input_path,
                            work_dir=work_dir,
                            stage_cache=cache,
                            preserve_original_music=bool(
                                audio_cfg.get("preserve_original_music", False)
                            ),
                            prebuild_vertical_base=prebuild_vertical,
                            cancel_check=cancelled,
                            log_fn=lambda stage, msg, level="info": append_job_log(
                                log_dir, stage, msg, level=level
                            ),
                            extract_instrumental_fn=_dubbing_workflow.extract_original_instrumental,
                        )
                    )

                segments, detected_language = stages.transcribe(
                    lambda: pipeline.run(input_path, on_stage=on_stage)
                )
                append_job_log(
                    log_dir,
                    stage_state["name"],
                    f"Đã trích xuất {len(segments)} đoạn lời thoại "
                    f"(ngôn ngữ: {detected_language}).",
                    level="success",
                )

                out_dir = Path(job.output_dir)
                out_dir.mkdir(parents=True, exist_ok=True)
                stem = Path(job.input_path).stem
                export_subtitles = (
                    bool(subtitle_cfg.get("burn_in", False))
                    or not bool(dubbing.get("enabled", True))
                    or translate_only
                )
                if export_subtitles:
                    for fmt, writer in FORMAT_WRITERS.items():
                        (out_dir / f"{stem}.{fmt}").write_text(writer(segments), encoding="utf-8")
                    (out_dir / f"{stem}.source_language.txt").write_text(
                        detected_language, encoding="utf-8"
                    )

                if dubbing.get("enabled"):
                    dubbing.setdefault("target_language", "vi")
                    translation = options.get("translation") or {}
                    try:
                        on_stage("translate")
                        append_job_log(
                            log_dir,
                            "translate",
                            f"Đang dịch {len(segments)} đoạn thoại "
                            f"({detected_language} → {dubbing['target_language']})...",
                        )

                        def translation_progress(
                            done, total, engine, completed=False, *, batch=1, batches=1
                        ):
                            _guard_cancelled()
                            state = "Đã dịch" if completed else "Đang dịch"
                            label = f"{state} đợt {batch}/{batches} · {done}/{total} câu · {engine}"
                            atomic_write(
                                log_dir / "translation.json",
                                encode({"label": label, "done": done, "total": total}),
                            )
                            append_job_log(
                                log_dir,
                                "translate",
                                label,
                                level="success" if completed else "info",
                            )

                        translated = stages.translate(
                            segments,
                            detected_language,
                            write_files=export_subtitles,
                            run=lambda identity: translate_and_export(
                                segments,
                                detected_language,
                                dubbing["target_language"],
                                config.device,
                                out_dir,
                                stem,
                                cache=cache,
                                identity=identity,
                                on_progress=translation_progress,
                                glossary_text=translation.get("glossary", ""),
                                max_chars_per_line=int(translation.get("max_chars_per_line", 42)),
                                max_lines=int(translation.get("max_lines", 2)),
                                export_files=export_subtitles,
                            ),
                        )
                        done_msg = (
                            f"Đã dịch và xuất phụ đề {len(translated)} đoạn thoại "
                            f"sang '{dubbing['target_language']}'."
                            if export_subtitles
                            else f"Đã dịch {len(translated)} đoạn thoại sang "
                            f"'{dubbing['target_language']}' (không xuất tệp phụ đề)."
                        )
                        append_job_log(
                            log_dir,
                            "translate",
                            done_msg,
                            level="success",
                        )

                        if not translate_only:
                            on_stage("dub")
                            dub_opts = _build_dub_options(options)
                            hardsub_desc = (
                                f"Bật ({dub_opts.subtitle_style.animation})"
                                if dub_opts.burn_subtitles
                                else "Tắt"
                            )
                            orig_bgm_pct = int(round(dub_opts.original_music_volume * 100))
                            bgm_desc = (
                                f"Giữ nhạc nền gốc AI ({orig_bgm_pct}%)"
                                if dub_opts.preserve_original_music
                                else "Tắt"
                            )
                            append_job_log(
                                log_dir,
                                "dub",
                                f"Cấu hình lồng tiếng: giọng={dub_opts.voice or 'mặc định'}, "
                                f"hardsub={hardsub_desc}, nhạc nền={bgm_desc}, "
                                f"mastering={'Bật' if dub_opts.broadcast_mastering else 'Tắt'}.",
                            )
                            dubbed_video = dub_and_export(
                                segments=translated,
                                target_language=dubbing["target_language"],
                                source_video=input_path,
                                work_dir=work_dir,
                                out_dir=out_dir,
                                stem=stem,
                                options=dub_opts,
                                stage_cache=cache,
                                cancel_check=cancelled,
                                on_bgm_stage=lambda: on_stage("bgm"),
                                media_prep=media_prep,
                            )
                            _guard_cancelled()
                            if dubbed_video.is_file():
                                out_mb = dubbed_video.stat().st_size / (1024 * 1024)
                                append_job_log(
                                    log_dir,
                                    "dub",
                                    f"Đã xuất tệp kết quả: {dubbed_video.name} ({out_mb:.1f} MB).",
                                    level="success",
                                )

                            else:
                                raise RuntimeError("Không có tệp video đầu ra.")
                            from pipeline.infrastructure.audio_timing import probe_video_dimensions

                            if not probe_video_dimensions(dubbed_video):
                                raise RuntimeError("Tệp video không hợp lệ.")
                    except _JobCancelledError:
                        raise
                    except Exception as exc:
                        raise RuntimeError(f"Lỗi dịch hoặc lồng tiếng: {exc}") from exc

                    tk = options.get("tiktok") or {}
                    if tk.get("auto_publish") and not translate_only:
                        _guard_cancelled()
                        try:
                            from datetime import UTC, datetime

                            from pipeline.application.schedule_manager import create_schedule
                            from pipeline.infrastructure.tiktok_publisher import (
                                generate_tiktok_caption,
                            )

                            if (
                                tk.get("mode", "inbox") != "inbox"
                                or tk.get("privacy_level", "SELF_ONLY") != "SELF_ONLY"
                            ):
                                raise ValueError("Hãy xác nhận lại chế độ hộp thư.")
                            caption = tk.get("title") or generate_tiktok_caption(
                                "\n".join(seg.text for seg in translated), fallback_title=stem
                            )
                            pending = create_schedule(
                                dubbed_video,
                                datetime.now(UTC),
                                caption=caption,
                                job_id=job_id,
                                kind="auto",
                                persist=False,
                                version=(options.get("meta") or {}).get("version", 1),
                                convert_vertical=bool(tk.get("convert_vertical")),
                            )
                            append_job_log(log_dir, "tiktok", "Đã xếp lịch gửi hộp thư.")
                        except Exception as exc:
                            append_job_log(
                                log_dir,
                                "tiktok",
                                f"Chưa gửi được vào hộp thư: {exc}",
                                level="error",
                            )

            _guard_cancelled()
            total_elapsed = time.monotonic() - job_started_at
            last_elapsed = time.monotonic() - stage_state["started_at"]
            last_label = stage_label_vi(stage_state["name"])
            append_job_log(
                log_dir,
                stage_state["name"],
                f"Hoàn tất công đoạn '{last_label}' trong {last_elapsed:.1f}s.",
                level="success",
            )
            mins, secs = divmod(int(total_elapsed), 60)
            append_job_log(
                log_dir,
                "done",
                f"Hoàn thành toàn bộ tác vụ trong {mins}p {secs}s.",
                level="success",
            )
            repo.update_status(
                job_id, status=JobStatus.DONE, stage="done", run_id=rid, before_commit=finish
            )
    except _JobCancelledError:
        return
    except Exception as exc:
        if cancelled():
            return
        append_job_log(
            log_dir,
            stage_state["name"],
            f"Tác vụ thất bại: {exc}",
            level="error",
        )
        repo.update_status(
            job_id,
            status=JobStatus.FAILED,
            run_id=rid,
            stage=None,
            error_message=f"Tác vụ xử lý thất bại: {exc}",
        )

        raise
    finally:
        beat.set()
        source = options.get("source") or {}
        if source.get("trim_seconds"):
            _cleanup_downloaded_input(job)
