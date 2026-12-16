"""CRUD job + file ket qua. Logic tao job/tao lai/nhom file port 1:1 tu
wizard Streamlit cu (worker/pages/1_Upload.py, 2_Dashboard.py) - options dict
giu NGUYEN schema nen Celery worker khong doi gi.
"""

import json
import shutil
import uuid
from contextlib import suppress
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from api.api_schemas import (
    BatchCreateJobsIn,
    BatchCreateJobsOut,
    BatchJobErrorOut,
    DubJobIn,
    FileOut,
    JobConfigOut,
    JobConfigSummaryOut,
    JobFilesOut,
    JobOut,
    JobVersionOut,
    RecreateJobIn,
    SubtitleGroupOut,
    SubtitleSegmentOut,
    TranslateJobIn,
    UpdateSubtitlesIn,
    VideoAnalyzeIn,
    VideoMetadataOut,
    VideoOut,
)
from api.database import job_repo
from pipeline.application.job_helpers import (
    MAX_BATCH_URLS,
    QUALITY_REPORT_FILENAME,
    build_batch_job_options,
    is_valid_media_url,
    normalize_batch_urls,
    read_job_config,
    read_quality_report,
    summarize_job_config,
)
from pipeline.application.job_logger import read_job_logs
from pipeline.application.job_versioning import (
    get_active_version_number,
    list_job_versions,
    prepare_new_job_version,
    resolve_version_paths,
    version_dir,
)
from pipeline.application.stage_cache import atomic_write, encode, restore_segments
from pipeline.application.video_hook import HOOK_SOURCE_POINTER, hook_source_path
from pipeline.infrastructure.media_downloader import analyze_video, sanitize_filename
from worker.config import AppConfig
from worker.db.database_models import Job, JobStatus
from worker.jobs.celery_app import celery_app
from worker.jobs.job_tasks import process_video_job

router = APIRouter(prefix="/jobs", tags=["jobs"])

ALLOWED_EXTENSIONS = {"mp4", "mkv", "mov", "wav", "mp3", "m4a"}
ALLOWED_BGM_EXTENSIONS = {"mp3", "wav", "m4a", "aac", "ogg", "flac"}
MAX_FILE_SIZE_MB = 500
MAX_BGM_FILE_SIZE_MB = 100
_INTERNAL_SUFFIXES = (".source_language.txt",)
_INTERNAL_FILES = {QUALITY_REPORT_FILENAME, HOOK_SOURCE_POINTER}
_VIDEO_SUFFIXES = {".mp4", ".mkv", ".mov", ".webm"}
_DOWNLOAD_QUALITIES = {"best", "1080p", "720p", "480p"}


def _dispatch_video_job(job_dir, job_id, rid, options):
    from worker.jobs.job_service import dispatch

    try:
        dispatch(job_repo(), process_video_job, job_dir, job_id, rid, options)
    except Exception as exc:
        raise HTTPException(
            503, "Không gửi được tác vụ. Kiểm tra hàng đợi trước khi thử lại."
        ) from exc


def _safe_options(raw: dict, rerun=False):
    from pydantic import ValidationError

    from pipeline.domain.job_options import normalize_options

    try:
        return normalize_options(raw, disarm=rerun)
    except ValidationError as exc:
        hook_errors = [
            str(err.get("msg", "")).removeprefix("Value error, ")
            for err in exc.errors()
            if tuple(err.get("loc", ()))[:1] == ("hook",)
        ]
        detail = (
            hook_errors[0] if hook_errors else "Cấu hình không hợp lệ. Sandbox chỉ hỗ trợ hộp thư."
        )
        raise HTTPException(422, detail) from exc
    except ValueError as exc:
        raise HTTPException(422, "Cấu hình không hợp lệ. Sandbox chỉ hỗ trợ hộp thư.") from exc


def _protect_schedules(job_id, folder, deleting=False):
    from pipeline.application.schedule_manager import list_schedules

    for row in list_schedules():
        if row.get("job_id") != job_id or row["status"] in ("done", "failed"):
            continue
        if deleting or Path(row["video_path"]).is_relative_to(folder):
            raise HTTPException(409, "Tác vụ còn lịch chờ. Hãy hủy hoặc đối soát lịch trước.")


def _revoke_active_job_task(task_id):
    if task_id:
        with suppress(Exception):
            celery_app.control.revoke(task_id, terminate=True, signal="SIGTERM")


def _write_job_config(job_dir: Path, options: dict) -> None:
    (job_dir / "job_config.json").write_text(
        json.dumps(options, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _get_job(job_id: str) -> Job:
    job = job_repo().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return job


def _stream_upload(upload, target, limit_mb):
    tmp = target.with_name(uuid.uuid4().hex + ".part")
    size = 0
    try:
        with tmp.open("xb") as stream:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit_mb * 1024 * 1024:
                    raise HTTPException(400, f"Tệp vượt quá giới hạn {limit_mb} MB.")
                stream.write(chunk)
        if not size:
            raise HTTPException(400, "Tệp rỗng.")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def _save_bgm_upload(job_dir: Path, bgm_upload: UploadFile) -> tuple[str, str]:
    raw_name = Path(bgm_upload.filename or "bgm.mp3").name
    ext = raw_name.rsplit(".", 1)[-1].lower() if "." in raw_name else ""
    if ext not in ALLOWED_BGM_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Định dạng nhạc nền '.{ext}' chưa hỗ trợ (dùng mp3, wav, m4a, aac, ogg, flac).",
        )
    clean_name = sanitize_filename(raw_name)
    stored_name = f"bgm_{uuid.uuid4().hex[:8]}_{clean_name}"
    job_dir.mkdir(parents=True, exist_ok=True)
    _stream_upload(bgm_upload, job_dir / stored_name, MAX_BGM_FILE_SIZE_MB)
    return stored_name, clean_name


def _create_job_from_options(
    options: dict,
    upload: UploadFile | None = None,
    bgm_upload: UploadFile | None = None,
) -> Job:
    options = _safe_options(options)
    options["meta"] = {**(options.get("meta") or {}), "version": 1}
    job_id = str(uuid.uuid4())
    job_dir = AppConfig.from_env().storage_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    source = options.get("source") or {}
    download = source.get("download") or {}

    if bgm_upload is not None and bgm_upload.filename:
        stored_name, clean_name = _save_bgm_upload(job_dir, bgm_upload)
        bgm_cfg = dict(options.get("background_music") or {})
        bgm_cfg["enabled"] = True
        bgm_cfg["stored_name"] = stored_name
        bgm_cfg["filename"] = clean_name
        options["background_music"] = bgm_cfg

    if upload is not None and upload.filename:
        extension = upload.filename.rsplit(".", 1)[-1].lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400, detail=f"Định dạng '.{extension}' không được hỗ trợ."
            )
        filename = sanitize_filename(Path(upload.filename).name)
        input_path = job_dir / filename
        _stream_upload(upload, input_path, MAX_FILE_SIZE_MB)
        source["input_mode"] = "upload"
        source.pop("download", None)
        options["source"] = source
    elif download.get("url"):
        quality = download.get("quality", "best")
        if quality not in _DOWNLOAD_QUALITIES:
            raise HTTPException(status_code=400, detail="Chất lượng tải video không hợp lệ")
        filename = f"{sanitize_filename(download.get('title') or 'downloaded-video')}.mp4"
        input_path = job_dir / filename
        source["input_mode"] = "download"
        source["download"] = {
            "url": download["url"],
            "quality": quality,
            "title": download.get("title"),
        }
        options["source"] = source
    else:
        raise HTTPException(
            status_code=400, detail="Vui lòng tải tệp lên hoặc nhập đường dẫn video."
        )

    _write_job_config(job_dir, options)
    job = job_repo().create(
        options=options,
        filename=filename,
        input_path=input_path,
        output_dir=job_dir / "output",
        job_id=job_id,
    )
    _dispatch_video_job(job_dir, job.id, job.active_run_id, options)
    return job


@router.post("/source/analyze", response_model=VideoMetadataOut)
def analyze_source(body: VideoAnalyzeIn) -> VideoMetadataOut:
    try:
        metadata = analyze_video(body.url)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return VideoMetadataOut(
        url=metadata.url,
        title=metadata.title,
        thumbnail=metadata.thumbnail,
        duration=metadata.duration,
        uploader=metadata.uploader,
        source=metadata.source,
        qualities=[
            {"id": quality.id, "label": quality.label, "format": quality.format}
            for quality in metadata.qualities
        ],
    )


@router.post("", response_model=JobOut)
def create_job(
    options: str = Form(...),
    file: UploadFile | None = File(default=None),
    bgm_file: UploadFile | None = File(default=None),
) -> JobOut:
    try:
        parsed = json.loads(options)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=400, detail=f"Cấu hình không phải JSON hợp lệ: {exc}"
        ) from exc
    return JobOut.from_job(_create_job_from_options(parsed, file, bgm_file))


@router.post("/{job_id}/bgm")
def upload_job_bgm(job_id: str, bgm_file: UploadFile = File(...)) -> dict:
    """Tai tep nhac nen rieng cho 1 job (dung khi chinh cau hinh tao v2/v3)."""
    job = _get_job(job_id)
    job_dir = Path(job.output_dir).parent
    stored_name, clean_name = _save_bgm_upload(job_dir, bgm_file)
    return {"stored_name": stored_name, "filename": clean_name}


@router.get("/{job_id}/bgm")
def get_job_bgm(job_id: str, name: str | None = Query(default=None)) -> FileResponse:
    """Phat lai tep nhac nen da luu trong job de nghe thu va cat lai khi tao v2."""
    job = _get_job(job_id)
    job_dir = Path(job.output_dir).parent
    stored_name = (name or "").strip()
    if not stored_name:
        cfg = read_job_config(job_dir) or {}
        bgm_cfg = cfg.get("background_music") if isinstance(cfg, dict) else {}
        stored_name = (
            str(bgm_cfg.get("stored_name") or "").strip() if isinstance(bgm_cfg, dict) else ""
        )
    if not stored_name:
        raise HTTPException(status_code=404, detail="Tác vụ này chưa có tệp nhạc nền.")
    safe_path = job_dir / Path(stored_name).name
    if not safe_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp nhạc nền.")
    return FileResponse(safe_path, filename=safe_path.name)


@router.post("/batch", response_model=BatchCreateJobsOut)
def create_batch_jobs(body: BatchCreateJobsIn) -> BatchCreateJobsOut:
    urls = normalize_batch_urls(body.urls)
    if not urls:
        raise HTTPException(
            status_code=400,
            detail="Vui lòng nhập ít nhất 1 đường dẫn video hợp lệ.",
        )
    if len(urls) > MAX_BATCH_URLS:
        raise HTTPException(
            status_code=400,
            detail=f"Tối đa {MAX_BATCH_URLS} đường dẫn video cho mỗi đợt tạo hàng loạt.",
        )

    created: list[JobOut] = []
    errors: list[BatchJobErrorOut] = []
    for url in urls:
        if not is_valid_media_url(url):
            errors.append(BatchJobErrorOut(url=url, error="Đường dẫn video không hợp lệ."))
            continue
        job_options = build_batch_job_options(body.options.model_dump(), url)
        try:
            job = _create_job_from_options(job_options)
            created.append(JobOut.from_job(job))
        except HTTPException as exc:
            errors.append(BatchJobErrorOut(url=url, error=str(exc.detail)))
        except Exception as exc:
            errors.append(BatchJobErrorOut(url=url, error=str(exc)))

    return BatchCreateJobsOut(created=created, errors=errors)


@router.get("", response_model=list[JobOut])
def list_jobs() -> list[JobOut]:
    return [JobOut.from_job(j) for j in job_repo().list_all()]


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str) -> JobOut:
    return JobOut.from_job(_get_job(job_id))


def _resolve_job_version_dirs(job: Job, version: int | None) -> tuple[int, Path, Path, Path]:
    job_dir = Path(job.output_dir).parent
    try:
        return resolve_version_paths(job_dir, Path(job.output_dir), version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{job_id}/quality")
def get_job_quality(job_id: str, version: int | None = Query(default=None)) -> dict:
    job = _get_job(job_id)
    _, _, out_dir, _ = _resolve_job_version_dirs(job, version)
    return read_quality_report(out_dir)


@router.get("/{job_id}/logs")
def get_job_logs(job_id: str, version: int | None = Query(default=None)) -> dict:
    job = _get_job(job_id)
    _, root_dir, out, _ = _resolve_job_version_dirs(job, version)
    return read_job_logs(out / "_logs" if (out / "_logs").is_dir() else root_dir)


@router.get("/{job_id}/config", response_model=JobConfigOut)
def get_job_config(job_id: str, version: int | None = Query(default=None)) -> JobConfigOut:
    job = _get_job(job_id)
    job_dir = Path(job.output_dir).parent
    active_ver = get_active_version_number(job_dir)
    resolved_ver, root_dir, _, _ = _resolve_job_version_dirs(job, version)
    options = read_job_config(root_dir)
    summary_dict = summarize_job_config(options)
    source = (options or {}).get("source") if isinstance(options, dict) else {}
    if not isinstance(source, dict):
        source = {}
    download = source.get("download") if isinstance(source.get("download"), dict) else {}
    source_url = str(download["url"]) if download.get("url") else None
    source_mode = str(source.get("input_mode") or ("download" if source_url else "upload"))
    source_file_exists = _source_path(job, root_dir).is_file()
    can_reuse_source = bool(source_url) if source_mode == "download" else source_file_exists

    versions_raw = list_job_versions(
        job_dir,
        Path(job.output_dir),
        job_id=job.id,
        filename=job.filename,
        active_status=job.status.value,
        active_created_at=job.created_at,
        selected_version=resolved_ver,
    )
    versions = [
        JobVersionOut(
            **{
                **v,
                "config_summary": (
                    JobConfigSummaryOut(**v["config_summary"]) if v["config_summary"] else None
                ),
            }
        )
        for v in versions_raw
    ]
    return JobConfigOut(
        job_id=job.id,
        filename=job.filename,
        status=job.status.value,
        created_at=job.created_at,
        available=options is not None,
        can_reuse_source=can_reuse_source,
        source_mode=source_mode,
        source_url=source_url,
        source_file_exists=source_file_exists,
        current_version=resolved_ver,
        active_version=active_ver,
        parent_job_id=summary_dict.get("parent_job_id") if summary_dict else None,
        root_job_id=summary_dict.get("root_job_id") if summary_dict else None,
        options=options,
        summary=JobConfigSummaryOut(**summary_dict) if summary_dict else None,
        versions=versions,
    )


def _start_new_version_in_place(
    job: Job, edited_options: dict, *, base=None, translate_only=False
) -> JobOut:
    """Luu ban hien tai thanh snapshot v{N} va chay phien ban v{N+1} trong CUNG job_id."""
    if job.status in (JobStatus.QUEUED, JobStatus.RUNNING):
        raise HTTPException(
            status_code=409,
            detail=(
                "Tác vụ đang chạy. Vui lòng đợi phiên bản hiện tại hoàn tất "
                "trước khi tạo phiên bản mới."
            ),
        )

    job_dir = Path(job.output_dir).parent
    prev_cfg = read_job_config(job_dir) or {}
    prev_dl = (prev_cfg.get("source") or {}).get("download") or {}

    input_path = Path(job.input_path)
    if base:
        _, base_folder, _, _ = _resolve_job_version_dirs(job, base)
        input_path = _source_path(job, base_folder)
        prev_dl = ((read_job_config(base_folder) or {}).get("source") or {}).get("download") or {}
    options = _safe_options(edited_options)
    options["meta"].pop("edit_version", None)
    options["meta"].pop("translate_only", None)
    if base:
        options["meta"]["edit_version"] = base
    if translate_only:
        options["meta"]["translate_only"] = True
    source = dict(options.get("source") or {})
    download = (
        dict(source.get("download") or {}) if isinstance(source.get("download"), dict) else {}
    )

    if source.get("input_mode") == "download" and download.get("url"):
        quality = str(download.get("quality") or "best")
        if quality not in _DOWNLOAD_QUALITIES:
            raise HTTPException(status_code=400, detail="Chất lượng tải video không hợp lệ.")
        new_url = str(download["url"]).strip()
        # A different source must never overwrite a previous run.
        if new_url != str(prev_dl.get("url") or "").strip() or quality != str(
            prev_dl.get("quality") or "best"
        ):
            input_path = job_dir / ("source_" + uuid.uuid4().hex) / job.filename
        source["input_mode"] = "download"
        source["download"] = {
            "url": new_url,
            "quality": quality,
            "title": download.get("title") or Path(job.filename).stem,
        }
        options["source"] = source
    else:
        if not input_path.is_file():
            raise HTTPException(
                status_code=400,
                detail=(
                    "Tệp nguồn gốc của tác vụ này không còn trên máy. "
                    "Hãy chọn tệp video mới để tạo lại."
                ),
            )
        source["input_mode"] = "upload"
        source.pop("download", None)
        options["source"] = source

    def prepare(version):
        if get_active_version_number(job_dir) != version - 1:
            raise HTTPException(409, "Lịch sử phiên bản chưa đồng bộ.")
        pointer = version_dir(job_dir, version - 1) / "source_path.txt"
        atomic_write(
            pointer,
            Path(job.input_path).resolve().relative_to(job_dir.resolve()).as_posix().encode(),
        )
        _, updated = prepare_new_job_version(
            job_dir,
            Path(job.output_dir),
            current_status=job.status.value,
            current_created_at=job.created_at,
            filename=job.filename,
            new_options=options,
        )
        return updated

    run = job_repo().reserve(job, options, prepare, input_path)
    if not run:
        raise HTTPException(409, "Đã có lượt chạy mới.")
    _dispatch_video_job(job_dir, job.id, run.id, run.config)
    refreshed = _get_job(job.id)
    return JobOut.from_job(refreshed)


@router.post("/{job_id}/recreate", response_model=JobOut)
def recreate_job_with_config(job_id: str, body: RecreateJobIn) -> JobOut:
    """Tao phien ban moi (v2, v3...) trong CUNG 1 job voi cau hinh da chinh sua."""
    job = _get_job(job_id)
    base = body.options.meta.version if "meta" in body.options.model_fields_set else None
    if base:
        _resolve_job_version_dirs(job, base)
    return _start_new_version_in_place(job, body.options.model_dump(), base=base)


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: str) -> JobOut:
    """Huy tac vu dang cho / dang chay ngay lap tuc va giai phong worker."""
    job = _get_job(job_id)
    if job_repo().update_status(
        job.id,
        JobStatus.FAILED,
        run_id=job.active_run_id,
        error_message="Đã hủy tác vụ theo yêu cầu người dùng.",
    ):
        _revoke_active_job_task(job.active_run_id)
    return JobOut.from_job(_get_job(job.id))


@router.delete("/{job_id}")
def delete_job(job_id: str) -> dict:
    job = _get_job(job_id)
    job_dir = Path(job.output_dir).parent
    _protect_schedules(job.id, job_dir, deleting=True)
    if not job_repo().delete(job.id, job.active_run_id):
        raise HTTPException(409, "Tác vụ hoặc lịch đã thay đổi.")
    if job.status in (JobStatus.RUNNING, JobStatus.QUEUED):
        _revoke_active_job_task(job.active_run_id)
    shutil.rmtree(job_dir, ignore_errors=True)
    return {"deleted": job_id}


@router.post("/{job_id}/rerun", response_model=JobOut)
def rerun_job(job_id: str, version: int | None = None) -> JobOut:
    job = _get_job(job_id)
    resolved, _, _, config_path = _resolve_job_version_dirs(job, version)
    if not config_path.exists():
        raise HTTPException(
            status_code=400,
            detail="Tác vụ này không có tệp job_config.json để chạy lại.",
        )
    raw_options = json.loads(config_path.read_text(encoding="utf-8"))
    return _start_new_version_in_place(job, _safe_options(raw_options, rerun=True), base=resolved)


def _subtitle_paths(job, language, version):
    import re

    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", language):
        raise HTTPException(400, "Ngôn ngữ không hợp lệ.")
    n, _, out, _ = _resolve_job_version_dirs(job, version)
    suffix = "" if language == "goc" else "." + language
    target = out / f"{Path(job.input_path).stem}{suffix}.json"
    if not target.is_file():
        raise HTTPException(404, "Không tìm thấy phụ đề.")
    return target, Path(job.output_dir).parent / "drafts" / f"v{n}" / f"{language}.json"


@router.get("/{job_id}/subtitles/{language}", response_model=list[SubtitleSegmentOut])
def get_subtitles(job_id: str, language: str, version: int | None = None):
    source, draft = _subtitle_paths(_get_job(job_id), language, version)
    return json.loads((draft if draft.exists() else source).read_bytes())


@router.put("/{job_id}/subtitles/{language}")
def update_subtitles(
    job_id: str, language: str, body: UpdateSubtitlesIn, version: int | None = None
):
    job = _get_job(job_id)
    if job.status in (JobStatus.RUNNING, JobStatus.QUEUED):
        raise HTTPException(409, "Đang xử lý.")
    _, draft = _subtitle_paths(job, language, version)
    try:
        segments = restore_segments([s.model_dump() for s in body.segments])
    except ValueError as exc:
        raise HTTPException(422, "Kiểm tra nội dung và thời gian các câu.") from exc
    atomic_write(draft, encode(segments))
    return {"saved": len(segments), "draft": True}


def _export_edits(job, version, body=None):
    resolved, folder, _, _ = _resolve_job_version_dirs(job, version)
    raw = read_job_config(folder)
    if not raw:
        raise HTTPException(404, "Không tìm thấy cấu hình phiên bản.")
    options = _safe_options(raw, rerun=True)
    dub = options["dubbing"]
    translate_only = type(body) is TranslateJobIn
    if body:
        dub.update(enabled=True, target_language=body.target_language)
    if isinstance(body, DubJobIn):
        dub.update(voice=body.voice, custom_voice_id=body.custom_voice_id)
        options["audio"]["original_volume"] = 0.3 if body.keep_original_audio else 0
    updated = _start_new_version_in_place(
        job, options, base=resolved, translate_only=translate_only
    )
    return {"queued": True, "version": updated.current_version}


@router.post("/{job_id}/render")
def render_edits(job_id: str, version: int):
    return _export_edits(_get_job(job_id), version)


@router.post("/{job_id}/translate")
def translate_job_endpoint(job_id: str, body: TranslateJobIn):
    return _export_edits(_get_job(job_id), body.version, body)


@router.post("/{job_id}/dub")
def dub_job_endpoint(job_id: str, body: DubJobIn):
    return _export_edits(_get_job(job_id), body.version, body)


def _source_path(job, folder):
    input_path = Path(job.input_path)
    marker = folder / "source_path.txt"
    if marker.is_file():
        root = Path(job.output_dir).parent.resolve()
        input_path = (root / marker.read_text(encoding="utf8")).resolve()
        if not input_path.is_relative_to(root):
            raise HTTPException(404, "Không tìm thấy tệp.")
    return input_path


def _original_response(job, folder) -> FileResponse:
    input_path = _source_path(job, folder)
    if not input_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp nguồn.")
    media_type = "video/mp4" if input_path.suffix.lower() in (".mp4", ".mkv", ".mov") else None
    return FileResponse(input_path, media_type=media_type, filename=input_path.name)


@router.get("/{job_id}/original")
def download_original(job_id: str, version: int | None = None) -> FileResponse:
    job = _get_job(job_id)
    _, folder, _, _ = _resolve_job_version_dirs(job, version)
    return _original_response(job, folder)


@router.get("/{job_id}/preview-source")
def preview_source(job_id: str, version: int | None = None) -> FileResponse:
    """Video nen cho trinh sua phu de: ban da dung Hook 3 giay (cung timeline voi phu de)
    neu phien ban co dung, nguoc lai la video goc."""
    job = _get_job(job_id)
    _, folder, out_dir, _ = _resolve_job_version_dirs(job, version)
    prepared = hook_source_path(out_dir, Path(job.output_dir).parent)
    if prepared is None:
        return _original_response(job, folder)
    return FileResponse(
        prepared, media_type="video/mp4", filename=f"{Path(job.input_path).stem}.hook.mp4"
    )


def _group_output_files(job: Job, output_dir: Path | None = None) -> JobFilesOut:
    target_dir = output_dir or Path(job.output_dir)
    stem = Path(job.input_path).stem
    if not target_dir.exists():
        return JobFilesOut(videos=[], subtitles=[])
    files = [
        f
        for f in sorted(target_dir.glob("*.*"))
        if f.is_file() and f.name not in _INTERNAL_FILES and not f.name.endswith(_INTERNAL_SUFFIXES)
    ]

    videos = []
    subtitle_files = []
    for f in files:
        if ".dubbed." in f.name and f.suffix.lower() in _VIDEO_SUFFIXES:
            lang = f.name.removeprefix(f"{stem}.").split(".")[0]
            videos.append(VideoOut(name=f.name, language=lang, size_bytes=f.stat().st_size))
        else:
            subtitle_files.append(f)

    groups: dict[str, list[Path]] = {}
    for f in subtitle_files:
        rest = f.name.removeprefix(f"{stem}.")
        lang = rest.split(".")[0] if "." in rest else "goc"
        groups.setdefault(lang, []).append(f)

    subtitles = []
    for lang, group in groups.items():
        label = "Phụ đề gốc" if lang == "goc" else f"Phụ đề đã dịch ({lang})"
        txt = next((f for f in group if f.suffix == ".txt"), None)
        subtitles.append(
            SubtitleGroupOut(
                language=lang,
                label=label,
                files=[
                    FileOut(
                        name=f.name,
                        format=f.suffix.removeprefix(".").upper(),
                        size_bytes=f.stat().st_size,
                    )
                    for f in sorted(group, key=lambda x: x.suffix)
                ],
                preview_text=txt.read_text(encoding="utf-8") if txt else None,
            )
        )
    return JobFilesOut(videos=videos, subtitles=subtitles)


@router.get("/{job_id}/files", response_model=JobFilesOut)
def list_files(job_id: str, version: int | None = Query(default=None)) -> JobFilesOut:
    job = _get_job(job_id)
    _, _, out_dir, _ = _resolve_job_version_dirs(job, version)
    return _group_output_files(job, output_dir=out_dir)


@router.get("/{job_id}/files/{name}")
def download_file(
    job_id: str, name: str, version: int | None = Query(default=None)
) -> FileResponse:
    job = _get_job(job_id)
    _, _, output_dir, _ = _resolve_job_version_dirs(job, version)
    # Chong path traversal: chi chap nhan ten file nam TRUC TIEP trong
    # output_dir (so khop voi danh sach that, khong ghep duong dan tu input).
    target = next((f for f in output_dir.glob("*.*") if f.name == name and f.is_file()), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
    media_type = "video/mp4" if target.suffix in (".mp4", ".mkv") else None
    return FileResponse(target, media_type=media_type, filename=target.name)


@router.post("/{job_id}/subtitles/preview-tts")
def preview_subtitle_tts(
    job_id: str,
    text: str = Form(...),
    language: str = Form("vi"),
    voice: str | None = Form(None),
):
    from fastapi import Response

    from pipeline.infrastructure.edge_tts import synthesize_sample

    if not text.strip():
        raise HTTPException(status_code=400, detail="Văn bản xem trước không được để trống.")

    audio_bytes = synthesize_sample(
        language=language,
        text=text.strip(),
        voice=voice or "vi-VN-NamMinhNeural",
    )
    return Response(content=audio_bytes, media_type="audio/mp3")
