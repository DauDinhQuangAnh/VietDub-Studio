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
  trim_end_seconds?: number | null;
  hook_trim_leading_silence?: boolean;
  hook_teaser_mode?: "off" | "auto" | "manual";
  hook_teaser_duration_sec?: number;
  hook_teaser_start_sec?: number | null;
  hook_teaser_badge_text?: string | null;
  hook_verbal_mode?: "off" | "auto_viral" | "custom";
  hook_verbal_text?: string | null;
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
  tts_engine?: string | null;
  tts_voice?: string | null;
  tts_fallback?: boolean | null;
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
  tts_voice?: string | null;
  tts_fallback?: boolean | null;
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

import type { JobOptions } from "./options.generated";
export type { JobOptions, SubtitleStyleConfig, BackgroundMusicConfig } from "./options.generated";
export { defaultOptions } from "./options.generated";
