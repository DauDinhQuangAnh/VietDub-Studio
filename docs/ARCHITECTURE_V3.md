# VietDub-Studio v3 — Next-Gen Broadcast Dubbing & Channel Studio Architecture

> **Status:** Canonical v3 Architecture & Interface Contract  
> **Scope:** Core Pipeline (`pipeline/`), API & Worker (`api/`, `worker/`), Pro Creator Web Studio (`web/`)

---

## 1. Architectural Vision

VietDub-Studio v3 upgrades the studio from a single-video dubbing tool into a **broadcast-grade, channel-building production pipeline** with strict output quality enforcement, clear separation of concerns, viral animated subtitles, and batch-first creator workflows.

### Design Principles
1. **Strict Output Quality Gate:** Every rendered dubbed video is automatically audited against objective broadcast metrics (`quality_report.json`, score `0–100`, grade `S/A/B/C/D`) before delivery.
2. **Speaker-Matched Isochronous Rhythm:** Spoken Vietnamese follows the original speaker's exact cadence (`avg_tempo <= 1.25x`, `fill_ratio >= 85%`, `0%` audio overlap, `0` truncated endings, no leading-start drift).
3. **Zero-Pollution Pronunciation:** Domain-scoped glossaries + dynamic foreign-term extraction with strict Vietnamese proper-noun protection (`0` false positives on Vietnamese names/places like *Đài Loan*, *Quảng Ninh*).
4. **Broadcast Audio Mastering:** Automated speech chain (75 Hz high-pass rumble cut, warm body + presence EQ, dynamic leveling, EBU R128 `-14 LUFS` / `-1.5 dBTP` loudness mastering + sidechain ducking).
5. **Viral Animated Subtitles Engine:** Native ASS engine with word-level proportional timing and 6 studio presets (`classic`, `karaoke_pop`, `hormozi_bold`, `typewriter_tech`, `cinema_fade`, `neon_glow`).
6. **Channel-Scale Throughput:** Multi-URL batch ingestion (`POST /api/jobs/batch`, up to 15 videos per batch) with preset templates and automated TikTok 9:16 draft publishing.

---

## 2. Layered System Architecture

```mermaid
flowchart TD
    subgraph L1["Layer 1 — Ingestion & Channel Batch Layer"]
        UI_Single["Single Video Upload / URL"]
        UI_Batch["Channel Batch Builder (POST /api/jobs/batch, 1-15 URLs)"]
        DL["Media Downloader & Trimmer (yt-dlp + FFmpeg)"]
        UI_Single --> DL
        UI_Batch --> DL
    end

    subgraph L2["Layer 2 — Acoustic STT & Speech Segmentation"]
        STT["Cloud Groq Whisper / Local Faster-Whisper"]
        ALIGN["Sentence & Speaker Boundary Merging (3-5s natural blocks)"]
        DL --> STT --> ALIGN
    end

    subgraph L3["Layer 3 — Isochronous Translation & Pronunciation v2"]
        TRANS["Gemini / NLLB Context-Aware Storytelling Translation"]
        PRON["Precision Pronunciation v2 (Domain Glossary + Dynamic Term Filter)"]
        ALIGN --> TRANS --> PRON
    end

    subgraph L4["Layer 4 — Broadcast Audio Mastering & Speaker-Matched Pacing"]
        TTS["Single-Engine TTS Pass (Edge Neural / Gemini / VieNeu Clone)"]
        PACE["Adaptive Pacing Engine (Silence Trim + Micro-Shift + Emergency Cap)"]
        MASTER["Broadcast Mastering Chain (HPF 75Hz + Warm/Presence EQ + Comp + Loudnorm -14 LUFS + Ducking)"]
        PRON --> TTS --> PACE --> MASTER
    end

    subgraph L5["Layer 5 — Viral Animated Subtitles Engine"]
        SUB_ENGINE["ASS Animation Engine (6 Studio Presets + Word-Level Timing)"]
        BURN["FFmpeg Mux / LibASS Hardsub Renderer"]
        TRANS --> SUB_ENGINE
        MASTER --> BURN
        SUB_ENGINE --> BURN
    end

    subgraph L6["Layer 6 — Automated Quality Gate & Pro Creator Web Studio"]
        QGATE["Automated Quality Gate (pipeline/application/quality_gate.py -> quality_report.json)"]
        API["FastAPI REST + SSE (/api/meta/subtitle-animations, /api/jobs/{id}/quality, /api/jobs/batch)"]
        WEB["Pro Creator Web Studio (Animated Playground + Quality Scorecard + Batch Builder)"]
        PUBLISH["TikTok 9:16 Draft / Direct Publisher"]
        BURN --> QGATE --> API --> WEB
        BURN --> PUBLISH
    end
```

---

## 3. Clean Module Ownership

| Layer | Modules | Responsibility |
|---|---|---|
| **Ingestion & API** | `api/routers/job_routes.py`, `api/routers/catalog_routes.py`, `api/api_schemas.py` | REST schemas, single & batch job creation, subtitle animation catalog, quality report retrieval. |
| **Orchestration** | `worker/jobs/job_tasks.py` | Celery task execution, `JobOptions` -> `DubRenderOptions` / `SubtitleStyle` mapping, lifecycle tracking. |
| **Acoustic & Translation Core** | `pipeline/application/transcription_workflow.py`, `translation_workflow.py`, `sentence_merging.py`, `pronunciation.py` | Speech recognition, natural block merging, contextual translation, zero-false-positive pronunciation. |
| **Pacing, Mastering & Quality Gate** | `pipeline/application/pacing_engine.py`, `dubbing_workflow.py`, `quality_gate.py`, `pipeline/infrastructure/audio_mixer.py` | Speaker-matched adaptive pacing, overlap-free track mixing, broadcast loudness mastering, post-render automated QC. |
| **Animated Subtitles Engine** | `pipeline/export/subtitle_export.py` | SRT/VTT/ASS/TXT/JSON export, word-level proportional timing, 6 ASS animation presets. |
| **Pro Creator Web Studio** | `web/src/lib/api_models.ts`, `web/src/pages/CreateJob.tsx`, `JobWorkspace.tsx`, `JobDashboard.tsx`, `SubtitleEditor.tsx` | Interactive 16:9 / 9:16 animated subtitle playground, Quality Gate scorecard, Channel Batch Builder. |

---

## 4. Shared Interface Contracts (v3)

All backend modules, API endpoints, Celery workers, and frontend TypeScript models **must** conform exactly to the contracts below.

### 4.1 Animated Subtitle Contract

#### Python (`pipeline/export/subtitle_export.py`)
```python
@dataclass(frozen=True)
class SubtitleStyle:
    font: str = "Arial"
    font_size: int = 48
    text_color: str = "#FFFFFF"
    background_color: str = "#000000"
    outline_width: float = 2.0
    position_x: float = 50.0  # % from left (0..100)
    position_y: float = 90.0  # % from top (0..100)
    opaque_box: bool = False
    background_opacity: float = 0.5  # 0..1
    animation: str = "classic"  # 1 of the 6 preset IDs below
    highlight_color: str = "#FACC15"
    play_res_x: int = 1920
    play_res_y: int = 1080
```

**Canonical Preset IDs (exact order):**
1. `"classic"` — Preserves exact legacy ASS output (100% backward compatible).
2. `"karaoke_pop"` — Word-level `{\kf<cs>}` karaoke sweep + subtle pop-in scale (`\t(0,80,\fscx108\fscy108)\t(80,160,\fscx100\fscy100)`).
3. `"hormozi_bold"` — Chunked uppercase impact phrases (4–6 words per sub-event), thick outline (`\bord4`), deep shadow (`\shad3`), snappy pop-in bounce, accent color on power/tech words.
4. `"typewriter_tech"` — Smooth vertical slide-up (`\move` 24px into anchor) + crisp fade (`\fad(120,80)`).
5. `"cinema_fade"` — Elegant soft fade (`\fad(200,160)`) + translucent box (`BorderStyle=3`).
6. `"neon_glow"` — Vibrant glow border (`\bord3\blur4` + highlight-colored glow outline + `\fad(100,80)`).

**Exported Catalog (`SUBTITLE_ANIMATION_PRESETS` & alias `ANIMATION_PRESETS`):**
`list[dict[str, str]]` returned verbatim by `GET /api/meta/subtitle-animations`:
```json
[
  {
    "id": "classic",
    "name": "Cổ điển",
    "badge": "Chuẩn",
    "description": "Phụ đề tĩnh sắc nét, dễ đọc trên mọi nền video.",
    "recommended_for": "Mọi thể loại video",
    "default_highlight": "#FFFFFF",
    "preview_class": "anim-classic"
  },
  {
    "id": "karaoke_pop",
    "name": "Karaoke Pop",
    "badge": "Hot TikTok",
    "description": "Chạy màu nổi bật từng từ theo nhịp đọc kèm hiệu ứng nảy nhẹ.",
    "recommended_for": "TikTok, Reels, YouTube Shorts",
    "default_highlight": "#FACC15",
    "preview_class": "anim-karaoke-pop"
  },
  {
    "id": "hormozi_bold",
    "name": "Hormozi Bold",
    "badge": "Impact",
    "description": "Cụm từ in hoa đậm 4–6 chữ bật nảy mạnh, nhấn màu từ khóa.",
    "recommended_for": "Review công nghệ, Kể chuyện ngắn",
    "default_highlight": "#FACC15",
    "preview_class": "anim-hormozi-bold"
  },
  {
    "id": "typewriter_tech",
    "name": "Tech Slide",
    "badge": "Tech",
    "description": "Trượt mượt từ dưới lên kết hợp hiện dần sắc nét chuẩn kênh công nghệ.",
    "recommended_for": "Tin tức AI, Review phần cứng",
    "default_highlight": "#22D3EE",
    "preview_class": "anim-typewriter-tech"
  },
  {
    "id": "cinema_fade",
    "name": "Cinema Fade",
    "badge": "Podcast",
    "description": "Hiện/ẩn mềm mại trên khung nền mờ thanh lịch chuẩn điện ảnh.",
    "recommended_for": "Podcast, Phim tài liệu, Giải thích sâu",
    "default_highlight": "#E2E8F0",
    "preview_class": "anim-cinema-fade"
  },
  {
    "id": "neon_glow",
    "name": "Neon Glow",
    "badge": "Neon",
    "description": "Viền phát sáng neon nổi bật trên nền tối hiện đại.",
    "recommended_for": "Gaming, AI/Cyberpunk, Video nền tối",
    "default_highlight": "#22D3EE",
    "preview_class": "anim-neon-glow"
  }
]
```

**Worker Mapping Safety (`worker/jobs/job_tasks.py`):**
`_build_dub_options` must filter `subtitle.get("style")` keys against `SubtitleStyle` fields so legacy or extra UI keys never raise `TypeError`.

---

### 4.2 Automated Quality Gate Contract

#### Report Artifact (`{output_dir}/quality_report.json`)
Written by `pipeline/application/quality_gate.py` (invoked from `dub_and_export` in `pipeline/application/dubbing_workflow.py`) after final video mux/burn.
> **API Isolation Rule:** `api/routers/job_routes.py` must exclude `quality_report.json` from `_group_output_files()` so it never appears as a downloadable subtitle file.

#### Exact JSON Schema
```json
{
  "available": true,
  "schema_version": 1,
  "overall_score": 96,
  "grade": "S",
  "passed": true,
  "metrics": {
    "avg_tempo": 1.18,
    "fill_ratio_pct": 94.2,
    "max_start_lead_sec": 0.0,
    "overlap_pct": 0.0,
    "overflow_count": 0,
    "broken_endings": 0,
    "pron_false_positives": 0,
    "mean_volume_db": -14.8,
    "max_volume_db": -1.5,
    "tts_engine": "edge"
  },
  "checks": [
    {
      "name": "overlap_pct",
      "label": "Không chồng tiếng",
      "passed": true,
      "value": 0.0,
      "target": "0%"
    },
    {
      "name": "avg_tempo",
      "label": "Tốc độ đọc trung bình",
      "passed": true,
      "value": 1.18,
      "target": "1.00x-1.25x"
    },
    {
      "name": "fill_ratio_pct",
      "label": "Độ đồng bộ nhịp gốc",
      "passed": true,
      "value": 94.2,
      "target": "75%-105%"
    },
    {
      "name": "max_start_lead_sec",
      "label": "Không chạy sớm hơn gốc",
      "passed": true,
      "value": 0.0,
      "target": "<= 0.08s"
    },
    {
      "name": "overflow_count",
      "label": "Số câu tràn khung",
      "passed": true,
      "value": 0,
      "target": "0"
    },
    {
      "name": "broken_endings",
      "label": "Câu bị cắt cụt",
      "passed": true,
      "value": 0,
      "target": "0"
    },
    {
      "name": "pron_false_positives",
      "label": "Lỗi phiên âm tên Việt",
      "passed": true,
      "value": 0,
      "target": "0"
    },
    {
      "name": "loudness",
      "label": "Chuẩn âm lượng phát sóng",
      "passed": true,
      "value": -14.8,
      "target": "-23 to -11 dB (peak < 0 dB)"
    }
  ]
}
```

#### Scoring & Grading Rules
- `overall_score`: integer `0..100`.
- `grade`: `"S"` (`>= 95`), `"A"` (`>= 85`), `"B"` (`>= 75`), `"C"` (`>= 60`), `"D"` (`< 60`).
- `passed`: `true` when `overall_score >= 80` and zero critical failures (`overlap_pct == 0`, `broken_endings == 0`, `pron_false_positives == 0`).
- Endpoint `GET /api/jobs/{job_id}/quality`:
  - Returns HTTP `404` only if `job_id` does not exist.
  - Returns HTTP `200` with `{"available": false}` if `quality_report.json` does not exist yet (e.g., legacy or transcribe-only job).
  - Returns HTTP `200` with the full report (`"available": true`) when present.

---

### 4.3 Batch Channel Pipeline Contract

#### Endpoint: `POST /api/jobs/batch`
- **Request JSON:**
  ```json
  {
    "urls": [
      "https://www.youtube.com/watch?v=example1",
      "https://www.youtube.com/watch?v=example2"
    ],
    "options": { "...JobOptions..." }
  }
  ```
- **Validation & Behavior:**
  - Strip whitespace, drop empty lines, deduplicate while preserving order.
  - Reject with HTTP `400` if empty or `len(urls) > 15`.
  - For each URL: validate `http://` or `https://`; deep-copy `options`, set `source.input_mode = "download"` and `source.download = {url, quality, title: None}`, invoke existing `_create_job_from_options` (writes `job_config.json`, creates DB `Job`, enqueues `process_video_job.delay`).
  - Per-URL failures are captured in `errors` without aborting valid URLs in the batch.
- **Response JSON (`200 OK`):**
  ```json
  {
    "created": [ /* JobOut[] */ ],
    "errors": [
      { "url": "invalid-link", "error": "Đường dẫn video không hợp lệ." }
    ]
  }
  ```

---

### 4.4 Broadcast Audio Mastering Contract

#### Python (`pipeline/application/dubbing_workflow.py` & `pipeline/infrastructure/audio_mixer.py`)
```python
@dataclass
class DubRenderOptions:
    # ... existing fields ...
    subtitle_style: SubtitleStyle = field(default_factory=SubtitleStyle)
    auto_pacing: bool = True
    broadcast_mastering: bool = True
```
- `worker/jobs/job_tasks.py::_build_dub_options`: reads `bool(audio.get("broadcast_mastering", True))`.
- `pipeline/infrastructure/audio_mixer.py`: adds `broadcast_mastering: bool = False` to `mux_audio_into_video(...)` and `_build_mux_command(...)` (default `False` for 100% backward compatibility with `tests/test_audio_mixer.py`). When `True`, applies `highpass=f=75,equalizer=f=220:width_type=o:width=1.2:g=1.5,equalizer=f=3200:width_type=o:width=1.5:g=1.5,acompressor=threshold=-20dB:ratio=2.5:attack=15:release=180:makeup=2,loudnorm=I=-14:TP=-1.5:LRA=11` to the dub stream before mixing/ducking.
- `pipeline/application/dubbing_workflow.py`: `DubRenderOptions.broadcast_mastering` defaults to `True` and is enabled when `is_real_edge` is true.

---

## 5. TypeScript Shared Types (`web/src/lib/api_models.ts`)

```ts
export type SubtitleAnimationId =
  | "classic"
  | "karaoke_pop"
  | "hormozi_bold"
  | "typewriter_tech"
  | "cinema_fade"
  | "neon_glow";

export interface SubtitleAnimationPreset {
  id: SubtitleAnimationId;
  name: string;
  badge: string;
  description: string;
  recommended_for: string;
  default_highlight: string;
  preview_class: string;
}

export interface QualityCheckItem {
  name: string;
  label?: string;
  passed: boolean;
  value: string | number;
  target: string;
}

export interface QualityMetrics {
  avg_tempo: number;
  fill_ratio_pct: number;
  max_start_lead_sec: number;
  overlap_pct: number;
  overflow_count: number;
  broken_endings: number;
  pron_false_positives: number;
  mean_volume_db: number | null;
  max_volume_db: number | null;
  tts_engine: string;
}

export interface QualityReportOut {
  available: boolean;
  schema_version?: number;
  overall_score?: number;
  grade?: "S" | "A" | "B" | "C" | "D";
  passed?: boolean;
  metrics?: QualityMetrics;
  checks?: QualityCheckItem[];
}

export interface BatchJobError {
  url: string;
  error: string;
}

export interface BatchCreateJobsOut {
  created: JobOut[];
  errors: BatchJobError[];
}
```
