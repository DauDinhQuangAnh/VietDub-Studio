# 🎬 VietDub Studio

> **Nền tảng tự động dịch, lồng tiếng Việt (giọng nam chuẩn phát sóng), xuất khổ dọc 9:16 TikTok & đăng tự động** — chạy trên **GPU NVIDIA RTX (CUDA 12)** tại chỗ hoặc **Cloud API (Gemini / Groq)**.

---

## ✨ Tính năng chính

- **🗣️ Nhận diện lời nói đa chế độ:**
  - **GPU trên máy (`GPU_LOCAL`):** `Faster-Whisper large-v3-turbo` trên CUDA 12 (~18–25 giây cho video 6–10 phút, cache model qua volume `hf_cache`).
  - **Cloud (`CLOUD_FREE_API`):** Groq Whisper Large-v3 / Gemini STT tự động xoay khóa dự phòng.
- **🌐 Dịch ngữ cảnh tự động & phát âm chuẩn (chạy ngầm, không cần cấu hình tay):**
  - Gemini dịch theo đợt lớn (tối đa 100 câu / 12.000 ký tự mỗi đợt — video ≤ 6 phút chỉ 1 request), tự chia đôi khi sai định dạng, tự trích xuất phiên âm cho tên riêng/thuật ngữ ngoại ngữ và dự phòng bằng NLLB offline khi mất mạng hoặc hết quota.
- **🎙️ Lồng tiếng & căn nhịp tự động (Adaptive Pacing):**
  - Hỗ trợ **8 giọng nam tiếng Việt chạy offline hoàn toàn (ONNX CPU, không cần mạng/quota)**: **ZeroTTS** (`Tiến Đạt`, `Gia Huy`, `Quang Minh`, `Hữu Đức`) và **VieNeu v3 Turbo INT8** (`Thái Sơn`, `Thanh Bình`, `Hải Đăng`, `Thiện Minh`), kèm chống lặp câu tự động và chuẩn hóa phát âm tiếng Việt/từ ngoại lai.
  - Mặc định giữ **HTX 250 Hz Clear** (`+8%`) cùng 2 bộ lưu mới **Offline Tự Nhiên · Tiến Đạt** và **Offline Nhanh · Thái Sơn**, phối âm gốc `10%`, giữ nhạc nền & SFX gốc `100%` đồng điệu tách bằng UVR MDX-Net, Broadcast Mastering `-14 LUFS`, limiter `-1.9 dBFS`.
  - Vẫn hỗ trợ **Edge NamMinh**, **Gemini Studio TTS** (khóa 1 tông giọng nam trẻ sáng `style-v3`) và dự phòng gTTS hạ tông nam.
- **📱 Xuất khổ dọc 9:16 TikTok & Phụ đề Cổ điển (mặc định Không dùng):**
  - Mọi video ngang tự chuyển sang khung dọc **`1080×1920`** (nền mờ + video sắc nét ở giữa); video dọc (Shorts/Reels) giữ nguyên khung gốc.
  - Mặc định **Không** gắn chữ và không xuất tệp phụ đề để tối ưu tốc độ. Khi cần chọn **Có**: dùng duy nhất kiểu **Cổ điển** (`Be Vietnam Pro` đậm, viền đen + bóng nhẹ, trải rộng **94%** chiều ngang), đặt **ngay sát bên dưới mép video** (cách `24px`) trong 1 lượt encode duy nhất.
- **⚡ Quy trình tạo video tinh gọn 5 bước:**
  - **Nguồn → Giọng đọc → Phụ đề (Có / Không) → Âm thanh & xuất → Xem lại** (kèm tạo hàng loạt 1–15 URL và quản lý phiên bản `v1/v2/v3` tại chỗ trên cùng `job_id`).
- **Đăng TikTok theo thứ tự**
  - Thêm từng clip từ lúc render, tự viết caption và hashtag khi đến lượt. Có thể gửi bản nháp riêng qua OAuth.

---

## 🚀 Khởi chạy nhanh (Docker — Khuyên dùng)

1. Sao chép `.env.example` thành `.env` và điền `GEMINI_API_KEY` (tùy chọn thêm `GEMINI_BACKUP_API_KEY`, `GEMINI_API_KEYS`, `GROQ_API_KEY`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`).
2. Khởi chạy toàn bộ hệ thống (API, Celery Worker GPU, PostgreSQL, Redis, Web Studio):

```bash
docker compose up -d --build
```

3. Mở trình duyệt tại **http://localhost:5173** (API Swagger tại http://localhost:8000/docs).

> **Chạy cục bộ không cần Docker (Windows):** Bấm đúp `Start Project.bat` (dùng SQLite + hàng đợi cục bộ trong `storage/`) và `Stop Project.bat` để dừng.
>
> **YouTube báo xác thực bot (khi bật VPN/WARP):** Đặt tệp `cookies.txt` vào `storage/cookies.txt` (Docker tự nạp qua `YTDLP_COOKIES_FILE=/app/storage/cookies.txt`) hoặc loại trừ domain YouTube trong Split Tunnel của VPN.

---

## 🔧 Cơ chế vận hành chính

### Dịch dự phòng khi Gemini quá tải
- Mỗi đợt tối đa **100 câu / 12.000 ký tự** (`GEMINI_BATCH_SIZE`, `GEMINI_BATCH_CHARS`), định dạng JSON có `id` từng câu; timeout `25 + 0,5 × số câu` giây.
- Mỗi đợt thử tối đa 3 lần, xoay khóa và model; cặp `(khóa, model)` gặp `429` được nghỉ 10 phút.
- Đợt > 25 câu sai định dạng tự chia đôi và dịch tiếp bằng Gemini; chỉ phần vẫn lỗi mới dùng riêng NLLB (và không lưu cache batch đó). Chỉ chuyển hẳn NLLB khi không có khóa, mọi khóa lỗi xác thực hoặc 2 đợt liên tiếp lỗi.
- Chuẩn bị mô hình NLLB ngoại tuyến (tải ~640 MB một lần):
  ```bash
  docker compose exec celery_worker python -m pipeline.infrastructure.nllb_model
  ```

### Lồng tiếng & dự phòng giọng nam
- **Giọng offline tiếng Việt (`local:*`):** 4 giọng **ZeroTTS ONNX** (`Tiến Đạt`, `Gia Huy`, `Quang Minh`, `Hữu Đức`) và 4 giọng **VieNeu v3 Turbo ONNX INT8** (`Thái Sơn`, `Thanh Bình`, `Hải Đăng`, `Thiện Minh`). Chạy trực tiếp trên ONNX Runtime CPU (nạp mô hình từ `LOCAL_TTS_MODELS_DIR=/app/storage/local_tts_models`, cache trong RAM theo tiến trình, không tranh VRAM GPU), chuẩn hóa đơn vị/ký hiệu tiếng Việt + phiên âm thuật ngữ, tự phát hiện lặp câu/đuôi bất thường và thử lại tối đa 2 lần.
- **HTX 250 Hz Clear** dùng trực tiếp gTTS tiếng Việt + cân cao độ Praat (`250 Hz`) + nâng formant 7,5% + lọc bớt ồm 250/520 Hz.
- **Edge TTS (`vi-VN-NamMinhNeural`):** thử 4 lần/câu (backoff `1 → 2,5 → 5s` có jitter, `EDGE_TTS_CONCURRENCY` 1–2); nếu quá 35 giây thăm dò không tạo được câu nào hoặc 3 câu liên tiếp lỗi thì chuyển sang Gemini TTS (mặc định clip ≤ 35 câu qua `GEMINI_TTS_MAX_SEGMENTS`, hoặc bật *Ưu tiên chất lượng giọng*) rồi gTTS hạ tông nam.
- **Gemini TTS (`gemini:*`):** khóa 1 model sau câu đầu, chỉ dẫn giọng nam trẻ trung-sáng (`style-v3`, `temperature=0.25`, `seed=7`), gộp tối đa 5 câu trên `gemini-3.1-flash-tts-preview` và đọc từng câu trên `gemini-2.5-flash-preview-tts`.

---

## 📁 Cấu trúc thư mục

| Thư mục | Vai trò |
|---|---|
| `pipeline/` | Lõi AI & media: `domain/`, `application/` (workflow, pacing, quality gate, versioning, stage cache, scheduler), `infrastructure/` (Whisper, Gemini, TTS, FFmpeg, TikTok), `export/` (ASS/SRT/VTT). |
| `api/` | Backend FastAPI (`main.py`, `api_schemas.py`, `routers/`). |
| `worker/` | Celery worker (`celery_app.py`, `job_tasks.py`, `run_orchestrator.py`), SQLAlchemy models & repositories. |
| `web/` | Frontend React 18 + TypeScript + Vite + Tailwind CSS + TanStack Query + Nginx. |
| `tests/` | Bộ kiểm thử tự động (`pytest` + Vitest + Playwright). |

---

## 🛠️ Lệnh kiểm tra nhanh

```bash
# Lint & format Python
ruff check --fix .
ruff format .

# Unit tests Python (Windows dùng .venv)
pytest

# Build, unit test & E2E frontend
cd web && npm run build && npm test && npx playwright test
```

## Đăng trực tiếp lên TikTok (Host Chrome Bridge)

Tính năng đăng trực tiếp dùng **Google Chrome thật trên Windows** với hồ sơ riêng độc lập (`storage/tiktok_web/chrome_profile/`, đã có trong `.gitignore`) và đăng nhập 1 lần bằng mã QR để giữ nguyên cặp khóa bảo mật thiết bị (`tt-ticket-guard`), tránh làm văng phiên trên điện thoại.

```powershell
# Bật / kiểm tra / tắt cầu nối Chrome cục bộ (chỉ lắng nghe 127.0.0.1:5175)
.\scripts\bridge.ps1
.\scripts\bridge.ps1 -Status
.\scripts\bridge.ps1 -Stop
```

1. Mở [Cài đặt](http://localhost:5173/admin#tiktok-web), kiểm tra nhãn **Chrome Bridge sẵn sàng** và bấm **Đăng nhập bằng Chrome riêng (Quét mã QR)** để quét mã QR 1 lần bằng app TikTok.
2. Tại trang kết quả của video, bấm **✨ AI tự viết** (có nút **Sao chép** nhanh và thông báo cảnh báo chính sách tự ẩn sau 3 giây), kiểm tra chế độ hiển thị (**Công khai** hoặc **Chỉ mình tôi**) rồi bấm **Đăng công khai ngay lên TikTok**.
3. **Gửi vào hộp thư TikTok (OAuth)** vẫn gửi bản nháp thủ công. Studio đã gỡ giao diện chia phần sau render. API cũ `POST /api/schedules/job/{job_id}` vẫn tương thích và được đánh dấu deprecated. Các lịch cũ vẫn do bộ lập lịch OAuth xử lý.

### Hàng đợi tự động đăng TikTok

Tại từng tác vụ, chọn phiên bản, quyền xem và **Thêm vào hàng đợi tự đăng**. Mặc định là **Công khai**. Hàng đợi mới hoạt động ngay. Muốn sắp xếp trước, mở thẻ ở trang chính và bấm **Tạm dừng** trước khi thêm clip. Tạm dừng không hủy lượt đã bắt đầu. Mỗi mục là một job có sẵn, Studio không cắt tệp khi thêm.

- Mỗi 15 giây API xét tối đa một mục theo thứ tự. Đệm 1 chờ clip tiếp theo render xong. Đệm 2 chờ clip thứ hai tiếp theo, không tính mục bỏ qua. Đệm 0 bỏ qua đệm và thời gian chờ cuối.
- Khi thiếu clip đệm hoặc clip đệm lỗi, thời gian chờ cuối tính từ lúc render xong hoặc lần đăng thành công gần nhất trong hàng đợi, tùy mốc nào muộn hơn. Giãn cách tối thiểu vẫn áp dụng. Hai thời gian mặc định là 5 phút.
- Khi có lỗi hoặc cảnh báo rủi ro cao, xử lý mục đầu trước khi tiếp tục. Mô tả sửa lại sẽ được kiểm tra lại. Khi chưa rõ kết quả sau khi khởi động lại, hãy kiểm tra kênh rồi **Đánh dấu đã xong**, **Bỏ qua** hoặc **Thử lại**. Không tự gửi lại.

Agent cục bộ dùng đường dẫn gốc `http://127.0.0.1:5173/api/tiktok/auto-publish`. Đọc `GET /queue` để lấy trạng thái và `item_id`. Ví dụ nội dung `POST /queue` cho hai tác vụ đã tạo, trong đó clip thứ hai dùng phiên bản mới nhất khi đến lượt

```json
{
  "items": [
    {"job_id": "job-1", "version": 1, "visibility": "private"},
    {"job_id": "job-2", "visibility": "private"}
  ],
  "config": {"buffer_ahead": 1, "min_gap_minutes": 5, "tail_delay_minutes": 5, "pause_on_high_risk": true}
}
```

Dùng `PATCH /config` để sửa từng cài đặt. Các lệnh POST gồm `/pause`, `/resume`, `/clear-finished`, `/reorder` (truyền `item_ids` gồm tất cả mục có `status=pending`), `/items/{item_id}/skip`, `/items/{item_id}/mark-done` và `/items/{item_id}/retry` (có thể truyền `caption`). Dùng `DELETE /items/{item_id}` để xóa. Xử lý mục gây dừng sẽ cho hàng đợi chạy tiếp trừ khi người dùng chủ động tạm dừng.

## 📚 Tài liệu
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): Kiến trúc kỹ thuật, Stage Cache, cấu hình Windows/RTX 4050 và chuẩn code.
- [CLAUDE.md](CLAUDE.md): Quy ước phát triển ngắn gọn cho lập trình viên / AI agent.
