"""Content-keyed intermediates. Commit metadata last, validate bytes before use."""

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import asdict, is_dataclass
from pathlib import Path

from pipeline.domain.subtitle_types import SubtitleSegment


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(data):
    return json.dumps(
        data,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        default=lambda obj: asdict(obj) if is_dataclass(obj) else str(obj),
    ).encode()


def key(*data):
    return hashlib.sha256(encode(data)).hexdigest()


def atomic_write(dst, data):
    dst.parent.mkdir(parents=True, exist_ok=True)
    temp = dst.with_name(uuid.uuid4().hex + ".tmp")
    try:
        if isinstance(data, Path):
            shutil.copyfile(data, temp)
        else:
            temp.write_bytes(data)
        temp.replace(dst)
    finally:
        temp.unlink(missing_ok=True)


class StageCache:
    def __init__(self, root, source_key, video_key=None):
        self.root = root
        self.source = source_key
        # Chi khac None khi hinh anh nguon khac voi am thanh nguon (vd. chu noi tren teaser
        # cua Hook 3 giay): ban phoi sach phai render lai du giong/nhac tach van dung lai.
        self.video = video_key
        self.enabled = os.getenv("VIETDUB_STAGE_CACHE", "1") != "0"

    def path(self, name, identity):
        return self.root / identity / name

    def load(self, name, identity, media=None, accept=None):
        """`accept(data) -> bool` cho phep bo qua ban luu hop le nhung khong nen dung lai."""
        if not self.enabled:
            return None
        try:
            path = self.path(name, identity)
            doc = json.loads(path.read_bytes())
            if doc["check"] != key(identity, doc["data"], doc["sha256"]):
                return None
            if media and file_hash(path.parent / media) != doc["sha256"]:
                return None
            if accept is not None and not accept(doc["data"]):
                return None
            print(f"[cache] Dùng lại {name}.")
            return doc["data"]
        except (OSError, KeyError, ValueError, TypeError):
            return None

    def save(self, name, identity, data, media=None, source=None):
        if not self.enabled:
            return
        try:
            path = self.path(name, identity)
            digest = None
            if media:
                if not source.is_file() or not source.stat().st_size:
                    return
                digest = file_hash(source)
                atomic_write(path.parent / media, source)
            atomic_write(
                path, encode({"data": data, "sha256": digest, "check": key(identity, data, digest)})
            )
        except OSError:
            print(f"[cache] Không lưu được {name}, tiếp tục xuất kết quả.")


def restore_segments(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Không có phụ đề.")
    result = [SubtitleSegment(**row) for row in rows]
    if not any(s.text.strip() for s in result) or any(
        s.start < 0 or s.end < s.start for s in result
    ):
        raise ValueError("Phụ đề không hợp lệ.")
    return result


def edited_segments(path):
    return restore_segments(json.loads(path.read_bytes()))
