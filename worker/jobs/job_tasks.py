"""Celery task chay AI pipeline (Phase 2 - pipeline) cho 1 Job va cap
nhat trang thai/tien do vao DB de FE React (web/) poll qua api API
hien thi.

`process_video_job` nhan 1 dict `options` (toan bo lua chon tu wizard 6 buoc
o web/src/pages/NewJob.tsx - xem type JobOptions trong
web/src/lib/types.ts, luu song song vao
`job_config.json` trong thu muc job de trace/tao lai). Cac task
translate_job/dub_job (Editor) van giu tham so roi don gian.
"""

import json
import time
from contextlib import suppress
from dataclasses import fields as dataclass_fields
from pathlib import Path

from pipeline.application.dubbing_workflow import DubRenderOptions, dub_and_export
from pipeline.application.job_logger import (
    append_job_log,
    capture_job_stdout,
    stage_label_vi,
)
from pipeline.application.job_versioning import finalize_active_version
from pipeline.application.pronunciation import resolve_pronunciation_glossary
from pipeline.application.transcription_workflow import TranscriptionPipeline
from pipeline.application.translation_workflow import translate_and_export
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.export.subtitle_export import FORMAT_WRITERS, SubtitleStyle
from pipeline.infrastructure.audio_mixer import BackgroundMusicOptions
from pipeline.infrastructure.faster_whisper_transcriber import FasterWhisperTranscriber
from pipeline.infrastructure.groq_transcriber import CloudGroqTranscriber
from pipeline.infrastructure.media_audio import trim_media
from pipeline.infrastructure.media_downloader import download_video
from pipeline.pipeline_settings import PipelineConfig
from worker.db.database_models import Job, JobStatus
from worker.jobs.celery_app import celery_app
from worker.jobs.job_repository import JobRepository
from worker.voices.voice_repository import CustomVoiceRepository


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


def _build_bgm_options(options: dict, job_dir: Path | None) -> BackgroundMusicOptions | None:
    bgm = options.get("background_music")
    if not isinstance(bgm, dict) or not bgm.get("enabled"):
        return None
    stored_name = str(bgm.get("stored_name") or "").strip()
    if not stored_name or job_dir is None:
        return None
    safe_path = job_dir / Path(stored_name).name
    if not safe_path.is_file():
        return None
    raw_end = bgm.get("trim_end_sec")
    trim_end = float(raw_end) if raw_end not in (None, "") else None
    strength = str(bgm.get("ducking_strength") or "medium").strip().lower()
    if strength not in {"light", "medium", "strong"}:
        strength = "medium"
    return BackgroundMusicOptions(
        path=safe_path,
        volume=max(0.0, min(1.0, float(bgm.get("volume", 0.22)))),
        ducking=bool(bgm.get("ducking", True)),
        ducking_strength=strength,
        trim_start_sec=max(0.0, float(bgm.get("trim_start_sec") or 0.0)),
        trim_end_sec=trim_end,
        loop=bool(bgm.get("loop", True)),
        insert_at_sec=max(0.0, float(bgm.get("insert_at_sec") or 0.0)),
        fade_in_sec=max(0.0, float(bgm.get("fade_in_sec", 1.5))),
        fade_out_sec=max(0.0, float(bgm.get("fade_out_sec", 2.5))),
    )


def _build_dub_options(options: dict, job_dir: Path | None = None) -> DubRenderOptions:
    dubbing = options.get("dubbing") or {}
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
        background_music=_build_bgm_options(options, job_dir),
        preserve_original_music=bool(audio.get("preserve_original_music", False)),
        original_music_volume=max(0.05, min(1.25, float(audio.get("original_music_volume", 0.95)))),
        original_music_ducking=bool(audio.get("original_music_ducking", True)),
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
            download_video(download["url"], download.get("quality", "best"), input_path)

    trim_seconds = source.get("trim_seconds")
    if trim_seconds:
        trimmed = job_dir / f"_trimmed_{trim_seconds}s{input_path.suffix}"
        trim_media(input_path, trimmed, trim_seconds)
        return trimmed
    return input_path


def _cleanup_downloaded_input(job: Job) -> None:
    """Chi don tep cat tam (_trimmed_*); giu lai tep nguon goc trong thu muc job de
    tao phien ban v2/v3 nhanh chong ma khong phai tai lai tu YouTube (xoa job se xoa ca thu muc).
    """
    job_dir = Path(job.output_dir).parent
    for path in job_dir.glob("_trimmed_*"):
        if path.is_file():
            with suppress(OSError):
                path.unlink()


class _JobCancelledError(RuntimeError):
    """Raised internally when a running job has been cancelled or deleted."""


def _is_job_cancelled(job_dir: Path) -> bool:
    return not job_dir.exists() or (job_dir / ".cancelled").exists()


@celery_app.task(name="worker.jobs.job_tasks.process_video_job")
def process_video_job(job_id: str, options: dict | None = None) -> None:
    """Chay het flow trong 1 job: transcribe -> (dich -> long tieng -> render
    neu bat) theo `options` tu wizard Upload. `job.stage` cap nhat xuyen suot
    de Dashboard hien tien do.
    """
    options = options or {}
    repo = JobRepository()
    job = repo.get(job_id)
    if job is None:
        return

    job_dir = Path(job.output_dir).parent
    if _is_job_cancelled(job_dir):
        return
    # Chan task cu / task bi Redis gui lai (redelivered) ghi de len job da DONE hoac dang chay
    if job.status != JobStatus.QUEUED:
        return
    current_task_id = getattr(getattr(process_video_job, "request", None), "id", None)
    active_task_file = job_dir / "active_task_id.txt"
    if current_task_id and active_task_file.is_file():
        with suppress(OSError):
            expected_id = active_task_file.read_text(encoding="utf-8").strip()
            if expected_id and expected_id != str(current_task_id):
                return
    job_started_at = time.monotonic()
    stage_state = {"name": "starting", "started_at": job_started_at}

    repo.update_status(job_id, status=JobStatus.RUNNING, stage="starting")
    append_job_log(
        job_dir,
        stage="starting",
        message=f"Bắt đầu xử lý tác vụ: {job.filename}",
        level="info",
    )

    def _guard_cancelled() -> None:
        if _is_job_cancelled(job_dir):
            raise _JobCancelledError("Tác vụ đã bị hủy hoặc xóa.")

    def on_stage(name: str) -> None:
        _guard_cancelled()
        now_m = time.monotonic()
        prev_name = stage_state["name"]
        if prev_name and prev_name != name:
            elapsed = now_m - stage_state["started_at"]
            append_job_log(
                job_dir,
                stage=prev_name,
                message=f"Hoàn tất công đoạn '{stage_label_vi(prev_name)}' trong {elapsed:.1f}s.",
                level="success",
            )
        stage_state["name"] = name
        stage_state["started_at"] = now_m
        repo.update_status(job_id, status=JobStatus.RUNNING, stage=name)
        append_job_log(
            job_dir,
            stage=name,
            message=f"Đang chạy công đoạn: {stage_label_vi(name)}...",
            level="info",
        )

    try:
        with capture_job_stdout(job_dir, lambda: stage_state["name"]):
            config = PipelineConfig.from_env()
            source = options.get("source") or {}
            downloaded_source = source.get("input_mode") == "download"
            if downloaded_source:
                on_stage("download")
                dl_url = (source.get("download") or {}).get("url", "")
                append_job_log(job_dir, "download", f"Đang tải video từ: {dl_url}")
            input_path = _resolve_input(job, source)
            if downloaded_source and input_path.is_file():
                mb = input_path.stat().st_size / (1024 * 1024)
                append_job_log(
                    job_dir,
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
                job_dir,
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
            segments, detected_language = pipeline.run(input_path, on_stage=on_stage)
            append_job_log(
                job_dir,
                stage_state["name"],
                f"Đã trích xuất {len(segments)} đoạn lời thoại (ngôn ngữ: {detected_language}).",
                level="success",
            )

            out_dir = Path(job.output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = Path(job.input_path).stem
            for fmt, writer in FORMAT_WRITERS.items():
                (out_dir / f"{stem}.{fmt}").write_text(writer(segments), encoding="utf-8")
            (out_dir / f"{stem}.source_language.txt").write_text(
                detected_language, encoding="utf-8"
            )

            dubbing = options.get("dubbing") or {}
            if dubbing.get("enabled"):
                dubbing.setdefault("target_language", "vi")
                translation = options.get("translation") or {}
                try:
                    on_stage("translate")
                    append_job_log(
                        job_dir,
                        "translate",
                        f"Đang dịch {len(segments)} đoạn thoại "
                        f"({detected_language} → {dubbing['target_language']}) bằng Gemini...",
                    )
                    translated = translate_and_export(
                        segments,
                        detected_language,
                        dubbing["target_language"],
                        config.device,
                        out_dir,
                        stem,
                        glossary_text=translation.get("glossary", ""),
                        max_chars_per_line=int(translation.get("max_chars_per_line", 42)),
                        max_lines=int(translation.get("max_lines", 2)),
                    )
                    append_job_log(
                        job_dir,
                        "translate",
                        f"Đã dịch và xuất phụ đề {len(translated)} đoạn thoại "
                        f"sang '{dubbing['target_language']}'.",
                        level="success",
                    )

                    on_stage("dub")
                    dub_opts = _build_dub_options(options, job_dir=job_dir)
                    hardsub_desc = (
                        f"Bật ({dub_opts.subtitle_style.animation})"
                        if dub_opts.burn_subtitles
                        else "Tắt"
                    )
                    orig_bgm_pct = int(round(dub_opts.original_music_volume * 100))
                    bgm_desc = (
                        f"Bật ({dub_opts.background_music.path.name})"
                        if dub_opts.background_music is not None
                        else (
                            f"Giữ nhạc nền gốc AI ({orig_bgm_pct}%)"
                            if dub_opts.preserve_original_music
                            else "Tắt"
                        )
                    )
                    append_job_log(
                        job_dir,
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
                        cancel_check=lambda: _is_job_cancelled(job_dir),
                        on_bgm_stage=lambda: on_stage("bgm"),
                    )
                    _guard_cancelled()
                    if dubbed_video.is_file():
                        out_mb = dubbed_video.stat().st_size / (1024 * 1024)
                        append_job_log(
                            job_dir,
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
                if tk.get("auto_publish"):
                    _guard_cancelled()
                    try:
                        from datetime import UTC, datetime

                        from pipeline.application.schedule_manager import create_schedule
                        from pipeline.infrastructure.tiktok_publisher import generate_tiktok_caption

                        if (
                            tk.get("mode", "inbox") != "inbox"
                            or tk.get("privacy_level", "SELF_ONLY") != "SELF_ONLY"
                        ):
                            raise ValueError("Hãy xác nhận lại chế độ hộp thư.")
                        caption = tk.get("title") or generate_tiktok_caption(
                            "\n".join(seg.text for seg in translated), fallback_title=stem
                        )
                        create_schedule(
                            dubbed_video,
                            datetime.now(UTC),
                            caption=caption,
                            job_id=job_id,
                            kind="auto",
                            version=(options.get("meta") or {}).get("version", 1),
                            convert_vertical=bool(tk.get("convert_vertical")),
                        )
                        append_job_log(job_dir, "tiktok", "Đã xếp lịch gửi hộp thư.")
                    except Exception as exc:
                        append_job_log(
                            job_dir, "tiktok", f"Chưa gửi được vào hộp thư: {exc}", level="error"
                        )

            _guard_cancelled()
            total_elapsed = time.monotonic() - job_started_at
            last_elapsed = time.monotonic() - stage_state["started_at"]
            last_label = stage_label_vi(stage_state["name"])
            append_job_log(
                job_dir,
                stage_state["name"],
                f"Hoàn tất công đoạn '{last_label}' trong {last_elapsed:.1f}s.",
                level="success",
            )
            mins, secs = divmod(int(total_elapsed), 60)
            append_job_log(
                job_dir,
                "done",
                f"Hoàn thành toàn bộ tác vụ trong {mins}p {secs}s.",
                level="success",
            )
            repo.update_status(job_id, status=JobStatus.DONE, stage="done")
            finalize_active_version(job_dir, out_dir, status="done")
    except _JobCancelledError:
        if job_dir.exists():
            append_job_log(
                job_dir,
                stage_state["name"],
                "Đã dừng tác vụ theo yêu cầu hủy.",
                level="warn",
            )
        return
    except Exception as exc:
        append_job_log(
            job_dir,
            stage_state["name"],
            f"Tác vụ thất bại: {exc}",
            level="error",
        )
        repo.update_status(
            job_id,
            status=JobStatus.FAILED,
            stage=None,
            error_message=f"Tác vụ xử lý thất bại: {exc}",
        )
        finalize_active_version(job_dir, Path(job.output_dir), status="failed")
        raise
    finally:
        source = options.get("source") or {}
        if source.get("input_mode") == "download":
            _cleanup_downloaded_input(job)


def _read_source_language(out_dir: Path, stem: str, config: PipelineConfig) -> str:
    """Doc ngon ngu nguon THAT (Whisper auto-detect, ghi boi process_video_job
    vao `{stem}.source_language.txt`). Fallback ve `config.language` (mac
    dinh tinh tu .env) cho job cu tao truoc khi co file sidecar nay.
    """
    sidecar = out_dir / f"{stem}.source_language.txt"
    if sidecar.exists():
        return sidecar.read_text(encoding="utf-8").strip()
    return config.language


@celery_app.task(name="worker.jobs.job_tasks.translate_job")
def translate_job(job_id: str, target_language: str) -> None:
    repo = JobRepository()
    job = repo.get(job_id)
    if job is None:
        return

    out_dir = Path(job.output_dir)
    stem = Path(job.input_path).stem
    json_path = out_dir / f"{stem}.json"
    if not json_path.exists():
        return

    with open(json_path, encoding="utf-8") as f:
        segments = [SubtitleSegment(**seg) for seg in json.load(f)]

    config = PipelineConfig.from_env()
    source_language = _read_source_language(out_dir, stem, config)
    translate_and_export(segments, source_language, target_language, config.device, out_dir, stem)


def _load_or_translate_segments(
    job: Job, target_language: str, config: PipelineConfig
) -> list[SubtitleSegment]:
    """Doc segment da dich (`{stem}.{lang}.json`) neu da co san (vd. nguoi dung
    tung bam "Dich" rieng truoc do), neu chua co thi tu dich tu segment goc
    (`{stem}.json`) - dung boi dub_job de nguoi dung chi can bam 1 nut "Dich +
    Long tieng" duy nhat (xem HANDOFF.md Phase 5b), khong bat buoc phai dich
    truoc.
    """
    out_dir = Path(job.output_dir)
    stem = Path(job.input_path).stem

    translated_json_path = out_dir / f"{stem}.{target_language}.json"
    if translated_json_path.exists():
        with open(translated_json_path, encoding="utf-8") as f:
            return [SubtitleSegment(**seg) for seg in json.load(f)]

    with open(out_dir / f"{stem}.json", encoding="utf-8") as f:
        original_segments = [SubtitleSegment(**seg) for seg in json.load(f)]
    source_language = _read_source_language(out_dir, stem, config)
    return translate_and_export(
        original_segments, source_language, target_language, config.device, out_dir, stem
    )


@celery_app.task(name="worker.jobs.job_tasks.dub_job")
def dub_job(
    job_id: str,
    target_language: str,
    voice: str | None = None,
    keep_original_audio: bool = False,
    custom_voice_id: str | None = None,
) -> None:
    repo = JobRepository()
    job = repo.get(job_id)
    if job is None:
        return

    out_dir = Path(job.output_dir)
    stem = Path(job.input_path).stem
    if not (out_dir / f"{stem}.json").exists():
        return

    config = PipelineConfig.from_env()
    segments = _load_or_translate_segments(job, target_language, config)

    work_dir = out_dir / "_work"
    dub_and_export(
        segments=segments,
        target_language=target_language,
        source_video=Path(job.input_path),
        work_dir=work_dir,
        out_dir=out_dir,
        stem=stem,
        # Editor chi co vai lua chon don gian (giong co san hoac giong da
        # clone + giu/xoa tieng goc) - muon tinh chinh sau (ducking, hardsub,
        # toc do...) thi tao job moi tu wizard Upload voi day du buoc.
        options=DubRenderOptions(
            voice=voice,
            original_volume=0.3 if keep_original_audio else 0.0,
            pronunciation=resolve_pronunciation_glossary(target_language),
            custom_voice_ref_audio=_resolve_custom_voice_ref_audio(custom_voice_id),
        ),
    )
