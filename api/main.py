"""FastAPI api cho UI React (web/). Chay:

    python -m uvicorn api.main:app --port 8000 --reload

Mac dinh dung SQLite trong storage/; Redis/Postgres qua Docker la tuy chon.
"""

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

load_dotenv()

from api.routers import (  # noqa: E402
    analytics_routes,
    catalog_routes,
    job_routes,
    media_routes,
    preset_routes,
    public_download_routes,
    schedule_routes,
    settings_routes,
    tiktok_routes,
    voice_routes,
)


def _run_database_migrations() -> None:
    """Nang schema len ban moi nhat truoc khi nhan request."""
    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")


def _auto_publish_tick() -> None:
    from api.database import job_repo
    from pipeline.application.tiktok_auto_publish import tick

    try:
        tick(job_repo().get)
    except Exception:
        print("[auto-publish] Không đọc được hàng đợi tự đăng.")


def _scheduler_loop(stop_event: threading.Event) -> None:
    from pipeline.application.schedule_manager import run_due_schedules
    from worker.jobs.job_repository import JobRepository

    publisher: threading.Thread | None = None
    while not stop_event.wait(15.0):
        try:
            JobRepository().recover()
            run_due_schedules()
        except Exception as exc:
            print(f"[scheduler] Lỗi kiểm tra lịch đăng: {exc}")
        try:
            if publisher is None or not publisher.is_alive():
                publisher = threading.Thread(
                    target=_auto_publish_tick, daemon=True, name="tiktok-auto-publish"
                )
                publisher.start()
        except Exception:
            print("[auto-publish] Không khởi chạy được lượt kiểm tra.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from pipeline.application import tiktok_auto_publish
    from worker.db.database import get_session_factory
    from worker.jobs.schedule_repository import import_legacy

    _run_database_migrations()
    import_legacy(get_session_factory())
    try:
        tiktok_auto_publish.recover()
    except Exception:
        print("[auto-publish] Không thể khôi phục hàng đợi. Hãy kiểm tra dữ liệu.")
    stop_event = threading.Event()
    sched_thread = threading.Thread(
        target=_scheduler_loop, args=(stop_event,), daemon=True, name="vietdub-scheduler"
    )
    sched_thread.start()
    try:
        yield
    finally:
        stop_event.set()


app = FastAPI(title="AI Subtitle Studio API", lifespan=lifespan)


@app.middleware("http")
async def _ensure_utf8_json(request: Request, call_next):
    response: Response = await call_next(request)
    ctype = response.headers.get("content-type", "")
    if ctype.lower().startswith("application/json") and "charset=" not in ctype.lower():
        response.headers["content-type"] = "application/json; charset=utf-8"
    return response


app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    expose_headers=["X-TTS-Engine"],
    # Vite dev server (web/) + ngrok tunnel domains - dev dung proxy /api nen thuong
    # khong can CORS, nhung van mo cho truong hop goi thang cong 8000 hoac qua ngrok.
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_origin_regex=r"^https://[a-z0-9-]+\.ngrok(-free)?\.(dev|app|io)$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(analytics_routes.router, prefix="/api")
app.include_router(job_routes.router, prefix="/api")
app.include_router(media_routes.router, prefix="/api")
app.include_router(preset_routes.router, prefix="/api")
app.include_router(catalog_routes.router, prefix="/api")
app.include_router(settings_routes.router, prefix="/api")
app.include_router(public_download_routes.router, prefix="/api")
app.include_router(voice_routes.router, prefix="/api")
app.include_router(tiktok_routes.router, prefix="/api")
app.include_router(schedule_routes.router, prefix="/api")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}
