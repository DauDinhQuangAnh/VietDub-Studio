# VietDub Studio — Kiến Trúc Kỹ Thuật & Chuẩn Code

> Tài liệu kỹ thuật hợp nhất duy nhất cho **VietDub Studio**.

---

## 1. Kiến trúc hệ thống 6 lớp

1. **Ingestion & API (`api/`):**
   - FastAPI + `GZipMiddleware` + CORS + thread lịch đăng TikTok chạy nền mỗi 15 giây (`api/main.py`).
   - Hỗ trợ tạo tác vụ đơn (`POST /api/jobs`), hàng loạt 1–15 URL (`POST /api/jobs/batch`), quản lý phiên bản tại chỗ `v1/v2/v3` (`POST /api/jobs/{id}/recreate`, `rerun`), hủy (`cancel`), log thời gian thực (`logs`), báo cáo chất lượng (`quality`), và đăng/lên lịch TikTok (`/api/tiktok/*`, `/api/schedules/*`).
   - Đọc `job_config.json` và `versions/versions.json` được cache theo `mtime_ns` trong RAM.

2. **Worker & Orchestration (`worker/`, `pipeline/application/media_prep.py`, `pipeline/infrastructure/resource_guard.py`):**
   - Celery worker (`--concurrency=${CELERY_CONCURRENCY:-1}`, `task_acks_late=False`) chạy GPU **NVIDIA RTX 4050 CUDA 12** trong Docker (`NVIDIA_DRIVER_CAPABILITIES=compute,utility,video`), cache model HuggingFace qua volume `hf_cache` và cache phiên ONNX **UVR MDX-Net** trong tiến trình.
   - **Tăng tốc encode phần cứng GPU (`h264_nvenc`):** Khi `VIETDUB_USE_NVENC=1` (mặc định) và FFmpeg dò thấy `h264_nvenc` hoạt động, các bước dựng khung 9:16 và gắn phụ đề (`convert_to_vertical_9x16`, `burn_subtitles`) tự động dùng `h264_nvenc` và tự dự phòng sang `libx264` giới hạn luồng (`FFMPEG_ENCODE_THREADS=4`) nếu không có GPU NVENC.
   - **Kiến trúc song song 2 luồng có trần tài nguyên (Bounded 2-Lane Pipeline, bật qua `VIETDUB_PARALLEL_PREP=1`):** Ngay sau khi chuẩn bị xong `input_path`, luồng nền `MediaPrepHandle` (1 thread tuần tự/job) chạy song song với luồng chính (`STT GPU → Dịch Gemini → Phiên âm → TTS`): (1) tách nhạc nền gốc AI **UVR MDX-Net** (`UVR_CPU_THREADS=4`, `allow_spinning=0`, không chiếm `gpu_slot` khi ONNX chạy CPU), nối tiếp (2) dựng sẵn khung dọc 9:16 `vertical_base.mp4` (`h264_nvenc` hoặc `libx264` 4 luồng, lưu `StageCache` khi video ngang & không gắn phụ đề). Mọi công đoạn nặng CPU (UVR, Local ONNX TTS, `libx264`) đều đi qua khóa liên tiến trình `cpu_heavy_slot` (`VIETDUB_CPU_HEAVY_SLOTS=2` × 4 luồng → trần cứng toàn máy ≤ 8/16 luồng ≈ 50% CPU); GPU tiếp tục độc quyền qua `gpu_slot`.
   - API chạy Alembic trước khi mở cổng; Docker chờ API khỏe mới chạy worker. `jobs.active_run_id` trỏ tới `job_runs.id`, worker nhận lượt bằng `UPDATE` có điều kiện và gửi heartbeat mỗi 30 giây.
   - Phiên bản đầu lưu ở `output/`; các lượt sau lưu ở `output_<run_id>/` kèm `_logs/` riêng; `versions/vN/` lưu cấu hình và con trỏ thư mục kết quả (không sao chép video).

3. **STT & Dịch thuật (`pipeline/application/`, `pipeline/infrastructure/`):**
   - **Media download (`media_downloader.py`):** `yt-dlp` ưu tiên H.264 (`avc1`) + AAC (`mp4a`) `<= 1080p`, kèm runtime **Deno + `yt-dlp-ejs`** trong Docker để giải JS challenge YouTube (tránh HTTP 403 trên luồng 1080p). Docker nạp cookie tự động từ `YTDLP_COOKIES_FILE=/app/storage/cookies.txt` nếu tệp tồn tại.
   - **STT:** `GPU_LOCAL` dùng Faster-Whisper (lấy khóa GPU qua `gpu_guard`); `CLOUD_FREE_API` dùng Groq Whisper và tự dự phòng cục bộ.
   - **Dịch & Phát âm (tự động hoàn toàn, không còn bước cấu hình tay trên UI):** `GeminiTranslator` dịch đợt lớn (100 câu / 12.000 ký tự, JSON có `id`), chia đôi thích ứng khi sai định dạng, dự phòng NLLB từng phần khi lỗi; cặp `(khóa, model)` gặp HTTP 429 nghỉ `QUOTA_COOLDOWN_SECONDS = 600` giây. `pronunciation.py` tự trích xuất phiên âm động cho từ ngoại lai và bảo vệ tên riêng tiếng Việt.

4. **Lồng tiếng, Pacing & Mastering (`dubbing_workflow.py`, `pacing_engine.py`, `audio_mixer.py`):**
   - **100% giọng nam tiếng Việt:** Hỗ trợ **8 giọng offline ONNX CPU** (`local:*` trong `pipeline/domain/local_voices.py`, `pipeline/infrastructure/local_vi_tts.py`, nạp từ `LOCAL_TTS_MODELS_DIR=/app/storage/local_tts_models`): 4 giọng **ZeroTTS** (`Tiến Đạt`, `Gia Huy`, `Quang Minh`, `Hữu Đức`) và 4 giọng **VieNeu v3 Turbo INT8** (`Thái Sơn`, `Thanh Bình`, `Hải Đăng`, `Thiện Minh`) kèm chuẩn hóa đơn vị/ký hiệu, chống lặp câu/đuôi bất thường (`detect_audio_anomaly`) và cache phiên ONNX trong tiến trình. Giữ nguyên **HTX 250 Hz Clear** (`vi-preset:htx_clear_250`), Edge `NamMinh`, Gemini Studio (`gemini:*`, `style-v3`) và dự phòng gTTS hạ tông nam (`MALE_GTTS_PITCH_RANGE`, `tone-v2`).
   - **Edge TTS chống `close code 1006`:** 4 lần thử/câu (backoff `1 → 2,5 → 5s` có jitter, `max_retries=0` ở thư viện), `EDGE_GATE` giới hạn 1–2 kết nối/tiến trình, dừng thăm dò sau `EDGE_PROBE_BUDGET_SEC = 35` giây hoặc 3 câu lỗi liên tiếp để chuyển giọng dự phòng.
   - **Adaptive Pacing & Mastering:** Cắt khoảng lặng song song, căn tốc độ theo cửa sổ câu gốc (`0%` overlap), chuẩn hóa `-14 LUFS`, lọc giảm ồm 250/520 Hz cho preset HTX, phối đồng pha giọng gốc mặc định `10%` cùng nhạc nền & SFX gốc tách bằng UVR MDX-Net (`100%`, không ducking mặc định, dùng `ORIGINAL_MUSIC_LEVELER` để giữ độ đồng điệu giữa đoạn có lời và không lời) và limiter cuối `FINAL_LIMITER = alimiter=limit=0.80:attack=5:release=50:level=disabled`.

5. **Khổ dọc 9:16 TikTok & Phụ đề Cổ điển (`subtitle_export.py`, `audio_mixer.py`, `quality_gate.py`):**
   - **Luôn xuất khổ dọc 9:16 TikTok:** Video ngang (`w > h`) tự chuyển sang `1080×1920` (nền mờ `boxblur` + video sắc nét ở giữa); video đã dọc (`h >= w`) giữ nguyên khung gốc.
   - **Phụ đề Cổ điển duy nhất (`tiktok_vertical_subtitle_style`):** Chữ trắng đậm `Be Vietnam Pro`, viền đen + bóng nhẹ, trải rộng **94%** chiều ngang (`box_width_pct = 94`). Trên video ngang chuyển sang `1080×1920`, phụ đề neo mép trên (`\an8`) ngay sát dưới mép video (`+24px`, tối đa `y = 1420px`) và được render cùng bộ lọc 9:16 trong **1 lượt encode duy nhất** (`burn_subtitles(..., vertical_9x16=True)`). Khi chọn **Không** (`burn_in = False`), pipeline bỏ qua hoàn toàn cả việc gắn phụ đề lẫn xuất các tệp `.srt/.vtt/.ass/.txt/.json` để tối ưu tốc độ (chỉ xuất video lồng tiếng khổ dọc 9:16).
   - Tự động xuất `quality_report.json` (`0–100`, hạng `S/A/B/C/D`, 8 tiêu chí định lượng).

6. **Web Studio & Xuất bản TikTok (`web/`, `tiktok_publisher.py`, `video_splitter.py`, `schedule_manager.py`):**
   - React 18 + TypeScript + Vite + Tailwind CSS + TanStack Query, route `React.lazy`, Nginx gzip + DNS `127.0.0.11`.
   - Điều hướng tinh gọn: **Bảng điều khiển · Tải video · Cài đặt** (đã gỡ `/voices` và `/analytics`; thanh mobile 4 ô).
   - Wizard tạo video tinh gọn **5 bước:** **Nguồn → Giọng đọc → Phụ đề (Có / Không) → Âm thanh & xuất → Xem lại** (đã gỡ bước Hook 3 giây, bước Dịch thuật/Thuật ngữ, Subtitle Playground và chèn nhạc nền tùy chọn — chỉ giữ tách nhạc nền gốc AI UVR MDX-Net; `JobOptions` vẫn giữ tương thích ngược khi đọc `job_config.json` cũ).
   - Trình sửa phụ đề (`SubtitleEditor`) còn 3 tab: **Chỉnh sửa phụ đề · Dịch phụ đề · Lồng tiếng lại**, lưu nháp ở `drafts/vN/`.
   - Đăng & hẹn giờ TikTok qua `schedules` và `publish_tasks`, chỉ gửi vào hộp thư (`inbox` / `SELF_ONLY`), tự bỏ qua convert 9:16 nếu video xuất đã là khổ dọc.

### Stage Cache (tái sử dụng kết quả)

Bộ nhớ đệm nằm tại `storage/<job_id>/stage_cache/<khóa>/` (ghi nguyên tử, kiểm tra SHA-256, tắt bằng `VIETDUB_STAGE_CACHE=0`). Khóa nguồn (`source-v2`, `resolve_stage_cache_source_key`) chỉ băm `file_hash(input_path)` và `trim_seconds` (không phụ thuộc `source.download.title` hay tham số URL) và vẫn tương thích ngược với `source-v1` cũ trên đĩa. Track lồng tiếng chỉ tái sử dụng nếu lần trước đọc bằng engine đầu chuỗi (không dùng lại track dự phòng khi chạy lại). Người dùng có thể dọn an toàn các tệp media đệm (WAV/MP4) của các tác vụ đã xong qua trang **Cài đặt** (`GET /api/admin/stage-cache`, `POST /api/admin/cleanup-cache`) mà vẫn giữ nguyên video thành phẩm và tệp JSON bản dịch.

| Thay đổi | Kết quả được tái sử dụng |
| --- | --- |
| Bật/tắt phụ đề cứng | Nhận diện, bản dịch, giọng, nhịp và bản phối sạch (`clean.mp4`) |
| Định dạng hoặc âm lượng | Nhận diện, bản dịch, track giọng và nhạc đã tách |
| Giọng, tốc độ, cao độ | Nhận diện và bản dịch (câu khớp khóa dùng lại từ `tts_cache/`) |
| Ngôn ngữ đích | Nhận diện và nhạc gốc |
| Nguồn hoặc thời gian cắt | Tạo khóa mới và nhận diện lại |

---

## 2. Môi trường phát triển (Windows / RTX 4050)

- **Phần cứng:** Windows 11 x64, NVIDIA GeForce RTX 4050 Laptop GPU (6 GB VRAM), Docker Desktop WSL2.
- **Windows Smart App Control:** Nếu Windows chặn wheel biên dịch SQLAlchemy trên host, chạy:
  ```powershell
  .\.venv\Scripts\python.exe scripts/check_sqlalchemy.py
  .\.venv\Scripts\python.exe -m pytest -q
  ```
- **Bảo mật:** Không bao giờ commit `.env`, `storage/tiktok_tokens.json`, `storage/cookies.txt` hay media trong `storage/`.

---

## 3. Chuẩn code

- **Python (`pipeline/`, `api/`, `worker/`, `tests/`):** `ruff check --fix .`, `ruff format .`, `pytest`; độ dài dòng ≤ 100, type hints cho hàm public, lazy import thư viện AI nặng, không emoji trong code/comment, thông báo người dùng bằng tiếng Việt có dấu, 100% giọng nam mặc định/fallback.
- **Frontend (`web/src/`):** `cd web && npm run build && npm test && npx playwright test`; route khai báo qua `React.lazy()`. Khi đổi `pipeline/domain/job_options.py`, chạy `python -m pipeline.domain.generate_options` để đồng bộ `web/src/lib/options.generated.ts`.
