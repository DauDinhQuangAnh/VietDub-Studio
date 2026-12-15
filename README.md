# 🎬 VietDub Studio

> **Nền tảng tự động lồng tiếng, tạo phụ đề hoạt họa (Animated Subtitles) & xuất bản TikTok tự động** — chạy song song **GPU NVIDIA RTX (CUDA 12)** tại chỗ hoặc **Cloud API (Gemini / Groq)**, tối ưu chuyên sâu cho dịch & lồng tiếng Việt (giọng nam chuẩn phát sóng).

---

## ✨ Tính năng nổi bật

- **🗣️ Nhận diện lời nói đa chế độ**:
  - **GPU trên máy (`GPU_LOCAL`)**: `Faster-Whisper large-v3-turbo` chạy trực tiếp trên **NVIDIA CUDA 12** (~18–25 giây cho video 6–10 phút, cache model qua volume `hf_cache`).
  - **Dịch vụ đám mây (`CLOUD_FREE_API`)**: Gemini 2.5 / 3 Flash STT & Groq Whisper với cơ chế xoay khóa dự phòng tự động + kiểm tra độ phủ lời nói (không bỏ sót đầu clip).
- **🌐 Dịch ngữ cảnh & từ điển phát âm chuẩn**:
  - Gemini context-aware translation giữ mạch kể chuyện tự nhiên, bảo toàn thuật ngữ công nghệ / đời sống / tài chính và đơn vị tiền tệ.
  - Tự động trích xuất từ điển phát âm cho từ viết tắt & thương hiệu ngoại ngữ mà không làm sai tên riêng tiếng Việt.
- **🎙️ Lồng tiếng giọng nam & căn nhịp tự động (Adaptive Pacing)**:
  - 100% giọng nam tiếng Việt (`NamMinh` presets, `Gemini Studio` voices, fallback `gTTS + rubberband`), mặc định tông sáng `+10Hz` & nhịp gọn `+8%` chống lê thê.
  - Chuỗi **Broadcast Mastering (`-14 LUFS`)**: High-pass 75 Hz, EQ giọng nói, Compressor, Sidechain Ducking tiếng nền.
- **🎨 Studio phụ đề hoạt họa (6 preset chuẩn TikTok)**:
  - `Classic`, `Karaoke Pop`, `Hormozi Bold`, `Tech Slide`, `Cinema Fade`, `Neon Glow` — hỗ trợ 11 bộ font tiếng Việt đầy đủ dấu trong cả Web Playground lẫn FFmpeg/libass hardsub (`Be Vietnam Pro`, `Montserrat`, `Lexend`, `Oswald`, `Anton`, `Roboto`, `Noto Sans`, `Lora`, `Playfair Display`).
- **✂️ Cắt nhiều phần tròn câu & Lên lịch đăng TikTok tự động**:
  - Cắt video dài thành 2–10 phần theo ranh giới câu tự nhiên, tự chuyển khung dọc **9:16**, AI tự viết caption + hashtag viral và đăng/lên lịch qua TikTok Content Posting API v2 (hỗ trợ upload multi-chunk cho tệp lớn > 100 MB).
- **🕓 Quản lý phiên bản tại chỗ (`v1`, `v2`, `v3`) & Nhật ký thời gian thực**:
  - Chỉnh cấu hình tạo phiên bản mới ngay trên cùng `job_id` (tái sử dụng tệp nguồn đã tải & cache TTS), xem so sánh thay đổi (`Δ`) và theo dõi log từng công đoạn kèm bảng điểm chất lượng đầu ra (`Quality Gate`).

---

## 🏗️ Kiến trúc tổng quan

```mermaid
flowchart LR
    A["YouTube / Upload / Batch"] --> B["yt-dlp 1080p H.264"]
    B --> C["STT: RTX CUDA Whisper / Cloud Gemini"]
    C --> D["Dịch bằng Gemini hoặc NLLB + Từ điển phát âm"]
    D --> E["TTS Giọng Nam + Adaptive Pacing"]
    E --> F["Broadcast Mastering (-14 LUFS) + LibASS Hardsub"]
    F --> G["Quality Gate + Versioning (v1/v2/v3)"]
    G --> H["Web Studio (React/Vite) & TikTok Auto-Publisher"]
```

---

## 🚀 Khởi chạy nhanh (Docker — Khuyên dùng)

1. Sao chép `.env.example` thành `.env` và điền `GEMINI_API_KEY` (tuỳ chọn thêm `GEMINI_BACKUP_API_KEY`, `GROQ_API_KEY`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`).
2. Chạy toàn bộ hệ thống (API, Celery Worker GPU CUDA 12, PostgreSQL, Redis, Web Studio):

```bash
docker compose up -d --build
```

3. Mở trình duyệt tại **http://localhost:5173** (API Swagger tại http://localhost:8000/docs).

> **Chạy cục bộ không cần Docker (Windows):** Bấm đúp `Start Project.bat` (dùng SQLite + hàng đợi cục bộ trong `storage/`) và `Stop Project.bat` để dừng.

### Dịch dự phòng khi Gemini quá tải

Worker dịch theo đợt tối đa 20 câu. Mỗi đợt gọi Gemini tối đa 3 lần, với thời gian chờ phản hồi 25 giây mỗi lần. Nếu không có khóa hoặc Gemini vẫn lỗi, worker chuyển sang NLLB trên CPU cho phần còn lại của lần chạy. Studio hiển thị số câu đã dịch và công cụ đang dùng. Khi chạy lại, worker có thể dùng lại các đợt đã lưu nếu đầu vào, cấu hình và ngữ cảnh dịch còn khớp.

Để chuẩn bị trước khi mất mạng, chạy lệnh sau một lần khi worker đang hoạt động.

```bash
docker compose exec celery_worker python -m pipeline.infrastructure.nllb_model
```

Trên Windows chạy trực tiếp, dùng `python -m pipeline.infrastructure.nllb_model` trong môi trường của dự án. Lần đầu cần mạng để tải khoảng 640 MB. Worker kiểm tra SHA-256 và lưu mô hình vào thư mục `vietdub-nllb` trong bộ nhớ đệm Hugging Face. Bước dịch bằng NLLB sau đó chạy được ngoại tuyến. Các bước khác như tạo giọng nói vẫn có thể cần mạng.

[NLLB-200 bản INT8](https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8) có giấy phép CC BY-NC 4.0. Hãy kiểm tra điều kiện sử dụng trước khi dùng cho dự án thương mại và rà lại bản dịch, nhất là tên riêng và thành ngữ.

---

## 📁 Cấu trúc thư mục

| Thư mục | Vai trò |
|---|---|
| `pipeline/` | Lõi xử lý AI & media: `domain/`, `application/` (workflows, pacing, quality gate, versioning, logger, scheduler), `infrastructure/` (Whisper, Gemini, TTS, FFmpeg, TikTok), `export/` (ASS/SRT/VTT). |
| `api/` | Backend FastAPI (`main.py`, `api_schemas.py`, `routers/`: jobs, catalog, media, schedules, settings, tiktok, voices). |
| `worker/` | Celery worker (`celery_app.py`, `job_tasks.py`), SQLAlchemy models & repositories. |
| `web/` | Frontend React 18 + TypeScript + Vite + Tailwind CSS + TanStack Query (route-level code splitting + Nginx gzip/cache). |
| `tests/` | Bộ kiểm thử tự động (`pytest`). |

---

## 🛠️ Lệnh phát triển & kiểm thử

```bash
# Lint & format Python
ruff check --fix .
ruff format .

# Unit tests Python
pytest

# Build kiểm tra TypeScript + Vite frontend
cd web && npm run build
```

---

## 📚 Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Tài liệu kỹ thuật hợp nhất: kiến trúc 6 lớp, hợp đồng API/Schema, hạ tầng GPU RTX 4050 và chuẩn code Python/Web. |
| [CLAUDE.md](CLAUDE.md) | Hướng dẫn nhanh & quy ước làm việc trong repo cho lập trình viên / AI coding agent. |
