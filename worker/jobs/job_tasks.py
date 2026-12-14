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
from pathlib import Path

from pipeline.application.dubbing_workflow import DubRenderOptions, dub_and_export
from pipeline.application.pronunciation import resolve_pronunciation_glossary
from pipeline.application.translation_workflow import translate_and_export
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.pipeline_settings import PipelineConfig
from worker.db.database_models import Job
from worker.jobs.celery_app import celery_app
from worker.jobs.job_repository import JobRepository
from worker.jobs.run_orchestrator import _resolve_custom_voice_ref_audio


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


@celery_app.task(name="worker.jobs.job_tasks.process_video_job")
def process_video_job(job_id: str, options: dict | None = None):
    from worker.jobs.run_orchestrator import run

    return run(job_id, options, process_video_job.request.id)
