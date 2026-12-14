# VietDub Studio — Kiến Trúc Kỹ Thuật & Chuẩn Code

> Tài liệu kỹ thuật hợp nhất duy nhất cho **VietDub Studio** (thay thế các file rời rạc trước đây).

---

## 1. Kiến trúc hệ thống 6 lớp

1. **Ingestion & API (`api/`)**:
   - FastAPI + `GZipMiddleware` + CORS + thread lịch đăng TikTok chạy nền mỗi 15s (`api/main.py`).
   - Hỗ trợ tạo tác vụ đơn (`POST /api/jobs`), tạo hàng loạt 1–15 URL (`POST /api/jobs/batch`), quản lý phiên bản tại chỗ `v1/v2/v3` (`POST /api/jobs/{id}/recreate`, `POST /api/jobs/{id}/rerun`), hủy ngay lập tức (`POST /api/jobs/{id}/cancel`), đọc log từng công đoạn (`GET /api/jobs/{id}/logs`), chất lượng (`GET /api/jobs/{id}/quality`), và đăng/lên lịch TikTok (`/api/tiktok/*`, `/api/schedules/*`).
   - Đọc `job_config.json` và `versions_manifest.json` được cache theo `mtime_ns` trong RAM để tránh đọc đĩa lặp lại khi Dashboard poll định kỳ.

2. **Worker & Orchestration (`worker/`)**:
   - Celery worker (`--concurrency=2`, `task_acks_late=False`) thực thi pipeline video trong container có gắn **NVIDIA RTX 4050 CUDA 12** (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) và volume cache model HuggingFace (`hf_cache:/root/.cache/huggingface`).
   - Chống chạy đè task cũ / zombie: `DELETE` và `POST /cancel` đều ghi `.cancelled` + gọi `celery_app.control.revoke(..., terminate=True)`; `process_video_job` kiểm tra `job.status == QUEUED`, `active_task_id.txt` và `cancel_check` xuyên suốt các bước.

3. **STT & Dịch thuật (`pipeline/application/`, `pipeline/infrastructure/`)**:
   - **Media download (`media_downloader.py`)**: `yt-dlp` ưu tiên H.264 (`avc1`) + AAC (`mp4a`) `<=1080p` để tránh AV1 4K nặng CPU.
   - **STT**:
     - `GPU_LOCAL`: `FasterWhisperTranscriber` tự nhận diện CUDA qua `torch` hoặc `ctranslate2.get_cuda_device_count()`, dùng `large-v3-turbo` (`int8_float16`) trên RTX 4050 (~18–25s cho clip 6–10 phút); tự fallback sang `small` (`int8`) nếu chạy trên máy không có CUDA.
     - `CLOUD_FREE_API`: `GeminiTranscriber` / `CloudGroqTranscriber` có kiểm tra độ phủ lời nói (chống bỏ sót đầu clip có nhạc intro), xoay vòng khóa/model an toàn luồng và chia đôi đoạn 30s khi phản hồi rỗng.
   - **Dịch & Phát âm**: `GeminiTranslator` dịch ngữ cảnh tự nhiên sang tiếng Việt; `pronunciation.py` trích xuất từ điển phát âm cho từ ngoại ngữ nhưng bảo vệ tuyệt đối tên riêng tiếng Việt.

4. **Lồng tiếng, Pacing & Mastering (`dubbing_workflow.py`, `pacing_engine.py`, `audio_mixer.py`)**:
   - **100% giọng nam tiếng Việt**: Mặc định `vi-preset:tiktok_review` (`pitch_hz=+10`, `rate_percent=+8%`), hỗ trợ Edge Neural TTS (tự ngắt sớm nếu Microsoft trả `close code 1006` hàng loạt), Gemini Studio TTS (dùng trực tiếp khi người dùng chọn `gemini:*` hoặc fallback cho clip ngắn `<= 35` câu), và `gTTS + rubberband` chạy song song đa luồng (`ThreadPoolExecutor`).
   - **Adaptive Pacing**: Cắt khoảng lặng đầu/cuối song song, giữ sàn tốc độ gọn (`>= 1.06x`, hoặc theo `rate_percent` tới `1.22x`) để không bị kéo chữ ở video nói chậm, tăng tốc giới hạn theo cửa sổ câu gốc (`<= 1.45x`, khẩn cấp `1.65x`) và micro-shift tránh chồng tiếng (`0%` overlap).
   - **Broadcast Mastering**: `highpass=75Hz` + EQ giọng 220Hz/3.2kHz + `acompressor` + `loudnorm (-14 LUFS)` + sidechain ducking tiếng nền + `-movflags +faststart`.
   - **Hardsub Renderer**: FFmpeg `libx264` với preset tối ưu theo chất lượng (`fast=superfast`, `balanced=veryfast`, `high=faster`) + `-movflags +faststart` và 11 font tiếng Việt đã cài sẵn trong `Dockerfile.api`.

5. **Phụ đề hoạt họa & Kiểm định chất lượng (`subtitle_export.py`, `quality_gate.py`)**:
   - 6 preset ASS: `classic`, `karaoke_pop`, `hormozi_bold`, `typewriter_tech`, `cinema_fade`, `neon_glow`, hỗ trợ `box_width_pct`, `font_weight`, `italic`, `uppercase`, căn lề an toàn không cắt dấu tiếng Việt.
   - Tự động xuất `quality_report.json` (điểm `0–100`, hạng `S/A/B/C/D`, 8 tiêu chí định lượng).

6. **Web Studio & Xuất bản TikTok (`web/`, `tiktok_publisher.py`, `video_splitter.py`, `schedule_manager.py`)**:
   - **Frontend**: React 18 + TypeScript + Vite + Tailwind CSS + TanStack Query. Tất cả các trang route đều `React.lazy` + Rollup `manualChunks` (`vendor-react`, `vendor-query`), font hiển thị tải bất đồng bộ không chặn render, Nginx bật `gzip`, cache bất biến `/assets/` và Docker DNS `resolver 127.0.0.11 valid=10s` (chống `502 Bad Gateway` khi restart `api`).
   - **TikTok Publisher**: Chuyển đổi khung dọc **9:16** tối ưu 9× (downscale nền `180×320` trước khi blur + `-preset superfast` + `-c:a copy`), upload multi-chunk đúng chuẩn TikTok Content Posting API v2 (chunk cuối gộp trọn phần dư, không bị `HTTP 416`), chạy nền bất đồng bộ có theo dõi tiến độ.

---

## 2. Cấu hình máy dev & lưu ý môi trường Windows

- **Phần cứng chính**: Windows 11 x64, **NVIDIA GeForce RTX 4050 Laptop GPU (6 GB VRAM)**.
- **Docker Desktop (WSL2)**: `celery_worker` sử dụng trực tiếp RTX 4050 qua `deploy.resources.reservations.devices` (`driver: nvidia`).
- **Windows Smart App Control**: Trên host Windows, `.pyd`/`.dll` của `sqlalchemy`, `torch`, `ctranslate2` và `.venv\Scripts\pytest.exe` có thể bị chặn bởi Smart App Control.
  - Chạy unit test trên host bằng:
    ```powershell
    .\.venv\Scripts\python.exe -m pytest --ignore=tests/test_api_routes.py --ignore=tests/test_job_store.py --ignore=tests/test_migrations.py -q
    ```
  - Chạy test tích hợp FastAPI/SQLAlchemy trực tiếp bên trong container: `docker exec -i vietdub-studio-api-1 python -`.
- **Bảo mật tệp nhạy cảm**: Không bao giờ commit `.env`, `storage/tiktok_tokens.json` hay media trong `storage/`.

---

## 3. Chuẩn code (Python & TypeScript)

### Python (`pipeline/`, `api/`, `worker/`, `tests/`)
- **Công cụ bắt buộc trước khi kết thúc task**: `ruff check --fix .`, `ruff format .`, `pytest`.
- **Độ dài dòng tối đa**: 100 ký tự; type hint đầy đủ cho hàm/phương thức public.
- **Naming**: `snake_case` cho hàm/biến, `PascalCase` cho class, `UPPER_SNAKE_CASE` cho hằng số.
- **Lazy import thư viện nặng**: `torch`, `faster_whisper`, `ctranslate2`, `whisperx`, `pyannote`, `df` chỉ import bên trong thân hàm/method để unit test nhẹ và không bị phụ thuộc GPU/CUDA.
- **Dependency Injection**: Truyền factory/repo qua constructor hoặc tham số tuỳ chọn để dễ test bằng fake/in-memory.
- **Ngôn ngữ hiển thị**: Mọi chuỗi UI, thông báo lỗi API (`detail`, `error_message`), log hướng người dùng phải là **tiếng Việt có dấu**; tránh emoji trong code/comment backend.
- **Giọng mặc định hệ thống**: Luôn chỉ dùng **giọng nam** cho mọi preset, danh mục và fallback.

### Frontend (`web/src/`)
- Kiểm tra build sạch không lỗi TypeScript trước khi xong: `cd web && npm run build` (`tsc -b && vite build`).
- Mọi trang route mới phải khai báo qua `React.lazy()` trong `web/src/StudioApp.tsx`.
- Giữ schema `JobOptions` trong `web/src/lib/api_models.ts` đồng bộ 1:1 với `api/api_schemas.py` và `worker/jobs/job_tasks.py`.
