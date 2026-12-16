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
   - **Nhớ model hết quota**: cặp (khóa, model) trả HTTP 429 được ghi ở cấp tiến trình trong `QUOTA_COOLDOWN_SECONDS = 600` (khóa lưu dưới dạng băm). `iter_gemini_key_model_pairs` đẩy các cặp này xuống cuối, nên các đợt dịch sau, `write_hook` và phiên âm đi thẳng sang cặp còn quota. Nếu mọi cặp đều đang nghỉ thì giữ nguyên thứ tự và vẫn thử.

4. **Lồng tiếng, Pacing & Mastering (`dubbing_workflow.py`, `pacing_engine.py`, `audio_mixer.py`)**:
   - **Giọng tiếng Việt khóa cứng**: `LOCKED_VI_VOICE = vi-preset:tiktok_review`, `+8%`, `+10Hz` (`pipeline/domain/job_options.py`). `locked_voice_settings` được áp ở `Dubbing` (validator sau khi parse, nên cấu hình cũ vẫn parse được), `dub_and_export` (mọi người nói cùng 1 giọng, bỏ `speaker_voice_map`), `synthesize_sample` (nghe thử) và `voice_catalog("vi")` (chỉ trả 1 giọng); web dùng `withLockedVoice`. Giọng nhân bản (`custom_voice_id`) vẫn dùng được. Ngôn ngữ khác chọn giọng tự do.
   - **100% giọng nam tiếng Việt**: hỗ trợ Edge Neural TTS, Gemini Studio TTS (dùng trực tiếp khi người dùng chọn `gemini:*` hoặc fallback cho clip `<= GEMINI_TTS_MAX_SEGMENTS` câu, mặc định 35), và `gTTS + rubberband` chạy song song đa luồng (`ThreadPoolExecutor`).
   - **Edge TTS chống `close code 1006`** (`edge_tts.py`, `speech_synthesis._synthesize_edge_group`): mỗi câu thử 4 lần với kết nối mới, backoff 1 → 2,5 → 5 giây có jitter (`max_retries=0` ở thư viện để tự kiểm soát thời gian). `EDGE_GATE` giới hạn kết nối đồng thời mỗi tiến trình (`EDGE_TTS_CONCURRENCY`, 1–2) và hạ về 1 khi 2 câu liên tiếp lỗi, kèm nghỉ 4 giây. Nhóm gộp lỗi ở đầu thì chuyển sang đọc từng câu, không tính vào bộ đếm dừng sớm. Chưa có câu mới nào sau `EDGE_PROBE_BUDGET_SEC = 35` giây (adapter dừng thử lại theo `deadline`) hoặc 3 câu liên tiếp lỗi thì chuyển engine.
   - **Azure AI Speech** (`azure_tts.py`): bật khi có `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION`, đứng ngay sau Edge trong `engine_order` (`edge → azure → gemini → gtts`; giọng `gemini:*`: `gemini → edge → azure → gtts`; ép bằng `TTS_ENGINE=azure`). Gọi REST `https://{region}.tts.speech.microsoft.com/cognitiveservices/v1` bằng `urllib`, SSML `prosody` cùng giọng/rate/pitch với Edge (`edge_voice_for` + `resolve_voice_profile`), nhận thẳng `riff-24khz-16bit-mono-pcm`. 400/401/403/404 báo `AzureSpeechRejectedError` ngay; 429 chờ `Retry-After` (> 60 giây thì bỏ để chuyển engine); 5xx/mạng thử lại 1 → 3 → 8 giây. Log không bao giờ in khóa. Khóa `tts_cache` dùng engine `azure`; `engine_chain` đổi khi thêm khóa nên `speech_key` đổi một lần (clip Edge cũ vẫn trúng cache). Nút nghe thử cũng dùng Azure trước gTTS khi Edge lỗi.
   - **Gemini TTS 1 chất giọng** (`gemini_tts.py`, `speech_synthesis._synthesize_gemini_group`): `STYLE_PROMPT` cố định (nam trẻ 25–30 tuổi, tông trung-sáng, nhịp gọn kiểu reviewer công nghệ TikTok; cùng cao độ, nhịp và độ to mọi câu, không hét) đứng trước `TRANSCRIPT`, kèm `temperature=0.25`, `seed=7` (cả 2 model TTS nhận 2 trường này). `GeminiTTSSynthesizer` khóa 1 model sau câu đầu tiên thành công. 429 thì thử khóa dự phòng cùng model, rồi chờ `retryDelay` (≤ 45 giây), chỉ đổi model khi hết cách. `synthesize_batch` (chỉ model trong `BATCH_CAPABLE_MODELS`) đọc ≤ 5 câu / 450 ký tự mỗi request, tách theo `silencedetect` (-40 dB, ≥ 0,3 giây) bằng `plan_batch_cuts`: chọn tổ hợp khoảng lặng dài nhất cho ra các câu ≥ 0,25 giây và có tốc độ đọc gần trung vị; tách không chắc chắn thì đọc từng câu. `synthesize_batch` gọi `_request_audio(models=BATCH_CAPABLE_MODELS, wait_on_429=False)`: hết cặp dùng được thì báo `GeminiModelsUnavailableError`, phiên tắt gộp nhóm (`can_batch()` cũng trả `False` khi mọi cặp gộp nhóm đang trong cooldown 429 của tiến trình). Mỗi lần xoay khóa, chờ, đổi model hay thử lại đều in 1 dòng log, chỉ ghi nhãn khóa. Model trả 200 không có audio 2 lần liền khi kèm chỉ dẫn thì chuyển sang lời thoại trần cho model đó. `GEMINI_TTS_PROFILE = "style-v3"` nằm trong khóa `tts_cache` của Gemini và trong `speech_key` khi `engine_chain` có `gemini`, nên khóa của chuỗi chỉ có Edge/gTTS không đổi.
   - **gTTS giữ giọng nam**: `resolve_voice_profile` kẹp `gtts_pitch` của mọi giọng trong catalog vào `MALE_GTTS_PITCH_RANGE = (0.74, 0.80)` (gTTS gốc khoảng 210 Hz, sau khi hạ khoảng 156–168 Hz, ngang NamMinh HTX đo 161 Hz); `pitch_hz` dương chỉ nhích nhẹ trong dải này. `gtts_tts.build_voice_filter` hạ 2 tầng rubberband (giữ formant rồi dịch formant) để formant chỉ giảm tới `MIN_FORMANT_SCALE = 0.88`, thêm `MALE_CLARITY_FILTER` (+4 dB quanh 3 kHz, cắt dưới 90 Hz). `GTTS_TONE_PROFILE = "tone-v2"` nằm trong khóa clip gTTS và trong `speech_key` khi gTTS là engine đầu chuỗi. Khi phải chuyển sang gTTS, log có dòng "Cảnh báo" (job log mức `warn`).
   - **Adaptive Pacing**: Cắt khoảng lặng đầu/cuối song song, giữ sàn tốc độ gọn (`>= 1.06x`, hoặc theo `rate_percent` tới `1.22x`) để không bị kéo chữ ở video nói chậm, tăng tốc giới hạn theo cửa sổ câu gốc (`<= 1.45x`, khẩn cấp `1.65x`) và micro-shift tránh chồng tiếng (`0%` overlap).
   - **Broadcast Mastering**: `highpass=75Hz` + EQ giọng 220Hz/3.2kHz + `acompressor` + `loudnorm (-14 LUFS)` + sidechain ducking tiếng nền + `-movflags +faststart`. Limiter cuối `FINAL_LIMITER = alimiter=limit=0.88:attack=5:release=50:level=disabled`. Phải tắt `level`: mặc định alimiter tự khuếch đại đầu ra về 0 dBFS, nên chỉ hạ `limit` thì `max_volume` sau AAC vẫn là 0.0 dB và trượt Quality Gate.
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

Bộ nhớ đệm ở `storage/<job_id>/stage_cache/<khóa>/` nằm ngoài thư mục tạm. Khóa tính theo nội dung nguồn, đoạn cắt, cấu hình từng bước và phiên bản thuật toán. Mỗi lần ghi dùng tệp tạm rồi đổi tên. Kiểm tra SHA-256 khi đọc. Đặt `VIETDUB_STAGE_CACHE=0` để tắt bộ nhớ đệm theo bước. Bộ nhớ đệm giọng từng câu vẫn ở `output/tts_cache/`. Track lồng tiếng (`pacing.json` + `dub_track.wav`) chỉ được dùng lại khi lần trước đọc bằng engine đầu chuỗi. Nếu lần trước phải dùng giọng dự phòng (ví dụ Edge sập nên xuống gTTS), lần chạy lại bỏ qua track đó và thử lại engine chính; các câu đã tạo vẫn lấy từ `tts_cache`.

| Thay đổi | Kết quả tái sử dụng nếu còn hợp lệ |
| --- | --- |
| Phông chữ, màu, vị trí | Nhận diện, bản dịch, giọng, nhịp và video sạch chưa gắn chữ |
| Định dạng hoặc âm lượng | Nhận diện, bản dịch, track giọng và nhạc đã tách |
| Giọng, tốc độ, cao độ | Nhận diện và bản dịch. Câu còn đúng khóa giữ lại WAV |
| Từ điển dịch, ngôn ngữ đích | Nhận diện và nhạc gốc |
| Câu hook mở đầu (`hook.verbal_*`) | Nhận diện, các đợt dịch Gemini và nhạc đã tách; chỉ ghép lại câu hook và đọc lại câu đó |
| Chữ nổi trên teaser (`hook.teaser_badge_text`) | Nhận diện, bản dịch, giọng và nhạc đã tách; chỉ dựng lại hình và bản phối sạch |
| Nguồn, thời gian cắt, bỏ đoạn cuối, cắt đầu tĩnh, teaser | Tạo khóa mới và nhận diện lại |

Video từ các bản cũ có thể chưa có track giọng hay bản phối sạch. Lượt đầu sẽ bổ sung dữ liệu thiếu. Khi tệp cũ thiếu dấu vết đầu vào, ứng dụng đối chiếu cấu hình đã lưu để tận dụng phụ đề tương thích.

### Hook 3 giây đầu (giữ chân TikTok)

Nhóm `hook` trong `JobOptions` mặc định tắt toàn bộ; `job_config.json` cũ không có `hook` được đọc thành mặc định. `source.trim_end_seconds` bỏ X giây quảng cáo cuối video.

- **Một timeline duy nhất**: `pipeline/application/video_hook.py` dựng `prepared_source` = `[teaser L giây] + [nội dung chính: cắt đầu tĩnh .. bỏ đoạn cuối]` một lần ở bước `hook`, trước STT. Toàn bộ STT, dịch, TTS, tách nhạc, mux và hardsub chạy trên tệp này nên giọng, nhạc gốc AI, BGM và phụ đề tự cùng mốc. Video gốc không bị ghi đè; tệp dựng nằm trong `stage_cache/`.
- **FFmpeg** (`pipeline/infrastructure/media_hook.py`): đọc teaser và nội dung chính từ 2 input `-ss` riêng rồi `concat` (không `split`, không đệm khung hình), giữ độ phân giải, FPS, `pix_fmt`, sample rate. Mọi mốc cắt được căn theo lưới khung hình và `-ss` làm tròn xuống micro giây nên video và audio mỗi đoạn dài bằng nhau (không lệch đuôi khi mux `-shortest`).
- **Cắt đầu tĩnh**: `silencedetect` (-35 dB, ≥ 0.8 giây) trong 30 giây đầu, giữ lại 0.15 giây trước tiếng đầu tiên, tối đa 20 giây hoặc 25% thời lượng.
- **Teaser tự động**: chấm điểm 55%–85% phần giữ lại (tránh 15% cuối thường là sponsor), 0.6 × chuyển động (`scene` 4 mẫu/giây) + 0.4 × năng lượng âm thanh, rồi dò lại điểm cắt cảnh ở FPS gốc trong ±0.25 giây để teaser mở đúng khung đầu của cảnh mới. Teaser có viền trắng chuyển cảnh 0.15 giây và chữ nổi ASS tùy chọn.
- **STT**: đọc audio của `prepared_source` với đoạn teaser bị tắt tiếng, để không nhận diện trùng lời thoại của teaser.
- **Câu hook**: `auto_viral` gọi `GeminiTranslator.write_hook` (giọng nam, tối đa `round(khung × 4.2 × (1 + rate%))` từ, chỉ nói điều có trong lời thoại); `custom` dùng câu người dùng nhập. Có teaser thì câu hook chiếm đúng khung `[0, L)` của teaser, câu 1 giữ nguyên mốc; không teaser thì thay câu đầu tiên. AI lỗi thì giữ câu gốc và không lưu cache.
- **Khóa cache**: khi tắt hook, mọi khóa giữ nguyên như trước. Khi bật, `StageCache.source` = `hook-audio-v1(nguồn, kế hoạch cắt/teaser)` và `StageCache.video` = `hook-media-v1(audio, chữ nổi)` chỉ được thêm vào khóa bản phối sạch.
- **Xem trước khi sửa phụ đề**: mỗi run ghi `hook_source.txt` (đường dẫn tương đối tới tệp dựng trong `stage_cache/`) vào thư mục output của phiên bản đó. `GET /api/jobs/{id}/preview-source?version=N` trả về bản dựng nếu có, nếu không thì trả về video gốc. Nhờ vậy, khi phiên bản chưa có video lồng tiếng, trình sửa phụ đề vẫn phát đúng timeline của phụ đề. `/original` vẫn luôn trả về video gốc.

---

## 2. Cấu hình máy dev & lưu ý môi trường Windows

- **Phần cứng chính**: Windows 11 x64, **NVIDIA GeForce RTX 4050 Laptop GPU (6 GB VRAM)**.
- **Docker Desktop (WSL2)**: `celery_worker` sử dụng trực tiếp RTX 4050 qua `deploy.resources.reservations.devices` (`driver: nvidia`).
- **Windows Smart App Control**: Trên host Windows, `.pyd`/`.dll` của `sqlalchemy`, `torch`, `ctranslate2` và `.venv\Scripts\pytest.exe` có thể bị chặn bởi Smart App Control.
  - Trong môi trường ảo của dự án, kiểm tra SQLAlchemy trước khi chạy toàn bộ bộ test. Nếu Windows chặn mô-đun biên dịch của SQLAlchemy, script cài wheel Python thuần cùng phiên bản. Start Project cũng chạy bước này.
    ```powershell
    .\.venv\Scripts\python.exe scripts/check_sqlalchemy.py
    .\.venv\Scripts\python.exe -m pytest -q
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
