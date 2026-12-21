import type { Download } from "../../lib/options.generated";

import { defaultOptions, type JobOptions, type VideoMetadata } from "../../lib/api_models";

export function downloadQuality(value?: string): Download["quality"] {
  return value === "1080p" || value === "720p" || value === "480p" ? value : "best";
}
export const STEPS = [
  { key: "source", title: "Nguồn", desc: "Video và ngôn ngữ" },
  { key: "voice", title: "Giọng đọc", desc: "Âm thanh và người nói" },
  { key: "subtitle", title: "Phụ đề", desc: "Gắn phụ đề Cổ điển (khổ dọc 9:16)" },
  { key: "audio", title: "Âm thanh và tệp xuất", desc: "Phối âm và định dạng" },
  { key: "review", title: "Xem lại", desc: "Kiểm tra cấu hình" },
];

export type SourceMode = "upload" | "download";

export function formatDuration(seconds?: number | null): string {
  if (!seconds) return "";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function buildOptions(
  options: JobOptions,
  sourceMode: SourceMode,
  videoMetadata: VideoMetadata | null,
  videoUrl: string,
  selectedQuality: string,
  bgmFile: File | null,
) {
  const bgmCfg = options.background_music
    ? { ...options.background_music }
    : defaultOptions().background_music!;
  const hasBgmSource = Boolean(bgmFile || bgmCfg.stored_name);
  if (bgmCfg.enabled && !hasBgmSource) {
    bgmCfg.enabled = false;
  }

  const classicStyle = defaultOptions().subtitle.style;
  const optionsToSubmit: JobOptions = {
    ...options,
    background_music: bgmCfg,
    // Giao dien chi con giong co san: cau hinh cu co giong nhan ban cung doc bang giong dang chon.
    dubbing: { ...options.dubbing, custom_voice_id: null },
    subtitle: {
      burn_in: Boolean(options.subtitle.burn_in),
      style: { ...classicStyle },
    },
    tiktok: {
      ...(options.tiktok ?? defaultOptions().tiktok!),
      mode: "inbox",
      privacy_level: "SELF_ONLY",
      convert_vertical: true,
    },
    source: {
      ...options.source,
      input_mode: sourceMode,
      download:
        sourceMode === "download"
          ? {
              url: videoMetadata?.url ?? videoUrl.trim(),
              quality: downloadQuality(selectedQuality),
              title: videoMetadata?.title,
            }
          : undefined,
    },
  };
  return optionsToSubmit;
}

export function hydrateOptions(loaded: JobOptions) {
  const defaults = defaultOptions();

  const merged: JobOptions = {
    ...defaults,
    ...loaded,
    execution_mode: loaded.execution_mode ?? defaults.execution_mode,
    source: {
      ...defaults.source,
      ...(loaded.source ?? {}),
    },
    dubbing: {
      ...defaults.dubbing,
      ...(loaded.dubbing ?? {}),
    },
    translation: {
      ...defaults.translation,
      ...(loaded.translation ?? {}),
    },
    subtitle: {
      burn_in: loaded.subtitle?.burn_in ?? defaults.subtitle.burn_in,
      style: { ...defaults.subtitle.style },
    },
    audio: {
      ...defaults.audio,
      ...(loaded.audio ?? {}),
    },
    background_music: {
      ...defaults.background_music!,
      ...(loaded.background_music ?? {}),
    },
    output: {
      ...defaults.output,
      ...(loaded.output ?? {}),
    },
    tiktok: {
      ...defaults.tiktok!,
      ...(loaded.tiktok ?? {}),
      mode: "inbox",
      privacy_level: "SELF_ONLY",
      convert_vertical: true,
      auto_publish: false,
    },
  };
  return merged;
}
