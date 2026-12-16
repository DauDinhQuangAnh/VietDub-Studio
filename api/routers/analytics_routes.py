"""Manual TikTok Studio and Affiliate snapshots. No network or publishing side effects."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from unicodedata import normalize
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from pipeline.application.job_versioning import has_output_video, resolve_version_paths
from worker.db.database import get_session_factory
from worker.db.database_models import AnalyticsSnapshot as Snapshot
from worker.db.database_models import Job

router = APIRouter(prefix="/analytics", tags=["analytics"])
Count = Annotated[int, Field(strict=True, ge=0, le=1_000_000_000_000)]
CONFLICT = "Số liệu đã thay đổi ở cửa sổ khác. Hãy tải lại trước khi sửa."


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Product(Payload):
    name: str = Field(min_length=1, max_length=120)
    clicks: Count
    orders: Count
    commission: Count


class Channel(Payload):
    kind: Literal["channel"]
    followers: Count


class Video(Payload):
    kind: Literal["video"]
    job_id: str = Field(min_length=1, max_length=36)
    version: int = Field(strict=True, ge=1, le=1_000_000)
    views: Count
    follows: Count
    products: list[Product] = Field(default_factory=list, max_length=50)

    @field_validator("products")
    @classmethod
    def distinct_names(cls, items):
        if len({normalize("NFC", " ".join(p.name.split()).casefold()) for p in items}) != len(
            items
        ):
            raise ValueError("Một sản phẩm chỉ được nhập một lần trong cùng video và ngày.")
        return items


class Entry(Payload):
    day: date
    revision: str | None = Field(default=None, max_length=36)
    data: Channel | Video = Field(discriminator="kind")


def view(row):
    return {"day": row.day, "title": row.title, "revision": row.revision, "data": row.data}


@router.get("")
def history() -> list[dict]:
    with get_session_factory()() as db:
        return [
            view(row)
            for row in db.scalars(select(Snapshot).order_by(Snapshot.day.desc(), Snapshot.scope))
        ]


@router.put("")
def save(body: Entry) -> dict:
    if body.day > datetime.now(timezone(timedelta(hours=7))).date():
        raise HTTPException(422, "Ngày ghi nhận phải là hôm nay hoặc trước đó.")
    data = body.data
    scope = "channel" if isinstance(data, Channel) else f"{data.job_id}:{data.version}"
    token = str(uuid4())
    payload = data.model_dump()
    try:
        with get_session_factory().begin() as db:
            previous = db.get(Snapshot, (scope, body.day))
            if previous:
                title = previous.title
                changed = db.execute(
                    update(Snapshot)
                    .where(
                        Snapshot.scope == scope,
                        Snapshot.day == body.day,
                        Snapshot.revision == body.revision,
                    )
                    .values(revision=token, data=payload)
                )
                if changed.rowcount != 1:
                    raise HTTPException(409, CONFLICT)
            else:
                if body.revision is not None:
                    raise HTTPException(409, CONFLICT)
                title = "Kênh TikTok"
                if isinstance(data, Video):
                    job = db.get(Job, data.job_id)
                    if not job:
                        raise HTTPException(404, "Video không còn trong Studio.")
                    out = Path(job.output_dir)
                    try:
                        _, _, folder, _ = resolve_version_paths(out.parent, out, data.version)
                    except FileNotFoundError as exc:
                        raise HTTPException(404, "Không tìm thấy phiên bản video.") from exc
                    if not has_output_video(folder):
                        raise HTTPException(422, "Phiên bản này chưa có video xuất.")
                    title = job.filename
                db.add(
                    Snapshot(scope=scope, day=body.day, revision=token, title=title, data=payload)
                )
    except IntegrityError as exc:
        raise HTTPException(409, CONFLICT) from exc
    return {"day": body.day, "revision": token, "title": title, "data": payload}


@router.delete("/{revision}")
def remove(revision: str) -> dict:
    with get_session_factory().begin() as db:
        if db.execute(delete(Snapshot).where(Snapshot.revision == revision)).rowcount != 1:
            raise HTTPException(409, CONFLICT)
    return {"deleted": True}
