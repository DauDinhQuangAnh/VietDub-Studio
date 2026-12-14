# VietDub Studio — Kiến Trúc Kỹ Thuật & Chuẩn Code

> Tài liệu kỹ thuật hợp nhất duy nhất cho **VietDub Studio** (thay thế các file rời rạc trước đây).

---

## 1. Kiến trúc hệ thống 6 lớp

1. **Ingestion & API (`api/`)**:
   - FastAPI + `GZipMiddleware` + CORS + thread lịch đăng TikTok chạy nền mỗi 15s (`api/main.py`).
   - Hỗ trợ tạo tác vụ đơn (`POST /api/jobs`), tạo hàng loạt 1–15 URL (`POST /api/jobs/batch`), quản lý phiên bản tại chỗ `v1/v2/v3` (`POST /api/jobs/{id}/recreate`, `POST /api/jobs/{id}/rerun`), hủy ngay lập tức (`POST /api/jobs/{id}/cancel`), đọc log từng công đoạn (`GET /api/jobs/{id}/logs`), chất lượng (`GET /api/jobs/{id}/quality`), và đăng/lên lịch TikTok (`/api/tiktok/*`, `/api/schedules/*`).
   - Đọc `job_config.json` và `versions/versions.json` được cache theo `mtime_ns` trong RAM để tránh đọc đĩa lặp lại khi Dashboard poll định kỳ.

2. **Worker & Orchestration (`worker/`)**:
   - Celery worker (`--concurrency=2`, `task_acks_late=False`) thực thi pipeline video trong container có gắn **NVIDIA RTX 4050 CUDA 12** (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) và volume cache model HuggingFace (`hf_cache:/root/.cache/huggingface`).
   - API chạy Alembic trước khi nhận yêu cầu. Docker Compose chờ API khỏe mới khởi động worker. Với SQLite cục bộ, chạy `alembic upgrade head` trước khi khởi động các tiến trình. Mỗi tiến trình dùng lại một engine.
   - `jobs.active_run_id` trỏ tới `job_runs.id`. Một lượt có khóa duy nhất theo job và phiên bản. API ghi trạng thái chờ và cấp ID trước khi gửi Celery. Worker chỉ nhận lượt còn ở trạng thái chờ bằng UPDATE có điều kiện. Hủy hoặc xóa sẽ thu hồi quyền ghi của lượt đó.
   - `worker/jobs/run_orchestrator.py` điều phối các bước. Mỗi 30 giây worker cập nhật heartbeat. Bộ lập lịch đánh dấu lỗi khi một lượt chờ quá 120 phút hoặc đang chạy nhưng mất tín hiệu quá 10 phút. Người dùng có thể chạy lại sau khi kiểm tra.
   - Phiên bản đầu dùng `output/`. Lượt sau dùng `output_<run_id>/` và có log riêng trong `_logs/`. Mỗi `versions/vN/` lưu cấu hình và đường dẫn tương đối tới kết quả. Bộ đọc vẫn hỗ trợ thư mục `versions/vN/output/` cũ. Video không cần sao chép khi tạo phiên bản.

3. **STT & Dịch thuật (`pipeline/application/`, `pipeline/infrastructure/`)**:
   - **Media download (`media_downloader.py`)**: `yt-dlp` ưu tiên H.264 (`avc1`) + AAC (`mp4a`) `<=1080p` để tránh AV1 4K nặng CPU.
   - **STT**:
     - `GPU_LOCAL` sử dụng Faster Whisper. `CLOUD_FREE_API` sử dụng Groq và có thể chuyển sang nhận diện cục bộ. Các bước có thể dùng CUDA lấy khóa hệ điều hành theo GPU. Tất cả worker cần cùng thư mục lưu trữ.
     - Image mặc định có CTranslate2 và FFmpeg. Tính năng tùy chọn cần thêm thư viện tương ứng, chẳng hạn Torch và WhisperX cho căn thời gian bằng WhisperX.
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
   - Các thành phần tạo video, bảng điều khiển và không gian làm việc nằm trong `web/src/features/`. Bảng điều khiển hỏi lại sau 3 giây khi có việc, 30 giây khi rảnh. Trình phát, tải, tạo caption và gửi dùng cùng phiên bản và tên tệp.
   - Trình sửa lưu bản nháp trong `drafts/vN/`. Xuất, dịch và lồng tiếng tạo lượt mới. Chạy lại luôn tắt tự gửi. Mở cấu hình cũ hoặc preset HTX chuyển `pop_scale` sang `karaoke_pop` khi đọc.
   - Gửi thủ công, tự động và hẹn giờ đều dùng `schedules` và `publish_tasks`. Khi nâng cấp, lịch JSON chưa hoàn tất chuyển sang `held` để người dùng xem lại. Chỉ gửi inbox qua sandbox. Video dọc giữ nguyên khung hình. Chỉ hủy lịch chờ khi có lựa chọn rõ ràng.
   - `SEND_TO_USER_INBOX` xác nhận đã gửi vào hộp thư. `PUBLISH_COMPLETE` xác nhận đăng trực tiếp cho lịch sử cũ. `FAILED` là lỗi từ xa. Mã đang xử lý hoặc chưa rõ được đối soát theo ID, không phát lại video. Quá 15 phút mất quyền giữ lịch, lượt chuyển sang `unknown`. Nếu chưa nhận ID thì cần đối chiếu thủ công.

### Tái sử dụng kết quả

Bộ nhớ đệm ở `storage/<job_id>/stage_cache/<khóa>/` nằm ngoài thư mục tạm. Khóa tính theo nội dung nguồn, đoạn cắt, cấu hình từng bước và phiên bản thuật toán. Mỗi lần ghi dùng tệp tạm rồi đổi tên. Kiểm tra SHA-256 khi đọc. Đặt `VIETDUB_STAGE_CACHE=0` để tắt bộ nhớ đệm theo bước. Bộ nhớ đệm giọng từng câu vẫn ở `output/tts_cache/`.

| Thay đổi | Kết quả tái sử dụng nếu còn hợp lệ |
| --- | --- |
| Phông chữ, màu, vị trí | Nhận diện, bản dịch, giọng, nhịp và video sạch chưa gắn chữ |
| Định dạng hoặc âm lượng | Nhận diện, bản dịch, track giọng và nhạc đã tách |
| Giọng, tốc độ, cao độ | Nhận diện và bản dịch. Câu còn đúng khóa giữ lại WAV |
| Từ điển dịch, ngôn ngữ đích | Nhận diện và nhạc gốc |
| Nguồn, thời gian cắt | Tạo khóa mới và nhận diện lại |

Video từ các bản cũ có thể chưa có track giọng hay bản phối sạch. Lượt đầu sẽ bổ sung dữ liệu thiếu. Khi tệp cũ thiếu dấu vết đầu vào, ứng dụng đối chiếu cấu hình đã lưu để tận dụng phụ đề tương thích.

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
- Sửa `JobOptions` ở `pipeline/domain/job_options.py` và chạy `python -m pipeline.domain.generate_options` từ thư mục gốc. CI kiểm tra tệp TypeScript được sinh, OpenAPI, Vitest, build và Playwright.
- Trong `web/`, dùng `npm ci`, `npm test`, `npm run build` rồi `npm run e2e`. Playwright dùng Chrome trên Windows và Chromium trên CI. Hai kích thước kiểm tra là 412 × 915 và 1440 × 915. Dữ liệu trình duyệt được mô phỏng.
- Đặt `TEST_POSTGRES_URL` chỉ tới PostgreSQL thử nghiệm độc lập nếu cần kiểm tra song song và migration trên cả hai hệ quản trị. Kiểm thử có ghi dữ liệu vào DB này.
