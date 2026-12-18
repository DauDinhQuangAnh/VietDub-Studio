"""Pydantic schema cho API - FE (web/src/lib/types.ts) phai khop cac
truong nay."""

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from pipeline.application.job_helpers import (
    read_job_config,
    read_quality_report,
    summarize_job_config,
)
from pipeline.application.job_versioning import (
    get_active_version_number,
    get_version_count,
)
from pipeline.domain.job_options import JobOptions
from worker.db.database_models import CustomVoice, Job
from worker.jobs.job_progress import stage_progress


class VideoAnalyzeIn(BaseModel):
    url: str


class QualityOptionOut(BaseModel):
    id: str
    label: str
    format: str


class VideoMetadataOut(BaseModel):
    url: str
    title: str
    thumbnail: str | None = None
    duration: int | None = None
    uploader: str | None = None
    source: str | None = None
    qualities: list[QualityOptionOut]


class JobConfigSummaryOut(BaseModel):
    execution_mode: str = "CLOUD_FREE_API"
    input_mode: str = "upload"
    source_url: str | None = None
    source_quality: str | None = None
    source_language: str | None = None
    target_language: str = "vi"
    trim_seconds: int | None = None
    dubbing_enabled: bool = True
    voice: str | None = None
    custom_voice_id: str | None = None
    rate_percent: int = 0
    pitch_hz: int = 0
    pronunciation_domains: list[str] = Field(default_factory=list)
    burn_in: bool = False
    subtitle_animation: str = "classic"
    subtitle_font: str = "Arial"
    subtitle_font_size: int = 48
    subtitle_highlight_color: str = "#FACC15"
    subtitle_box_width_pct: float = 84.0
    original_volume: float = 0.0
    dub_volume: float = 1.0
    ducking: bool = False
    broadcast_mastering: bool = True
    preserve_original_music: bool = False
    original_music_volume: float = 0.95
    bgm_enabled: bool = False
    bgm_filename: str | None = None
    bgm_volume: float = 0.22
    bgm_ducking: bool = True
    bgm_ducking_strength: str = "medium"
    bgm_trim_start_sec: float = 0.0
    bgm_trim_end_sec: float | None = None
    bgm_loop: bool = True
    output_format: str = "mp4"
    render_quality: str = "balanced"
    tiktok_auto_publish: bool = False
    tiktok_mode: str | None = None
    trim_end_seconds: float | None = None
    hook_trim_leading_silence: bool = False
    hook_teaser_mode: str = "off"
    hook_teaser_duration_sec: float = 2.2
    hook_teaser_start_sec: float | None = None
    hook_teaser_badge_text: str | None = None
    hook_verbal_mode: str = "off"
    hook_verbal_text: str | None = None
    parent_job_id: str | None = None
    root_job_id: str | None = None
    parent_filename: str | None = None


class JobVersionOut(BaseModel):
    version: int
    job_id: str
    filename: str
    status: str
    created_at: datetime | str
    is_current: bool
    is_latest: bool = True
    has_video: bool = False
    quality_score: int | None = None
    quality_grade: str | None = None
    changes: list[str] = Field(default_factory=list)
    parent_job_id: str | None = None
    config_summary: JobConfigSummaryOut | None = None


class JobConfigOut(BaseModel):
    job_id: str
    filename: str
    status: str
    created_at: datetime
    available: bool
    can_reuse_source: bool
    source_mode: str
    source_url: str | None = None
    source_file_exists: bool
    current_version: int = 1
    active_version: int = 1
    parent_job_id: str | None = None
    root_job_id: str | None = None
    options: dict[str, Any] | None = None
    summary: JobConfigSummaryOut | None = None
    versions: list[JobVersionOut] = Field(default_factory=list)


class RecreateJobIn(BaseModel):
    options: JobOptions


class JobOut(BaseModel):
    tts_engine: str | None = None
    tts_voice: str | None = None
    tts_fallback: bool | None = None
    id: str
    filename: str
    status: str
    stage: str | None
    stage_label: str
    progress: float  # 0..1
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    current_version: int = 1
    version_count: int = 1
    config_summary: JobConfigSummaryOut | None = None

    @classmethod
    def from_job(cls, job: Job) -> "JobOut":
        fraction, label = stage_progress(job.stage)
        if job.status == "done":
            fraction, label = 1.0, "Hoàn thành"
        metrics = {}
        summary_dict = None
        cur_ver = 1
        ver_count = 1
        if job.output_dir:
            if job.status == "running" and job.stage == "translate":
                from pipeline.application.job_helpers import _read_cached_json

                progress = _read_cached_json(Path(job.output_dir) / "_logs" / "translation.json")
                if isinstance(progress, dict) and progress.get("total", 0) > 0:
                    fraction += (stage_progress("dub")[0] - fraction) * min(
                        1, progress["done"] / progress["total"]
                    )
                    label = progress["label"]
            if job.status == "done":
                saved = read_quality_report(Path(job.output_dir)).get("metrics")
                if isinstance(saved, dict):
                    metrics = saved
            job_dir = Path(job.output_dir).parent
            summary_dict = summarize_job_config(read_job_config(job_dir))
            cur_ver = get_active_version_number(job_dir)
            ver_count = get_version_count(job_dir)
        return cls(
            id=job.id,
            filename=job.filename,
            status=job.status.value,
            stage=job.stage,
            stage_label=label,
            progress=fraction,
            error_message=job.error_message,
            created_at=job.created_at,
            updated_at=job.updated_at,
            current_version=cur_ver,
            version_count=ver_count,
            tts_engine=metrics.get("tts_engine")
            if isinstance(metrics.get("tts_engine"), str)
            else None,
            tts_voice=metrics.get("tts_voice")
            if isinstance(metrics.get("tts_voice"), str)
            else None,
            tts_fallback=metrics.get("tts_fallback")
            if isinstance(metrics.get("tts_fallback"), bool)
            else None,
            config_summary=JobConfigSummaryOut(**summary_dict) if summary_dict else None,
        )


class FileOut(BaseModel):
    name: str
    format: str
    size_bytes: int


class SubtitleGroupOut(BaseModel):
    language: str  # "goc" = phu de goc chua dich
    label: str
    files: list[FileOut]
    preview_text: str | None = None


class VideoOut(BaseModel):
    name: str
    language: str
    size_bytes: int


class JobFilesOut(BaseModel):
    videos: list[VideoOut]
    subtitles: list[SubtitleGroupOut]


class SubtitleSegmentOut(BaseModel):
    start: float
    end: float
    text: str
    speaker: str | None = None


class UpdateSubtitlesIn(BaseModel):
    segments: list[SubtitleSegmentOut]


class TranslateJobIn(BaseModel):
    target_language: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    version: int | None = Field(None, ge=1)


class DubJobIn(TranslateJobIn):
    voice: str | None = None
    keep_original_audio: bool = False
    custom_voice_id: str | None = None


class CustomVoiceOut(BaseModel):
    id: str
    name: str
    created_at: datetime

    @classmethod
    def from_voice(cls, voice: CustomVoice) -> "CustomVoiceOut":
        return cls(id=voice.id, name=voice.name, created_at=voice.created_at)


class VoiceSampleIn(BaseModel):
    broadcast_mastering: bool = True
    engine: Literal["auto", "gemini", "gtts"] = "auto"
    language: str
    voice: str
    rate_percent: int = 0
    pitch_hz: int = 0


class SubtitleAnimationPresetOut(BaseModel):
    id: str
    name: str
    badge: str
    description: str
    recommended_for: str
    default_highlight: str
    preview_class: str


class QualityCheckItemOut(BaseModel):
    name: str
    label: str | None = None
    passed: bool
    value: str | int | float
    target: str


class QualityMetricsOut(BaseModel):
    avg_tempo: float
    fill_ratio_pct: float
    max_start_lead_sec: float
    overlap_pct: float
    overflow_count: int
    broken_endings: int
    pron_false_positives: int
    mean_volume_db: float | None = None
    max_volume_db: float | None = None
    tts_engine: str
    tts_voice: str | None = None
    tts_fallback: bool | None = None


class QualityReportOut(BaseModel):
    available: bool
    schema_version: int | None = None
    overall_score: int | None = None
    grade: str | None = None
    passed: bool | None = None
    metrics: QualityMetricsOut | None = None
    checks: list[QualityCheckItemOut] | None = None


class BatchCreateJobsIn(BaseModel):
    urls: list[str]
    options: JobOptions = Field(default_factory=JobOptions)


class BatchJobErrorOut(BaseModel):
    url: str
    error: str


class BatchCreateJobsOut(BaseModel):
    created: list[JobOut]
    errors: list[BatchJobErrorOut]
