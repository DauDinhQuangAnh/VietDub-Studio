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
  - Giọng tiếng Việt **khóa cứng** NamMinh preset Review Công Nghệ TikTok (`vi-preset:tiktok_review`, `+8%`, `+10Hz`) cho mọi video: giao diện không còn chọn giọng, tốc độ, cao độ; cấu hình cũ (kể cả `gemini:*`) và API đều bị ép về giọng này. Ngôn ngữ khác vẫn chọn giọng tự do. Fallback `gTTS + rubberband` vẫn là giọng nam.
  - Chuỗi **Broadcast Mastering (`-14 LUFS`)**: High-pass 75 Hz, EQ giọng nói, Compressor, Sidechain Ducking tiếng nền, limiter cuối trần -1,1 dBFS (`level=disabled`) để peak sau AAC luôn dưới 0 dB.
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

1. Sao chép `.env.example` thành `.env` và điền `GEMINI_API_KEY` (tuỳ chọn thêm `GEMINI_BACKUP_API_KEY`, `GROQ_API_KEY`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`). Muốn giọng NamMinh không phụ thuộc Edge, tạo tài nguyên Speech gói F0 trên Azure Portal, rồi chép khóa và vùng (ví dụ `southeastasia`) ở mục Keys and Endpoint vào `AZURE_SPEECH_KEY` và `AZURE_SPEECH_REGION`.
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

Thứ tự giọng dự phòng, đều là giọng nam:

1. Edge NamMinh.
2. Azure AI Speech, chỉ khi `.env` có `AZURE_SPEECH_KEY` và `AZURE_SPEECH_REGION`. Đây là API chính thức của Microsoft, đọc đúng giọng NamMinh với cùng tốc độ và cao độ như Edge, nên video nghe như Edge. Gói F0 miễn phí 0,5 triệu ký tự giọng Neural mỗi tháng.
3. Gemini TTS giọng nam Studio, xoay khóa chính và khóa dự phòng. Gói miễn phí chỉ khoảng 3 request mỗi phút, nên mặc định chỉ dùng cho video tối đa 35 câu; đổi bằng `GEMINI_TTS_MAX_SEGMENTS`.
4. gTTS. Giọng gốc của gTTS là giọng nữ (khoảng 210 Hz), nên worker hạ tông về dải giọng nam (hệ số 0,74–0,80, khoảng 156–168 Hz, ngang NamMinh khoảng 161 Hz). Formant chỉ hạ 12% và có bù độ rõ chữ quanh 3 kHz. Bản cũ hạ 0,66–0,74 kèm formant -30%, nghe trầm đục. Job log ghi cảnh báo mức `warn` khi phải dùng gTTS.

Giọng `gemini:*` không còn chọn được cho tiếng Việt (giọng đã khóa cứng NamMinh). Với ngôn ngữ khác hoặc dữ liệu cũ, nếu Edge nhận giọng `gemini:*` thì dùng giọng nam mặc định của ngôn ngữ đích, vì Edge không đọc được tên `gemini:Fenrir`.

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
- Clip cũ trong `tts_cache` và dub track đã lưu của chuỗi có Gemini không bị dùng lại (tag `style-v3`; `style-v2` là bản giọng trầm cũ). Cache của Edge/gTTS, gồm preset HTX, giữ nguyên.
- Gói miễn phí giới hạn số request TTS mỗi ngày cho từng model trên từng khóa. Khi hết, Gemini trả 429 với `retryDelay` khoảng 22 giờ và worker chuyển sang giọng dự phòng.

Để chuẩn bị trước khi mất mạng, chạy lệnh sau một lần khi worker đang hoạt động.

```bash
docker compose exec celery_worker python -m pipeline.infrastructure.nllb_model
```

Trên Windows chạy trực tiếp, dùng `python -m pipeline.infrastructure.nllb_model` trong môi trường của dự án. Lần đầu cần mạng để tải khoảng 640 MB. Worker kiểm tra SHA-256 và lưu mô hình vào thư mục `vietdub-nllb` trong bộ nhớ đệm Hugging Face. Bước dịch bằng NLLB sau đó chạy được ngoại tuyến. Các bước khác như tạo giọng nói vẫn có thể cần mạng.

[NLLB-200 bản INT8](https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8) có giấy phép CC BY-NC 4.0. Hãy kiểm tra điều kiện sử dụng trước khi dùng cho dự án thương mại và rà lại bản dịch, nhất là tên riêng và thành ngữ.

---

## Phân tích TikTok và Affiliate

Mở [Phân tích](http://localhost:5173/analytics) để nhập dữ liệu thủ công. Trang này lưu dữ liệu trong Studio, không gửi video hay gọi TikTok.

1. Chọn **Cập nhật follower** và nhập tổng số người theo dõi trên kênh theo ngày Việt Nam. Nhập ít nhất hai ngày để xem thay đổi ròng. Bộ lọc 7 ngày, 30 ngày hoặc tất cả áp dụng cho biểu đồ kênh, tính đến ngày gần nhất đã nhập.
2. Chọn **Nhập video** hoặc **Nhập chỉ số** trên thẻ tác vụ. Chọn đúng phiên bản đã đăng rồi nhập tổng lượt xem và số follow do video mang lại. Mỗi phiên bản tương ứng một bài đăng cần theo dõi.
3. Thêm sản phẩm, số nhấp, đơn và hoa hồng bằng đồng Việt Nam. Dùng tên nhất quán để gộp cùng sản phẩm giữa các video. Mỗi lần cập nhật, nhập tổng lũy kế của tất cả sản phẩm trên phiên bản đó.
4. Xem xếp hạng theo lượt xem, follow, follow trên 1.000 lượt xem hoặc hoa hồng. Các tổng chỉ lấy bản ghi mới nhất của từng phiên bản. **Lịch sử** cho phép sửa hoặc xóa từng ngày. Xóa video vẫn giữ số liệu. **Xuất CSV** tải toàn bộ lịch sử.

Khi cập nhật từ mã nguồn, cần build lại cả web và API. API tự tạo bảng `analytics_snapshots` khi khởi động. Những người có thể truy cập máy chủ Studio cũng có thể xem và sửa số liệu.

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
