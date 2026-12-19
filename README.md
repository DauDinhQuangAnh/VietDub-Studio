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
- **🎙️ Lồng tiếng và căn nhịp tự động (Adaptive Pacing)**
  - Job mới bằng tiếng Việt và preset Review Công nghệ HTX dùng **HTX 250 Hz Clear** ở tốc độ +8%. Giọng này dùng gTTS tiếng Việt, rồi điều chỉnh cao độ trung vị bằng Praat và nâng formant 7,5% trước khi phối nhạc. Thanh cao độ điều chỉnh mục tiêu quanh 250 Hz. Các câu vẫn giữ ngữ điệu riêng.
  - Có thể chọn lại NamMinh, Review Công nghệ TikTok hoặc Gemini Studio. Các tác vụ cũ vẫn dùng giọng đã lưu.
  - **Broadcast Mastering** chuẩn hóa lời về -14 LUFS. Riêng giọng Review Công nghệ HTX dùng bộ lọc thông cao 115 Hz, giảm 6 dB quanh 250 Hz và 2,5 dB quanh 520 Hz để bớt ồm. Bộ lọc áp dụng cho giọng nghe thử và phần lời khi xuất video. Nhạc nền được trộn riêng.
- **🎨 Studio phụ đề hoạt họa (6 preset chuẩn TikTok)**:
  - `Classic`, `Karaoke Pop`, `Hormozi Bold`, `Tech Slide`, `Cinema Fade`, `Neon Glow` — hỗ trợ 11 bộ font tiếng Việt đầy đủ dấu trong cả Web Playground lẫn FFmpeg/libass hardsub (`Be Vietnam Pro`, `Montserrat`, `Lexend`, `Oswald`, `Anton`, `Roboto`, `Noto Sans`, `Lora`, `Playfair Display`).
- **⚡ Hook 3 giây đầu (giữ chân TikTok, mặc định tắt)**:
  - Cắt khoảng lặng mở đầu, ghép teaser 1.5–3 giây (tự chọn khoảnh khắc cao trào ở 55%–85% video hoặc chọn mốc) kèm chữ nổi, câu hook mở đầu do AI viết trung thực hoặc tự nhập, và bỏ X giây quảng cáo cuối video. Mọi lớp giọng, nhạc, phụ đề cùng một timeline (xem [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#hook-3-giây-đầu-giữ-chân-tiktok)).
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

Worker dịch theo đợt lớn: mỗi đợt tối đa 100 câu và 12.000 ký tự đầu vào. Có thể đổi bằng `GEMINI_BATCH_SIZE` và `GEMINI_BATCH_CHARS`.

- Video dưới khoảng 6–7 phút chỉ cần 1 request Gemini.
- Video dài hơn chia thành vài đợt có số câu gần bằng nhau. Ví dụ 250 câu chia thành 84 + 84 + 82.
- Gemini trả kết quả dạng JSON có `id` cho từng câu, nên câu bị gộp hoặc thiếu sẽ bị phát hiện ngay.

Mỗi đợt gọi Gemini tối đa 3 lần, xoay qua khóa dự phòng và các model khác. Mỗi đợt mới đều bắt đầu lại từ model chính, trừ khi model chính vừa trả HTTP 429 (hết quota) trên mọi khóa: worker nhớ cặp khóa–model bị 429 trong 10 phút, nên các đợt sau, câu hook và bước phiên âm đi thẳng sang model còn quota. Khóa nào chưa bị 429 vẫn dùng model chính bình thường. Thời gian chờ phản hồi là 25 giây cộng 0,5 giây cho mỗi câu, ví dụ 75 giây cho đợt 100 câu.

Nếu một đợt trên 25 câu bị trả sai định dạng, thiếu dòng hoặc bị cắt, worker chia đôi đợt ngay và dịch lại từng nửa bằng Gemini. Phần vẫn lỗi sau khi chia mới dịch riêng bằng NLLB trên CPU, các đợt sau vẫn dịch bằng Gemini. Log ghi rõ mã HTTP và thông báo lỗi. Worker chỉ chuyển hẳn sang NLLB khi:

- không có khóa;
- mọi khóa bị từ chối xác thực;
- 2 đợt liên tiếp đều lỗi.

Studio hiển thị đợt đang dịch, số câu đã dịch và công cụ đang dùng. Khi chạy lại, worker có thể dùng lại các đợt đã lưu nếu đầu vào, cấu hình và ngữ cảnh dịch còn khớp. Đợt có phần phải dịch bằng NLLB vì Gemini lỗi thì không được lưu, để lần sau dịch lại bằng Gemini.

### Lồng tiếng dự phòng khi Edge TTS lỗi `close code 1006`

Edge TTS là giọng chính (`vi-VN-NamMinhNeural`). Lỗi `close code 1006` (đo ngày 16/12/2026 với `edge-tts` 7.4.2, bản mới nhất) là do Microsoft đóng kết nối trước khi gửi âm thanh cho giọng `vi-VN`. Lỗi không đến từ phiên bản thư viện, việc chặn IP hay cách gộp câu: cùng lúc đó giọng `en-US` vẫn đọc bình thường.

- Mỗi câu thử tối đa 4 lần, mỗi lần một kết nối mới, nghỉ 1 → 2,5 → 5 giây (dao động ±20%) giữa các lần.
- Mỗi tiến trình chỉ mở 1 kết nối Edge cùng lúc (`EDGE_TTS_CONCURRENCY`, tối đa 2), nghỉ ngắn giữa các câu. Khi 2 câu liên tiếp lỗi, worker hạ về 1 kết nối và nghỉ 4 giây rồi mới thử tiếp.
- Nhóm gộp 5 câu lỗi ngay từ đầu thì worker chuyển sang đọc từng câu; lỗi ở chế độ gộp không tính vào giới hạn dừng sớm.
- Chưa tạo được câu mới nào sau khoảng 35 giây, hoặc 3 câu liên tiếp đều lỗi: worker coi Edge đang sập và chuyển giọng dự phòng, không treo job.

Với cấu hình tự động và giọng NamMinh Review Công nghệ TikTok, worker chọn giọng theo thứ tự sau. HTX 250 Hz Clear dùng trực tiếp gTTS để giữ đúng âm sắc của mẫu đã duyệt.

1. Edge NamMinh.
2. Nếu đã có khóa, worker thử Gemini TTS khi Edge gặp lỗi. Mặc định bước này áp dụng cho video tối đa 35 câu, có thể điều chỉnh bằng `GEMINI_TTS_MAX_SEGMENTS`. Bật **Ưu tiên chất lượng giọng cho video dài** ở bước Giọng đọc để bỏ giới hạn số câu cho tác vụ đó. Gemini có thể mất thêm thời gian và dùng hạn mức API.
3. gTTS dùng giọng tổng hợp đã chỉnh cao độ. Với preset TikTok Review, hệ số cao độ ở các mức 0, +10, +14 và +20 Hz lần lượt là 0,825, 0,870, 0,888 và 0,915. Mỗi nấc trên thanh chỉnh tạo hệ số riêng. Chênh lệch thực tế phụ thuộc câu đọc. Bộ lọc rubberband giới hạn mức hạ formant ở 12% và tăng độ rõ quanh 3 kHz.

Dùng **Thử giọng dự phòng gTTS** để nghe đúng cấu hình hiện tại trước khi tạo video. Khi nghe thử, tên dịch vụ bên cạnh trình phát cho biết mẫu vừa nhận đến từ đâu. Sau khi xuất, thẻ tác vụ và báo cáo chất lượng hiển thị dịch vụ thực tế. Các bản cũ có thể chỉ có tên dịch vụ.

Khi người dùng chọn giọng `gemini:*`, thứ tự là Gemini → Edge → gTTS. Bước Edge dùng giọng nam mặc định của ngôn ngữ đích (`vi-VN-NamMinhNeural` cho tiếng Việt), vì Edge không đọc được tên `gemini:Fenrir`. Trước đây bước này báo `Invalid voice` rồi rơi thẳng xuống gTTS hạ tông, nghe trầm.

### Gemini TTS giữ 1 chất giọng cho cả video

Gemini TTS là mô hình sinh giọng ngẫu nhiên. Bản cũ gửi từng câu dưới dạng văn bản trần, nên mỗi câu ra một tông khác nhau. Đo trên clip CrunchLabs (11 câu, `gemini:Fenrir`), cao độ dao động từ 183 đến 250 Hz; riêng câu cuối dài ra giọng trầm khoảng 119 Hz. Cách xử lý hiện tại:

- Mỗi request kèm chỉ dẫn giọng cố định: nam trẻ 25–30 tuổi, tông trung-sáng, rõ chữ, năng lượng tự tin kiểu reviewer công nghệ TikTok, nhịp gọn, không trầm ồm, không đọc chậm. Mọi câu giữ cùng cao độ, nhịp và độ to; câu cảm thán và câu hỏi cũng đọc cùng giọng, không hét. Kèm `temperature=0.25` và `seed=7`.
- Mô hình chỉ đọc phần `TRANSCRIPT`. Chép lời lại 11/11 câu không lọt chữ nào của chỉ dẫn.
- Giữ cố định 1 model sau câu đầu tiên thành công. Khi gặp 429, worker thử khóa dự phòng cùng model, rồi chờ theo `retryDelay` (tối đa 45 giây) và thử lại cùng model. Chỉ đổi model khi model đang dùng hết quota hẳn; log có cảnh báo.
- Model `gemini-3.1-flash-tts-preview` đọc liền tối đa 5 câu (450 ký tự) trong 1 request, rồi tách từng câu theo khoảng lặng bằng FFmpeg `silencedetect`. Mỗi câu phải dài ít nhất 0,25 giây và có tốc độ đọc gần trung vị của nhóm.
  - Nếu tách không chắc chắn, worker đọc lại từng câu của nhóm đó. Sau 2 nhóm lỗi liên tiếp, phần còn lại đọc từng câu.
  - Model dự phòng `gemini-2.5-flash-preview-tts` đọc từng câu, vì khi đọc gộp nó chỉ đọc câu đầu rồi trả về khoảng 97 giây im lặng.
  - Lượt đọc gộp chỉ gọi model 3.1, không chờ `retryDelay`. Khi model này gặp 429 trên mọi khóa, worker tắt gộp nhóm cho cả phiên và đọc từng câu ngay. Prompt gộp không bao giờ được gửi sang model 2.5 (trên job `d1919ce0`, việc đó làm mất 5,5 phút).
- Mỗi lần xoay sang khóa dự phòng, chờ `retryDelay`, đổi model, gặp lỗi mạng hoặc 5xx, hay nhận phản hồi không có audio, job log đều có một dòng `[tts] Gemini TTS ...`, nên giao diện không trông như bị treo. Log không in khóa thật, chỉ ghi "khóa chính" hoặc "khóa dự phòng".
- Model trả về phản hồi không có audio 2 lần liền khi kèm chỉ dẫn: worker gửi lời thoại trần cho model đó, vẫn khóa `temperature`/`seed`.
- Worker áp dụng tốc độ và cao độ sau khi tách câu Gemini và khi Edge phải thử lại với thông số trung tính. Các khóa bộ nhớ đệm mới phân biệt bản đã xử lý với bản cũ.
- Gói miễn phí giới hạn số request TTS mỗi ngày cho từng model trên từng khóa. Khi hết, Gemini trả 429 với `retryDelay` khoảng 22 giờ và worker chuyển sang giọng dự phòng.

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
