// Phai khop api/api_schemas.py va docs/ARCHITECTURE_V3.md.

export interface JobConfigSummaryOut {
  execution_mode: string;
  input_mode: string;
  source_url: string | null;
  source_quality: string | null;
  source_language: string | null;
  target_language: string;
  trim_seconds: number | null;
  dubbing_enabled: boolean;
  voice: string | null;
  custom_voice_id: string | null;
  rate_percent: number;
  pitch_hz: number;
  pronunciation_domains: string[];
  burn_in: boolean;
  subtitle_animation: string;
  subtitle_font: string;
  subtitle_font_size: number;
  subtitle_highlight_color: string;
  subtitle_box_width_pct: number;
  original_volume: number;
  dub_volume: number;
  ducking: boolean;
  broadcast_mastering: boolean;
  preserve_original_music?: boolean;
  original_music_volume?: number;
  bgm_enabled?: boolean;
  bgm_filename?: string | null;
  bgm_volume?: number;
  bgm_ducking?: boolean;
  bgm_ducking_strength?: string;
  bgm_trim_start_sec?: number;
  bgm_trim_end_sec?: number | null;
  bgm_loop?: boolean;
  output_format: string;
  render_quality: string;
  tiktok_auto_publish: boolean;
  tiktok_mode: string | null;
  parent_job_id: string | null;
  root_job_id: string | null;
  parent_filename: string | null;
}

export interface JobVersionOut {
  version: number;
  job_id: string;
  filename: string;
  status: string;
  created_at: string;
  is_current: boolean;
  is_latest?: boolean;
  has_video?: boolean;
  quality_score?: number | null;
  quality_grade?: string | null;
  changes?: string[];
  parent_job_id: string | null;
  config_summary: JobConfigSummaryOut | null;
}

export interface JobConfigOut {
  job_id: string;
  filename: string;
  status: string;
  created_at: string;
  available: boolean;
  can_reuse_source: boolean;
  source_mode: string;
  source_url: string | null;
  source_file_exists: boolean;
  current_version?: number;
  active_version?: number;
  parent_job_id: string | null;
  root_job_id: string | null;
  options: JobOptions | null;
  summary: JobConfigSummaryOut | null;
  versions: JobVersionOut[];
}

export interface JobOut {
  id: string;
  filename: string;
  status: "queued" | "running" | "done" | "failed";
  stage: string | null;
  stage_label: string;
  progress: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  current_version?: number;
  version_count?: number;
  config_summary?: JobConfigSummaryOut | null;
}

export interface FileOut {
  name: string;
  format: string;
  size_bytes: number;
}

export interface SubtitleGroupOut {
  language: string;
  label: string;
  files: FileOut[];
  preview_text: string | null;
}

export interface VideoOut {
  name: string;
  language: string;
  size_bytes: number;
}

export interface JobFilesOut {
  videos: VideoOut[];
  subtitles: SubtitleGroupOut[];
}

export interface SubtitleSegment {
  start: number;
  end: number;
  text: string;
  speaker: string | null;
}

export interface VoiceInfo {
  label: string;
  id: string;
  gender: string;
  style: string;
  recommended: boolean;
}

export interface QualityOption {
  id: string;
  label: string;
  format: string;
}

export interface VideoMetadata {
  url: string;
  title: string;
  thumbnail?: string | null;
  duration?: number | null;
  uploader?: string | null;
  source?: string | null;
  qualities: QualityOption[];
}

export interface CustomVoiceOut {
  id: string;
  name: string;
  created_at: string;
}

// ── v3 Pro Creator Studio Contracts ─────────────────────────────────────────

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

export interface SavedPresetOut {
  id: string;
  name: string;
  description: string;
  badge: string;
  builtin: boolean;
  created_at: string;
  options: Partial<JobOptions>;
}

export interface SubtitleStyleConfig {
  font: string;
  font_size: number;
  text_color: string;
  background_color: string;
  outline_width: number;
  position_x: number;
  position_y: number;
  opaque_box: boolean;
  background_opacity?: number;
  animation?: SubtitleAnimationId;
  highlight_color?: string;
  box_width_pct?: number;
  font_weight?: "auto" | "normal" | "bold";
  italic?: boolean;
  uppercase?: boolean;
}

// Schema options giu NGUYEN dict cua wizard cu (job_config.json) + bo sung
// cac truong v3 tuong thich nguoc.
export interface BackgroundMusicConfig {
  enabled: boolean;
  filename?: string | null;
  stored_name?: string | null;
  volume: number;
  ducking: boolean;
  ducking_strength: "light" | "medium" | "strong";
  trim_start_sec: number;
  trim_end_sec: number | null;
  loop: boolean;
  insert_at_sec: number;
  fade_in_sec: number;
  fade_out_sec: number;
}

export interface JobOptions {
  execution_mode?: "CLOUD_FREE_API" | "GPU_LOCAL";
  source: {
    trim_seconds: number | null;
    source_language: string | null;
    input_mode?: "upload" | "download";
    download?: {
      url: string;
      quality: string;
      title?: string | null;
    };
  };
  dubbing: {
    enabled: boolean;
    target_language: string;
    voice: string | null;
    rate_percent: number;
    pitch_hz: number;
    // Neu co, dung giong DA CLONE nay (VieNeu-TTS) cho ca video thay vi
    // "voice" (giong co san edge-tts) - xem trang "Giọng của tôi".
    custom_voice_id: string | null;
  };
  translation: {
    glossary: string;
    pronunciation: string;
    pronunciation_domains?: string[];
    max_chars_per_line: number;
    max_lines: number;
  };
  subtitle: {
    burn_in: boolean;
    style: SubtitleStyleConfig;
  };
  audio: {
    original_volume: number;
    dub_volume: number;
    ducking: boolean;
    broadcast_mastering?: boolean;
    preserve_original_music?: boolean;
    original_music_volume?: number;
    original_music_ducking?: boolean;
  };
  background_music?: BackgroundMusicConfig;
  output: {
    format: "mp4" | "mkv";
    quality: "fast" | "balanced" | "high";
  };
  tiktok?: {
    auto_publish: boolean;
    mode: "inbox" | "direct";
    privacy_level: "SELF_ONLY" | "PUBLIC_TO_EVERYONE" | "MUTUAL_FOLLOW_FRIENDS";
    convert_vertical: boolean;
    title?: string;
  };
  meta?: {
    parent_job_id?: string;
    root_job_id?: string;
    parent_filename?: string;
    version?: number;
    recreated_at?: string;
  };
}

export function defaultOptions(): JobOptions {
  return {
    execution_mode: "CLOUD_FREE_API",
    source: { trim_seconds: null, source_language: null },
    dubbing: {
      enabled: true,
      target_language: "vi",
      voice: "vi-preset:tiktok_review",
      rate_percent: 8,
      pitch_hz: 10,
      custom_voice_id: null,
    },
    translation: {
      glossary: "",
      pronunciation: "",
      pronunciation_domains: ["it", "hardware"],
      max_chars_per_line: 42,
      max_lines: 2,
    },
    subtitle: {
      burn_in: false,
      style: {
        font: "Be Vietnam Pro",
        font_size: 48,
        text_color: "#FFFFFF",
        background_color: "#000000",
        outline_width: 2,
        position_x: 50,
        position_y: 90,
        opaque_box: false,
        animation: "classic",
        highlight_color: "#FACC15",
        box_width_pct: 84,
        font_weight: "auto",
        italic: false,
        uppercase: false,
      },
    },
    audio: {
      original_volume: 0.12,
      dub_volume: 1,
      ducking: true,
      broadcast_mastering: true,
      preserve_original_music: false,
      original_music_volume: 0.95,
      original_music_ducking: true,
    },
    background_music: {
      enabled: false,
      filename: null,
      stored_name: null,
      volume: 0.22,
      ducking: true,
      ducking_strength: "medium",
      trim_start_sec: 0,
      trim_end_sec: null,
      loop: true,
      insert_at_sec: 0,
      fade_in_sec: 1.5,
      fade_out_sec: 2.5,
    },
    output: { format: "mp4", quality: "balanced" },
    tiktok: {
      auto_publish: false,
      mode: "direct",
      privacy_level: "SELF_ONLY",
      convert_vertical: true,
    },
  };
}
