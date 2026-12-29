import {
  defaultOptions,
  type JobOptions,
  type JobOut,
  type JobPageOut,
} from "../../lib/api_models";

export const JOBS_PAGE_SIZE = 10;

export const STATUS_STYLE: Record<string, { badge: string; dot: string }> = {
  queued: {
    badge:
      "bg-amber-50 text-amber-700 ring-1 ring-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
    dot: "bg-amber-500",
  },
  running: {
    badge:
      "bg-blue-50 text-blue-700 ring-1 ring-blue-200 dark:bg-blue-500/15 dark:text-blue-300 dark:ring-blue-500/30",
    dot: "bg-blue-500 animate-pulse",
  },
  done: {
    badge:
      "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
    dot: "bg-emerald-500",
  },
  failed: {
    badge:
      "bg-rose-50 text-rose-700 ring-1 ring-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30",
    dot: "bg-rose-500",
  },
};

export type HeroMode = "single" | "batch";
export type BatchChannelPresetId =
  | "vi_offline_tiendat"
  | "vi_offline_thaison"
  | "lifestyle_daily_male"
  | "news_knowledge_male"
  | "podcast_story";
export type BatchSubtitleOption = "classic" | "none";

export const BATCH_CHANNEL_PRESETS: {
  id: BatchChannelPresetId;
  label: string;
  executionMode: "GPU_LOCAL";
  sourceLanguage: string | null;
  voice: string;
  domains: string[];
  glossary: string;
  pronunciation?: string;
  preserveOriginalMusic?: boolean;
}[] = [
  {
    id: "vi_offline_tiendat",
    label: "⭐ Review Khoa học & Công nghệ · Tiến Đạt (ZeroTTS Offline) + Nhạc nền gốc AI",
    executionMode: "GPU_LOCAL",
    sourceLanguage: null,
    voice: "local:tien-dat",
    domains: ["it", "hardware"],
    glossary:
      "HTX Studio=HTX Studio\nCNC=máy CNC\n3D printer=máy in 3D\nservo=động cơ servo\nstepper motor=động cơ bước\nsensor=cảm biến\nPCB=bảng mạch PCB\nLED=đèn LED",
    pronunciation:
      "HTX=hát tê ích\nCNC=xi en xi\nPCB=pi xi bi\nservo=sơ vô\nLED=lét\nArduino=a đu i nô\nWi-Fi=oai phai",
    preserveOriginalMusic: true,
  },
  {
    id: "vi_offline_thaison",
    label: "Review Nhanh · Thái Sơn (VieNeu v3 Turbo Offline) + Nhạc nền gốc AI",
    executionMode: "GPU_LOCAL",
    sourceLanguage: null,
    voice: "local:thai-son",
    domains: ["it", "hardware"],
    glossary: "英伟达 = NVIDIA\n微软 = Microsoft\n大模型 = mô hình ngôn ngữ lớn",
    preserveOriginalMusic: true,
  },
  {
    id: "lifestyle_daily_male",
    label: "Đời sống & Mẹo hay · Gia Huy (ZeroTTS Offline)",
    executionMode: "GPU_LOCAL",
    sourceLanguage: null,
    voice: "local:gia-huy",
    domains: ["culinary", "fashion", "education"],
    glossary: "",
  },
  {
    id: "news_knowledge_male",
    label: "Tin tức & Kiến thức · Quang Minh (ZeroTTS Offline)",
    executionMode: "GPU_LOCAL",
    sourceLanguage: null,
    voice: "local:quang-minh",
    domains: ["it", "finance", "education"],
    glossary: "",
  },
  {
    id: "podcast_story",
    label: "Kể chuyện / Podcast · Hữu Đức (ZeroTTS Offline)",
    executionMode: "GPU_LOCAL",
    sourceLanguage: null,
    voice: "local:huu-duc",
    domains: ["cinema", "culinary"],
    glossary: "",
  },
];

export const BATCH_SUBTITLE_CHOICES: {
  id: BatchSubtitleOption;
  label: string;
}[] = [
  { id: "none", label: "Không — Không gắn & không xuất phụ đề (mặc định)" },
  { id: "classic", label: "Có — Gắn phụ đề Cổ điển (khổ dọc 9:16)" },
];

export function parseBatchUrls(raw: string): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    if (!seen.has(trimmed)) {
      seen.add(trimmed);
      result.push(trimmed);
    }
  }
  return result;
}

export function buildBatch(
  batchPresetId: BatchChannelPresetId,
  batchSubtitle: BatchSubtitleOption,
  batchAutoTikTok: boolean,
) {
  const preset =
    BATCH_CHANNEL_PRESETS.find((p) => p.id === batchPresetId) ?? BATCH_CHANNEL_PRESETS[0];
  const base = defaultOptions();
  const burnIn = batchSubtitle !== "none";

  const useOrigMusic = Boolean(preset.preserveOriginalMusic);
  const options: JobOptions = {
    ...base,
    execution_mode: "GPU_LOCAL",
    source: {
      ...base.source,
      source_language: preset.sourceLanguage,
      input_mode: "download",
      download: { url: "", quality: "1080p", title: null },
    },
    dubbing: {
      ...base.dubbing,
      enabled: true,
      target_language: "vi",
      voice: preset.voice,
      pitch_hz: 0,
      prefer_quality: false,
      custom_voice_id: null,
    },
    translation: {
      ...base.translation,
      pronunciation_domains: preset.domains,
      glossary: preset.glossary,
      pronunciation: preset.pronunciation ?? "",
      max_chars_per_line: 38,
      max_lines: 2,
    },
    subtitle: {
      burn_in: burnIn,
      style: { ...base.subtitle.style },
    },
    audio: {
      original_volume: 0.1,
      dub_volume: 1,
      ducking: !useOrigMusic,
      broadcast_mastering: true,
      preserve_original_music: useOrigMusic,
      original_music_volume: base.audio.original_music_volume,
      original_music_ducking: false,
    },
    tiktok: {
      auto_publish: batchAutoTikTok,
      mode: "inbox",
      privacy_level: "SELF_ONLY",
      convert_vertical: true,
    },
  };

  return options;
}
export function normalizeJobPage(
  raw: JobPageOut | JobOut[] | undefined,
  fallbackPage = 1,
  pageSize = JOBS_PAGE_SIZE,
): JobPageOut {
  if (Array.isArray(raw)) {
    const counts = {
      all: raw.length,
      active: raw.filter((j) => j.status === "queued" || j.status === "running").length,
      done: raw.filter((j) => j.status === "done").length,
      failed: raw.filter((j) => j.status === "failed").length,
    };
    const totalPages = Math.max(1, Math.ceil(raw.length / pageSize));
    const safePage = Math.max(1, Math.min(fallbackPage, totalPages));
    const start = (safePage - 1) * pageSize;
    return {
      items: raw.slice(start, start + pageSize),
      page: safePage,
      page_size: pageSize,
      total: raw.length,
      total_pages: totalPages,
      counts,
    };
  }
  if (raw && Array.isArray(raw.items)) {
    return raw;
  }
  return {
    items: [],
    page: Math.max(1, fallbackPage),
    page_size: pageSize,
    total: 0,
    total_pages: 1,
    counts: { all: 0, active: 0, done: 0, failed: 0 },
  };
}

export type PaginationEntry = number | "ellipsis";

export function buildPaginationItems(currentPage: number, totalPages: number): PaginationEntry[] {
  const total = Math.max(1, Math.floor(totalPages));
  const current = Math.max(1, Math.min(Math.floor(currentPage), total));
  if (total <= 7) {
    return Array.from({ length: total }, (_, idx) => idx + 1);
  }
  const items: PaginationEntry[] = [1];
  const windowStart = Math.max(2, Math.min(current - 1, total - 4));
  const windowEnd = Math.min(total - 1, Math.max(current + 1, 5));

  if (windowStart > 2) items.push("ellipsis");
  for (let p = windowStart; p <= windowEnd; p += 1) {
    items.push(p);
  }
  if (windowEnd < total - 1) items.push("ellipsis");
  items.push(total);
  return items;
}

export function pollJobs(data?: JobOut[] | JobPageOut) {
  if (!data) return 30000;
  if (Array.isArray(data)) {
    return data.some((j) => j.status === "queued" || j.status === "running") ? 3000 : 30000;
  }
  return (data.counts?.active ?? 0) > 0 ||
    data.items.some((j) => j.status === "queued" || j.status === "running")
    ? 3000
    : 30000;
}
