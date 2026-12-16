import type { Download } from "../../lib/options.generated";

import { defaultOptions, type JobOptions, type VideoMetadata } from "../../lib/api_models";

export function downloadQuality(value?: string): Download["quality"] {
  return value === "1080p" || value === "720p" || value === "480p" ? value : "best";
}
export const STEPS = [
  { key: "source", title: "Nguồn", desc: "Video và ngôn ngữ" },
  { key: "hook", title: "Hook 3 giây", desc: "Giữ chân TikTok ngay giây đầu" },
  { key: "voice", title: "Giọng đọc", desc: "Âm thanh và người nói" },
  { key: "translate", title: "Dịch", desc: "Giọng điệu và ngữ cảnh" },
  { key: "subtitle", title: "Phụ đề", desc: "Kiểu dáng và cách hiển thị" },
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

  const optionsToSubmit: JobOptions = {
    ...options,
    background_music: bgmCfg,
    // Giao dien chi con giong co san: cau hinh cu co giong nhan ban cung doc bang giong dang chon.
    dubbing: { ...options.dubbing, custom_voice_id: null },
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
      ...defaults.subtitle,
      ...(loaded.subtitle ?? {}),
      style: {
        ...defaults.subtitle.style,
        ...(loaded.subtitle?.style ?? {}),
      },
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
      auto_publish: false,
    },
    // Cau hinh cu chua co nhom `hook` -> mac dinh tat (tuong thich nguoc).
    hook: {
      ...defaults.hook!,
      ...(loaded.hook ?? {}),
    },
  };
  if (String(merged.subtitle.style.animation) === "pop_scale")
    merged.subtitle.style.animation = "karaoke_pop";
  return merged;
}
