"""Tich hop TikTok Content Posting API v2 (OAuth 2.0 Desktop PKCE + Upload).

Ho tro 2 che do chinh thuc cua TikTok:
- `inbox`: gui video vao Hop thu / Nhap (Inbox Draft) tren app TikTok (`video.upload`).
- `direct`: dang truc tiep (`video.publish`, mac dinh `SELF_ONLY` trong Sandbox).

Luu y ky thuat quan trong cua TikTok Login Kit for Desktop:
- `code_challenge` su dung HEX digest cua SHA-256 (khong phai base64url).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from pipeline.infrastructure.gemini_translator import DEFAULT_GEMINI_MODEL, GEMINI_API_URL

TIKTOK_AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TIKTOK_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TIKTOK_USER_INFO_URL = (
    "https://open.tiktokapis.com/v2/user/info/?fields=open_id,display_name,avatar_url"
)
TIKTOK_INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
TIKTOK_DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
TIKTOK_STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"

TIKTOK_SCOPES = "user.info.basic,video.upload,video.publish"
_PKCE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
_CHUNK_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB/chunk


@dataclass(frozen=True)
class TikTokConfig:
    client_key: str
    client_secret: str
    redirect_uri: str
    storage_dir: Path

    @classmethod
    def from_env(cls) -> TikTokConfig:
        storage_dir = Path(os.environ.get("STORAGE_DIR", "storage"))
        return cls(
            client_key=os.environ.get("TIKTOK_CLIENT_KEY", "").strip(),
            client_secret=os.environ.get("TIKTOK_CLIENT_SECRET", "").strip(),
            redirect_uri=os.environ.get(
                "TIKTOK_REDIRECT_URI", "http://127.0.0.1:5173/api/tiktok/callback"
            ).strip(),
            storage_dir=storage_dir,
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.client_key and self.client_secret)

    @property
    def token_file(self) -> Path:
        return self.storage_dir / "tiktok_tokens.json"

    @property
    def state_file(self) -> Path:
        return self.storage_dir / "tiktok_oauth_state.json"


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = "".join(secrets.choice(_PKCE_ALPHABET) for _ in range(64))
    # TikTok Login Kit for Desktop yeu cau SHA-256 HEX digest (khong dung base64url)
    challenge = hashlib.sha256(verifier.encode("utf-8")).hexdigest()
    return verifier, challenge


def build_auth_url(config: TikTokConfig | None = None) -> str:
    cfg = config or TikTokConfig.from_env()
    if not cfg.is_configured:
        raise ValueError("Chưa cấu hình TIKTOK_CLIENT_KEY và TIKTOK_CLIENT_SECRET trong .env.")

    state = secrets.token_hex(16)
    code_verifier, code_challenge = _generate_pkce_pair()

    cfg.storage_dir.mkdir(parents=True, exist_ok=True)
    cfg.state_file.write_text(
        json.dumps(
            {"state": state, "code_verifier": code_verifier, "created_at": time.time()},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    params = {
        "client_key": cfg.client_key,
        "scope": TIKTOK_SCOPES,
        "response_type": "code",
        "redirect_uri": cfg.redirect_uri,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{TIKTOK_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _post_form(url: str, data: dict[str, str]) -> dict:
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"TikTok API lỗi ({exc.code}): {detail}") from exc


def _post_json(url: str, access_token: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"TikTok API lỗi ({exc.code}): {detail}") from exc


def _fetch_user_profile(access_token: str) -> dict:
    req = urllib.request.Request(
        TIKTOK_USER_INFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return (payload.get("data") or {}).get("user") or {}
    except Exception:
        return {}


def exchange_code_for_token(code: str, state: str, config: TikTokConfig | None = None) -> dict:
    cfg = config or TikTokConfig.from_env()
    if not cfg.state_file.exists():
        raise ValueError("Phiên đăng nhập TikTok không tồn tại hoặc đã hết hạn.")

    saved = json.loads(cfg.state_file.read_text(encoding="utf-8"))
    if saved.get("state") != state:
        raise ValueError("Mã xác thực state không khớp.")

    token_data = _post_form(
        TIKTOK_TOKEN_URL,
        {
            "client_key": cfg.client_key,
            "client_secret": cfg.client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": cfg.redirect_uri,
            "code_verifier": saved["code_verifier"],
        },
    )
    if "access_token" not in token_data:
        raise RuntimeError(f"Không lấy được access_token từ TikTok: {token_data}")

    now = time.time()
    profile = _fetch_user_profile(token_data["access_token"])
    record = {
        "access_token": token_data["access_token"],
        "refresh_token": token_data.get("refresh_token", ""),
        "open_id": token_data.get("open_id", ""),
        "scope": token_data.get("scope", ""),
        "expires_at": now + int(token_data.get("expires_in", 86400)) - 60,
        "display_name": profile.get("display_name") or "Tài khoản TikTok",
        "avatar_url": profile.get("avatar_url") or "",
        "connected_at": now,
    }
    cfg.storage_dir.mkdir(parents=True, exist_ok=True)
    cfg.token_file.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    cfg.state_file.unlink(missing_ok=True)
    return record


def get_connection_status(config: TikTokConfig | None = None) -> dict:
    cfg = config or TikTokConfig.from_env()
    if not cfg.token_file.exists():
        return {
            "configured": cfg.is_configured,
            "connected": False,
            "display_name": None,
            "avatar_url": None,
            "redirect_uri": cfg.redirect_uri,
        }
    data = json.loads(cfg.token_file.read_text(encoding="utf-8"))
    return {
        "configured": cfg.is_configured,
        "connected": bool(data.get("access_token")),
        "display_name": data.get("display_name"),
        "avatar_url": data.get("avatar_url"),
        "scope": data.get("scope"),
        "redirect_uri": cfg.redirect_uri,
    }


def disconnect_tiktok(config: TikTokConfig | None = None) -> None:
    cfg = config or TikTokConfig.from_env()
    cfg.token_file.unlink(missing_ok=True)
    cfg.state_file.unlink(missing_ok=True)


def get_valid_access_token(config: TikTokConfig | None = None) -> str:
    cfg = config or TikTokConfig.from_env()
    if not cfg.token_file.exists():
        raise ValueError("Chưa kết nối tài khoản TikTok. Hãy kết nối trong trang Cài đặt.")

    data = json.loads(cfg.token_file.read_text(encoding="utf-8"))
    if time.time() < float(data.get("expires_at", 0)):
        return str(data["access_token"])

    refresh_token = data.get("refresh_token")
    if not refresh_token:
        raise ValueError("Phiên TikTok đã hết hạn. Vui lòng kết nối lại trong trang Cài đặt.")

    refreshed = _post_form(
        TIKTOK_TOKEN_URL,
        {
            "client_key": cfg.client_key,
            "client_secret": cfg.client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
    )
    if "access_token" not in refreshed:
        raise RuntimeError(f"Làm mới token TikTok thất bại: {refreshed}")

    data["access_token"] = refreshed["access_token"]
    data["refresh_token"] = refreshed.get("refresh_token", refresh_token)
    data["expires_at"] = time.time() + int(refreshed.get("expires_in", 86400)) - 60
    cfg.token_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(data["access_token"])


_STYLE_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "general": (
        "nội dung đa chủ đề (đời sống, kiến thức, tin tức, công nghệ) tại Việt Nam",
        "#kienthuc #doisong #xuhuong #tiktokvn",
    ),
    "lifestyle": (
        "đời sống, mẹo hay, kỹ năng sống và góc nhìn thú vị tại Việt Nam",
        "#doisong #meohay #kynangsong #gocnhin #xuhuong",
    ),
    "info": (
        "kiến thức tổng hợp, khám phá, kinh tế và thông tin hữu ích tại Việt Nam",
        "#kienthuc #thongtin #khampha #hocmoingay #xuhuong",
    ),
    "tech": (
        "công nghệ, AI và đánh giá sản phẩm tại Việt Nam",
        "#congnghe #AI #reviewcongnghe #xuhuong",
    ),
}


def generate_tiktok_caption(
    subtitle_text: str,
    fallback_title: str = "",
    content_style: str = "general",
    part_label: str = "",
) -> str:
    """Dung Gemini viet san caption + hashtag tu nhien cho TikTok (ho tro da chu de:
    doi song, thong tin, kien thuc, cong nghe va gan nhan Phan 1/2, Phan 2/2).
    """
    from pipeline.infrastructure.gemini_translator import (
        iter_gemini_key_model_pairs,
        resolve_gemini_api_keys,
    )

    style_desc, default_tags = _STYLE_DESCRIPTIONS.get(
        content_style.strip().lower(), _STYLE_DESCRIPTIONS["general"]
    )
    prefix = f"[{part_label.strip()}] " if part_label.strip() else ""
    part_tag = ""
    if part_label.strip():
        digits = "".join(ch for ch in part_label.split("/")[0] if ch.isdigit())
        if digits:
            part_tag = f" #phan{digits}"

    api_keys = resolve_gemini_api_keys()
    if not api_keys or not subtitle_text.strip():
        base = fallback_title.strip() or "Video chia sẻ thú vị"
        return f"{prefix}{base} {default_tags}{part_tag}".strip()

    model = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    snippet = subtitle_text.strip()[:3000]
    part_hint = (
        f"Đây là {part_label.strip()} của chuỗi video nhiều phần; hãy mở đầu tự nhiên "
        f"có nhãn [{part_label.strip()}] và nhắc người xem theo dõi các phần còn lại.\n"
        if part_label.strip()
        else ""
    )
    prompt = (
        f"Bạn là biên tập viên nội dung TikTok chuyên về {style_desc}.\n"
        f"{part_hint}"
        "Dựa vào nội dung phụ đề tiếng Việt dưới đây, hãy viết 1 caption TikTok ngắn gọn "
        "(1-2 câu hook hấp dẫn + 4-6 hashtag tiếng Việt đúng chủ đề, tổng dưới 220 ký tự).\n"
        "Chỉ trả về nội dung caption thuần, không giải thích thêm.\n\n"
        f"Nội dung video:\n{snippet}"
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.5},
    }
    encoded = json.dumps(body).encode("utf-8")
    for key, cand_model in iter_gemini_key_model_pairs(api_keys, model):
        req = urllib.request.Request(
            GEMINI_API_URL.format(model=cand_model),
            data=encoded,
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            caption = payload["candidates"][0]["content"]["parts"][0]["text"].strip()
            if caption:
                if prefix and part_label.strip().lower() not in caption.lower():
                    caption = f"{prefix}{caption}"
                return caption[:2200]
        except Exception:
            continue
    base = fallback_title.strip() or "Video chia sẻ thú vị"
    return f"{prefix}{base} {default_tags}{part_tag}".strip()


def convert_to_vertical_9x16(input_video: Path, output_video: Path) -> Path:
    """Chuyen video ngang 16:9 sang khung doc 1080x1920 (nen mo + video o giua).

    Toi uu toc do 5-8x: giam kich thuoc nen xuong 180x320 truoc khi boxblur roi
    phong lai 1080x1920 (cho hieu ung mo muot hon va nhe CPU hon rat nhieu),
    dong thoi giu nguyen luong audio goc (-c:a copy) de khong encode lai am thanh.
    """
    output_video.parent.mkdir(parents=True, exist_ok=True)
    filter_complex = (
        "[0:v]scale=180:320:force_original_aspect_ratio=increase,"
        "crop=180:320,boxblur=4:2,scale=1080:1920:flags=bilinear[bg];"
        "[0:v]scale=1080:-2:force_original_aspect_ratio=decrease[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[vout]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_video),
        "-filter_complex",
        filter_complex,
        "-map",
        "[vout]",
        "-map",
        "0:a:0?",
        "-c:v",
        "libx264",
        "-preset",
        "superfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_video),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        # Fallback encode AAC neu container nguon khong tuong thich stream copy
        cmd[cmd.index("copy")] = "aac"
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    return output_video


def _upload_video_chunks(
    upload_url: str,
    video_path: Path,
    chunk_size: int,
    total_chunk_count: int | None = None,
) -> None:
    """Tai video len TikTok theo dung chuan Content Posting API v2:
    `total_chunk_count = floor(file_size / chunk_size)`, cac chunk dau dai dung
    `chunk_size`, va CHUNK CUOI CUNG gop luon phan du (`chunk_size`..`2*chunk_size-1`)
    de khong bi HTTP 416 Range Not Satisfiable.
    """
    file_size = video_path.stat().st_size
    chunks = total_chunk_count or max(1, file_size // chunk_size)
    with open(video_path, "rb") as f:
        offset = 0
        for idx in range(chunks):
            read_size = (file_size - offset) if idx == chunks - 1 else chunk_size
            data = f.read(read_size)
            if not data:
                break
            end = offset + len(data) - 1
            req = urllib.request.Request(
                upload_url,
                data=data,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(data)),
                    "Content-Range": f"bytes {offset}-{end}/{file_size}",
                },
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                if resp.status not in (200, 201, 206):
                    raise RuntimeError(f"Upload chunk TikTok thất bại ({resp.status})")
            offset = end + 1


def publish_video_to_tiktok(
    video_path: Path,
    title: str,
    mode: str = "inbox",
    privacy_level: str = "SELF_ONLY",
    convert_vertical: bool = False,
    config: TikTokConfig | None = None,
    on_progress=None,
    on_initialized=None,
) -> dict:
    if mode != "inbox" or privacy_level != "SELF_ONLY":
        raise ValueError("Sandbox chỉ hỗ trợ hộp thư.")
    if convert_vertical:
        from pipeline.infrastructure.audio_timing import probe_video_dimensions

        size = probe_video_dimensions(video_path)
        convert_vertical = bool(size and size[0] > size[1])
    if not video_path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp video: {video_path}")

    def _report(msg: str, pct: int) -> None:
        if on_progress is not None:
            on_progress(msg, pct)

    _report("Đang xác thực phiên TikTok...", 15)
    access_token = get_valid_access_token(config)
    upload_path = video_path
    import tempfile

    temp_vertical: Path | None = None
    if convert_vertical:
        _report("Đang chuyển video sang khung dọc 9:16 cho TikTok...", 35)
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as temp:
            temp_vertical = Path(temp.name)
    try:
        if temp_vertical:
            upload_path = convert_to_vertical_9x16(video_path, temp_vertical)
        video_size = upload_path.stat().st_size
        mb = video_size / (1024 * 1024)
        if video_size <= _CHUNK_SIZE_BYTES:
            chunk_size = video_size
            total_chunk_count = 1
        else:
            chunk_size = _CHUNK_SIZE_BYTES
            total_chunk_count = max(1, video_size // chunk_size)

        source_info = {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunk_count,
        }

        if mode == "direct":
            init_url = TIKTOK_DIRECT_INIT_URL
            payload = {
                "post_info": {
                    "title": title[:2200],
                    "privacy_level": privacy_level,
                    "disable_duet": False,
                    "disable_comment": False,
                    "disable_stitch": False,
                },
                "source_info": source_info,
            }
        else:
            init_url = TIKTOK_INBOX_INIT_URL
            payload = {"source_info": source_info}

        _report("Đang khởi tạo phiên đăng bài với TikTok API...", 65)
        init_resp = _post_json(init_url, access_token, payload)
        error_info = init_resp.get("error") or {}
        if error_info.get("code") not in (None, "", "ok"):
            raise RuntimeError(
                f"TikTok từ chối khởi tạo upload: {error_info.get('code')} - "
                f"{error_info.get('message', '')}"
            )

        data = init_resp.get("data") or {}
        upload_url = data.get("upload_url")
        publish_id = data.get("publish_id")
        if not upload_url or not publish_id:
            raise RuntimeError(f"Phản hồi TikTok thiếu upload_url/publish_id: {init_resp}")

        if on_initialized:
            on_initialized(publish_id)
        _report(f"Đang tải tệp video lên TikTok ({mb:.1f} MB)...", 80)
        _upload_video_chunks(upload_url, upload_path, chunk_size, total_chunk_count)
        _report("Đã đẩy video lên TikTok thành công!", 100)
        return {
            "publish_id": publish_id,
            "mode": mode,
            "privacy_level": privacy_level if mode == "direct" else "INBOX_DRAFT",
            "title": title,
            "vertical_9x16": convert_vertical,
        }
    finally:
        if temp_vertical and temp_vertical.exists():
            temp_vertical.unlink(missing_ok=True)


def fetch_publish_status(publish_id: str, config: TikTokConfig | None = None) -> dict:
    access_token = get_valid_access_token(config)
    resp = _post_json(TIKTOK_STATUS_URL, access_token, {"publish_id": publish_id})
    return resp.get("data") or resp
