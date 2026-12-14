import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import JobConfigHistoryCard from "../components/JobConfigHistoryCard";
import StageProgress from "../components/JobProgress";
import Spinner from "../components/Spinner";
import { api, ApiError } from "../lib/api_client";
import {
  defaultOptions,
  type BatchCreateJobsOut,
  type JobOptions,
  type JobOut,
  type SavedPresetOut,
  type SubtitleAnimationId,
} from "../lib/api_models";
import {
  animationDisplayName,
  languageName,
  STATUS_LABELS,
  voiceDisplayName,
} from "../lib/job_options";

const STATUS_STYLE: Record<string, { badge: string; dot: string }> = {
  queued: { badge: "bg-amber-50 text-amber-700 ring-1 ring-amber-200", dot: "bg-amber-500" },
  running: {
    badge: "bg-blue-50 text-blue-700 ring-1 ring-blue-200",
    dot: "bg-blue-500 animate-pulse",
  },
  done: { badge: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200", dot: "bg-emerald-500" },
  failed: { badge: "bg-rose-50 text-rose-700 ring-1 ring-rose-200", dot: "bg-rose-500" },
};

type HeroMode = "single" | "batch";
type BatchChannelPresetId =
  | "htx_tech_review"
  | "tech_tiktok_male"
  | "lifestyle_daily_male"
  | "news_knowledge_male"
  | "podcast_story";
type BatchSubtitleOption =
  | "pop_scale"
  | "karaoke_pop"
  | "hormozi_bold"
  | "typewriter_tech"
  | "neon_glow"
  | "none";

const BATCH_CHANNEL_PRESETS: {
  id: BatchChannelPresetId;
  label: string;
  executionMode: "GPU_LOCAL" | "CLOUD_FREE_API";
  sourceLanguage: string | null;
  voice: string;
  domains: string[];
  glossary: string;
  pronunciation?: string;
  preserveOriginalMusic?: boolean;
}[] = [
  {
    id: "htx_tech_review",
    label: "⭐ Bộ lưu Review Công nghệ HTX · Giọng Nam + Nhạc nền gốc AI",
    executionMode: "GPU_LOCAL",
    sourceLanguage: null,
    voice: "vi-preset:tiktok_review",
    domains: ["it", "hardware"],
    glossary:
      "HTX Studio=HTX Studio\nCNC=máy CNC\n3D printer=máy in 3D\nservo=động cơ servo\nstepper motor=động cơ bước\nsensor=cảm biến\nPCB=bảng mạch PCB\nLED=đèn LED",
    pronunciation:
      "HTX=hát tê ích\nCNC=xi en xi\nPCB=pi xi bi\nservo=sơ vô\nLED=lét\nArduino=a đu i nô\nWi-Fi=oai phai",
    preserveOriginalMusic: true,
  },
  {
    id: "tech_tiktok_male",
    label: "Review Công nghệ Trung → Việt (Cloud) · Giọng Nam",
    executionMode: "CLOUD_FREE_API",
    sourceLanguage: "zh",
    voice: "vi-preset:tiktok_review",
    domains: ["it", "hardware"],
    glossary: "英伟达 = NVIDIA\n微软 = Microsoft\n大模型 = mô hình ngôn ngữ lớn",
  },
  {
    id: "lifestyle_daily_male",
    label: "Đời sống & Mẹo hay · Giọng Nam Tự nhiên",
    executionMode: "CLOUD_FREE_API",
    sourceLanguage: null,
    voice: "vi-preset:tiktok_review",
    domains: ["culinary", "fashion", "education"],
    glossary: "",
  },
  {
    id: "news_knowledge_male",
    label: "Tin tức & Kiến thức Đa nguồn · Giọng Nam",
    executionMode: "CLOUD_FREE_API",
    sourceLanguage: null,
    voice: "vi-preset:tiktok_review",
    domains: ["it", "finance", "education"],
    glossary: "",
  },
  {
    id: "podcast_story",
    label: "Kể chuyện / Podcast · Giọng Truyền cảm",
    executionMode: "CLOUD_FREE_API",
    sourceLanguage: null,
    voice: "vi-preset:storyteller",
    domains: ["cinema", "culinary"],
    glossary: "",
  },
];

const BATCH_SUBTITLE_CHOICES: {
  id: BatchSubtitleOption;
  label: string;
  highlight: string;
}[] = [
  { id: "pop_scale", label: "Pop Scale (Chuẩn HTX Studio)", highlight: "#FACC15" },
  { id: "karaoke_pop", label: "Karaoke Pop (Hot TikTok)", highlight: "#FACC15" },
  { id: "hormozi_bold", label: "Hormozi Bold (Impact)", highlight: "#FACC15" },
  { id: "typewriter_tech", label: "Tech Slide (Công nghệ)", highlight: "#22D3EE" },
  { id: "neon_glow", label: "Neon Glow (Nền tối)", highlight: "#22D3EE" },
  { id: "none", label: "Không gắn phụ đề cứng", highlight: "#FFFFFF" },
];

function parseBatchUrls(raw: string): string[] {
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

export default function Studio() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [expandedConfigJobId, setExpandedConfigJobId] = useState<string | null>(null);
  const [heroMode, setHeroMode] = useState<HeroMode>("single");
  const [quickUrl, setQuickUrl] = useState("");
  const [quickPresetId, setQuickPresetId] = useState("htx_tech_review");

  // Channel Batch Builder state
  const [batchText, setBatchText] = useState("");
  const [batchPresetId, setBatchPresetId] = useState<BatchChannelPresetId>("htx_tech_review");
  const [batchSubtitle, setBatchSubtitle] = useState<BatchSubtitleOption>("pop_scale");
  const [batchAutoTikTok, setBatchAutoTikTok] = useState(false);
  const [batchTikTokMode, setBatchTikTokMode] = useState<"direct" | "inbox">("inbox");
  const [batchResult, setBatchResult] = useState<BatchCreateJobsOut | null>(null);
  const [batchError, setBatchError] = useState<string | null>(null);

  const parsedBatchUrls = useMemo(() => parseBatchUrls(batchText), [batchText]);
  const batchTooMany = parsedBatchUrls.length > 15;

  const { data: savedPresets = [] } = useQuery({
    queryKey: ["presets"],
    queryFn: () => api.get<SavedPresetOut[]>("/api/presets"),
  });
  const activeQuickPreset =
    savedPresets.find((p) => p.id === quickPresetId) ?? savedPresets[0] ?? null;

  const { data: jobs = [], isLoading } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.get<JobOut[]>("/api/jobs"),
    refetchInterval: 3000,
  });

  const deleteJob = useMutation({
    mutationFn: (id: string) => api.del(`/api/jobs/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const rerunJob = useMutation({
    mutationFn: (id: string) => api.post(`/api/jobs/${id}/rerun`, {}),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const createBatch = useMutation({
    mutationFn: async () => {
      const preset =
        BATCH_CHANNEL_PRESETS.find((p) => p.id === batchPresetId) ?? BATCH_CHANNEL_PRESETS[0];
      const subChoice =
        BATCH_SUBTITLE_CHOICES.find((s) => s.id === batchSubtitle) ?? BATCH_SUBTITLE_CHOICES[0];
      const base = defaultOptions();
      const burnIn = batchSubtitle !== "none";
      const animation: SubtitleAnimationId = burnIn
        ? (batchSubtitle as SubtitleAnimationId)
        : "classic";

      const useOrigMusic = Boolean(preset.preserveOriginalMusic);
      const options: JobOptions = {
        ...base,
        execution_mode: preset.executionMode,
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
          rate_percent: 8,
          pitch_hz: 10,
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
          style: {
            ...base.subtitle.style,
            font: "Be Vietnam Pro",
            font_size: 46,
            font_weight: "bold",
            outline_width: 3,
            position_y: 86,
            animation,
            highlight_color: subChoice.highlight,
          },
        },
        audio: {
          original_volume: useOrigMusic ? 0.0 : 0.12,
          dub_volume: 1,
          ducking: !useOrigMusic,
          broadcast_mastering: true,
          preserve_original_music: useOrigMusic,
          original_music_volume: 0.85,
          original_music_ducking: true,
        },
        tiktok: {
          auto_publish: batchAutoTikTok,
          mode: batchTikTokMode,
          privacy_level: "PUBLIC_TO_EVERYONE",
          convert_vertical: true,
        },
      };

      return api.post<BatchCreateJobsOut>("/api/jobs/batch", {
        urls: parsedBatchUrls,
        options,
      });
    },
    onMutate: () => {
      setBatchError(null);
      setBatchResult(null);
    },
    onSuccess: (res) => {
      setBatchResult(res);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      if (res.errors.length === 0 && res.created.length > 0) {
        setBatchText("");
      }
    },
    onError: (err) => {
      setBatchError(
        err instanceof ApiError
          ? err.message
          : "Không thể khởi tạo hàng loạt. Vui lòng kiểm tra lại danh sách đường dẫn."
      );
    },
  });

  const counts = {
    all: jobs.length,
    active: jobs.filter((j) => j.status === "queued" || j.status === "running").length,
    done: jobs.filter((j) => j.status === "done").length,
    failed: jobs.filter((j) => j.status === "failed").length,
  };

  const visible = jobs.filter((j) => {
    const matchesSearch =
      !search.trim() || j.filename.toLowerCase().includes(search.trim().toLowerCase());
    if (!matchesSearch) return false;
    if (filter === "active") return j.status === "queued" || j.status === "running";
    if (filter === "done") return j.status === "done";
    if (filter === "failed") return j.status === "failed";
    return true;
  });

  const handleQuickStart = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = quickUrl.trim();
    const presetKey = activeQuickPreset?.id ?? quickPresetId;
    if (!cleaned) {
      navigate(`/studio/new?preset=${encodeURIComponent(presetKey)}`);
      return;
    }
    navigate(
      `/studio/new?url=${encodeURIComponent(cleaned)}&preset=${encodeURIComponent(presetKey)}`
    );
  };

  const handleBatchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (parsedBatchUrls.length === 0) {
      setBatchError("Vui lòng dán ít nhất 1 đường dẫn video (mỗi dòng 1 link).");
      return;
    }
    if (batchTooMany) {
      setBatchError("Tối đa 15 video cho mỗi lượt khởi tạo hàng loạt.");
      return;
    }
    createBatch.mutate();
  };

  const filters = [
    { key: "all", label: "Tất cả", count: counts.all },
    { key: "active", label: "Đang xử lý", count: counts.active },
    { key: "done", label: "Hoàn thành", count: counts.done },
    { key: "failed", label: "Thất bại", count: counts.failed },
  ];

  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl px-3.5 py-5 sm:px-4 sm:py-9">
        {/* Quick-Start + Channel Batch Builder Hero */}
        <section className="relative mb-6 overflow-hidden rounded-2xl border border-slate-200/80 bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 p-4 text-white shadow-lg sm:mb-8 sm:rounded-3xl sm:p-8">
          <div className="pointer-events-none absolute -right-20 -top-20 h-64 w-64 rounded-full bg-orange-500/20 blur-3xl" />

          <div className="relative z-10">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <span className="inline-flex w-fit items-center gap-1.5 rounded-full bg-white/10 px-3 py-1 text-xs font-semibold text-orange-300 ring-1 ring-white/15">
                <span className="h-1.5 w-1.5 rounded-full bg-orange-400" />
                Studio Lồng Tiếng AI · Chuẩn Phát Sóng v3
              </span>

              {/* Mode Switch: 1 Video vs Batch */}
              <div
                role="tablist"
                aria-label="Chế độ khởi tạo tác vụ"
                className="inline-flex w-fit rounded-xl border border-white/15 bg-slate-950/60 p-1 backdrop-blur"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={heroMode === "single"}
                  onClick={() => setHeroMode("single")}
                  className={
                    "rounded-lg px-3.5 py-1.5 text-xs font-semibold transition " +
                    (heroMode === "single"
                      ? "bg-primary text-white shadow-sm"
                      : "text-slate-300 hover:text-white")
                  }
                >
                  1 Video
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={heroMode === "batch"}
                  onClick={() => setHeroMode("batch")}
                  className={
                    "inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition " +
                    (heroMode === "batch"
                      ? "bg-primary text-white shadow-sm"
                      : "text-slate-300 hover:text-white")
                  }
                >
                  <span>Hàng loạt (Xây kênh)</span>
                  <span className="rounded bg-white/15 px-1.5 py-0.5 text-[10px] font-bold">
                    2–15
                  </span>
                </button>
              </div>
            </div>

            {heroMode === "single" ? (
              <div className="max-w-3xl">
                <h1 className="mt-3 text-2xl font-extrabold tracking-tight sm:text-3xl">
                  Dịch & lồng tiếng video chỉ trong 1 bước
                </h1>
                <p className="mt-2 text-sm leading-relaxed text-slate-300">
                  {activeQuickPreset?.description ||
                    "Dán đường dẫn YouTube, TikTok hoặc Bilibili để tự động áp dụng Bộ lưu Review Công nghệ HTX (GPU RTX, giọng nam +10Hz/+8%, giữ nhạc nền gốc AI 85%, phụ đề Pop Scale, chuẩn -14 LUFS)."}
                </p>

                {savedPresets.length > 0 && (
                  <div className="no-scrollbar mt-3 flex items-center gap-2 overflow-x-auto pb-0.5 sm:flex-wrap sm:overflow-visible">
                    <span className="shrink-0 text-[11px] font-semibold text-slate-400">
                      Bộ lưu:
                    </span>
                    {savedPresets.map((preset) => {
                      const active = (activeQuickPreset?.id ?? quickPresetId) === preset.id;
                      return (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => setQuickPresetId(preset.id)}
                          className={
                            "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1 text-xs font-semibold transition " +
                            (active
                              ? "bg-emerald-500 text-white shadow-sm ring-1 ring-emerald-300/60"
                              : "bg-white/10 text-slate-200 ring-1 ring-white/15 hover:bg-white/15")
                          }
                        >
                          <span>{preset.id === "htx_tech_review" ? "⭐" : "📦"}</span>
                          <span>{preset.name}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                <form
                  onSubmit={handleQuickStart}
                  className="mt-5 flex flex-col gap-2.5 sm:flex-row sm:items-center"
                >
                  <div className="relative flex-1">
                    <input
                      type="url"
                      value={quickUrl}
                      onChange={(e) => setQuickUrl(e.target.value)}
                      placeholder="Dán link YouTube (vd. https://www.youtube.com/watch?v=...)"
                      className="w-full rounded-xl border border-white/15 bg-white/10 px-4 py-3 text-base text-white placeholder:text-slate-400 outline-none backdrop-blur transition focus:border-orange-400 focus:bg-white/15 focus:ring-4 focus:ring-orange-500/20 sm:text-sm"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2 sm:flex sm:items-center">
                    <button
                      type="submit"
                      className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl bg-primary px-3 py-3 text-xs font-semibold text-white shadow-md transition hover:bg-primary-hover active:scale-[0.98] sm:gap-2 sm:px-5 sm:text-sm"
                    >
                      <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M8 5v14l11-7z" />
                      </svg>
                      Lồng tiếng ngay
                    </button>
                    <Link
                      to="/studio/new"
                      className="inline-flex min-h-[44px] shrink-0 items-center justify-center whitespace-nowrap rounded-xl border border-white/20 bg-white/5 px-3 py-3 text-xs font-medium text-white transition hover:bg-white/10 sm:px-4 sm:text-sm"
                    >
                      Tải tệp lên
                    </Link>
                  </div>
                </form>
              </div>
            ) : (
              <form onSubmit={handleBatchSubmit} className="mt-4 space-y-4">
                <div>
                  <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">
                    Khởi tạo hàng loạt để xây kênh tự động
                  </h1>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-300">
                    Dán 2–15 đường dẫn YouTube/TikTok/Bilibili (mỗi dòng 1 link). Toàn bộ hàng đợi sẽ chạy song song theo cùng giọng đọc, hiệu ứng phụ đề và chuẩn âm thanh phát sóng.
                  </p>
                </div>

                <div className="grid gap-4 lg:grid-cols-12">
                  {/* URL List Textarea */}
                  <div className="lg:col-span-7">
                    <div className="mb-1.5 flex items-center justify-between text-xs">
                      <label htmlFor="batch-urls-input" className="font-semibold text-slate-200">
                        Danh sách đường dẫn video (1 link / dòng)
                      </label>
                      <span
                        className={
                          "rounded-full px-2 py-0.5 font-mono text-[11px] font-bold " +
                          (batchTooMany
                            ? "bg-rose-500/20 text-rose-200 ring-1 ring-rose-400/40"
                            : parsedBatchUrls.length > 0
                              ? "bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-400/30"
                              : "bg-white/10 text-slate-300")
                        }
                      >
                        {parsedBatchUrls.length} / 15 video
                      </span>
                    </div>
                    <textarea
                      id="batch-urls-input"
                      rows={5}
                      value={batchText}
                      onChange={(e) => {
                        setBatchText(e.target.value);
                        setBatchError(null);
                      }}
                      placeholder={
                        "https://www.youtube.com/watch?v=video_1\nhttps://www.youtube.com/watch?v=video_2\nhttps://www.youtube.com/watch?v=video_3"
                      }
                      className="w-full rounded-xl border border-white/15 bg-slate-950/60 px-3.5 py-2.5 font-mono text-xs leading-relaxed text-white placeholder:text-slate-500 outline-none transition focus:border-orange-400 focus:ring-4 focus:ring-orange-500/20"
                    />
                  </div>

                  {/* Preset & Subtitle & TikTok Controls */}
                  <div className="flex flex-col justify-between gap-3 rounded-2xl border border-white/10 bg-white/5 p-4 backdrop-blur lg:col-span-5">
                    <div className="space-y-3">
                      <div>
                        <label
                          htmlFor="batch-channel-preset"
                          className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-300"
                        >
                          Bộ cấu hình kênh nhanh
                        </label>
                        <select
                          id="batch-channel-preset"
                          value={batchPresetId}
                          onChange={(e) => setBatchPresetId(e.target.value as BatchChannelPresetId)}
                          className="w-full rounded-xl border border-white/15 bg-slate-900 px-3 py-2 text-xs font-medium text-white outline-none focus:border-orange-400"
                        >
                          {BATCH_CHANNEL_PRESETS.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label
                          htmlFor="batch-subtitle-preset"
                          className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-300"
                        >
                          Hiệu ứng phụ đề động
                        </label>
                        <select
                          id="batch-subtitle-preset"
                          value={batchSubtitle}
                          onChange={(e) => setBatchSubtitle(e.target.value as BatchSubtitleOption)}
                          className="w-full rounded-xl border border-white/15 bg-slate-900 px-3 py-2 text-xs font-medium text-white outline-none focus:border-orange-400"
                        >
                          {BATCH_SUBTITLE_CHOICES.map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      <label className="flex cursor-pointer items-center gap-2.5 pt-0.5 text-xs font-medium text-slate-200">
                        <input
                          type="checkbox"
                          checked={batchAutoTikTok}
                          onChange={(e) => setBatchAutoTikTok(e.target.checked)}
                          className="h-4 w-4 rounded border-white/30 accent-primary"
                        />
                        <span>Tự động đẩy TikTok 9:16 sau khi xong</span>
                      </label>
                      {batchAutoTikTok && (
                        <select
                          value={batchTikTokMode}
                          onChange={(e) => setBatchTikTokMode(e.target.value as "direct" | "inbox")}
                          className="w-full rounded-xl border border-white/15 bg-slate-900 px-3 py-1.5 text-xs font-medium text-white outline-none focus:border-orange-400"
                        >
                          <option value="direct">Đăng thẳng lên kênh (0 chạm)</option>
                          <option value="inbox">Đẩy vào Hộp thư / Nháp (dễ gắn giỏ hàng)</option>
                        </select>
                      )}
                    </div>

                    <button
                      type="submit"
                      disabled={createBatch.isPending || parsedBatchUrls.length === 0 || batchTooMany}
                      className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white shadow-md transition hover:bg-primary-hover active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      {createBatch.isPending && <Spinner className="h-4 w-4" />}
                      {createBatch.isPending
                        ? "Đang khởi tạo hàng đợi..."
                        : `Khởi tạo hàng loạt (${parsedBatchUrls.length} video)`}
                    </button>
                  </div>
                </div>

                {/* Live Feedback for Batch Submission */}
                {batchError && (
                  <div className="rounded-xl border border-rose-400/40 bg-rose-500/15 px-4 py-2.5 text-xs font-medium text-rose-100">
                    {batchError}
                  </div>
                )}

                {batchResult && (
                  <div className="space-y-2 rounded-xl border border-emerald-400/30 bg-emerald-500/10 p-3.5 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-emerald-200">
                        ✓ Đã khởi tạo thành công {batchResult.created.length} tác vụ vào hàng đợi
                      </span>
                      {batchResult.errors.length > 0 && (
                        <span className="rounded-full bg-amber-500/20 px-2 py-0.5 font-semibold text-amber-200">
                          {batchResult.errors.length} link lỗi
                        </span>
                      )}
                    </div>

                    {batchResult.created.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {batchResult.created.map((job, idx) => (
                          <Link
                            key={job.id}
                            to={`/studio/jobs/${job.id}`}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-white/10 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-white/20"
                          >
                            <span className="text-emerald-300">#{idx + 1}</span>
                            <span className="max-w-[200px] truncate">{job.filename}</span>
                          </Link>
                        ))}
                      </div>
                    )}

                    {batchResult.errors.length > 0 && (
                      <ul className="mt-2 space-y-1 border-t border-white/10 pt-2 text-[11px] text-amber-200">
                        {batchResult.errors.map((item, idx) => (
                          <li key={idx} className="truncate">
                            • <span className="font-mono">{item.url}</span>: {item.error}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </form>
            )}
          </div>
        </section>

        {/* KPI Cards */}
        <section className="mb-7 grid grid-cols-2 gap-3.5 sm:grid-cols-4">
          {[
            {
              label: "Tổng số tác vụ",
              value: counts.all,
              accent: "bg-slate-100 text-slate-700",
              icon: "M3.75 6A2.25 2.25 0 0 1 6 3.75h2.25A2.25 2.25 0 0 1 10.5 6v2.25a2.25 2.25 0 0 1-2.25 2.25H6a2.25 2.25 0 0 1-2.25-2.25V6ZM3.75 15.75A2.25 2.25 0 0 1 6 13.5h2.25a2.25 2.25 0 0 1 2.25 2.25V18a2.25 2.25 0 0 1-2.25 2.25H6A2.25 2.25 0 0 1 3.75 18v-2.25ZM13.5 6a2.25 2.25 0 0 1 2.25-2.25H18A2.25 2.25 0 0 1 20.25 6v2.25A2.25 2.25 0 0 1 18 10.5h-2.25a2.25 2.25 0 0 1-2.25-2.25V6ZM13.5 15.75a2.25 2.25 0 0 1 2.25-2.25H18a2.25 2.25 0 0 1 2.25 2.25V18A2.25 2.25 0 0 1 18 20.25h-2.25A2.25 2.25 0 0 1 13.5 18v-2.25Z",
            },
            {
              label: "Đang xử lý",
              value: counts.active,
              accent: "bg-blue-50 text-blue-600",
              icon: "M12 6v6h4.5m4.5 0a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
            },
            {
              label: "Hoàn thành",
              value: counts.done,
              accent: "bg-emerald-50 text-emerald-600",
              icon: "M9 12.75 11.25 15 15 9.75M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
            },
            {
              label: "Thất bại",
              value: counts.failed,
              accent: "bg-rose-50 text-rose-600",
              icon: "M12 9v3.75m9-.75a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9 3.75h.008v.008H12v-.008Z",
            },
          ].map((stat) => (
            <div key={stat.label} className="card flex items-center gap-3.5 p-4">
              <span
                className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${stat.accent}`}
              >
                <svg
                  className="h-5 w-5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.9"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" d={stat.icon} />
                </svg>
              </span>
              <div>
                <div className="text-2xl font-extrabold tracking-tight text-ink">{stat.value}</div>
                <div className="text-xs font-medium text-ink-soft">{stat.label}</div>
              </div>
            </div>
          ))}
        </section>

        {/* Toolbar: Filter Pills + Search */}
        <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap gap-1.5">
            {filters.map((f) => {
              const active = filter === f.key;
              return (
                <button
                  key={f.key}
                  onClick={() => setFilter(f.key)}
                  className={
                    "inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition " +
                    (active
                      ? "bg-ink text-white shadow-xs"
                      : "border border-line bg-white text-ink-soft hover:border-slate-300 hover:text-ink")
                  }
                >
                  <span>{f.label}</span>
                  <span
                    className={
                      "rounded-full px-1.5 py-0.5 text-[11px] font-bold " +
                      (active ? "bg-white/20 text-white" : "bg-slate-100 text-ink-soft")
                    }
                  >
                    {f.count}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="relative w-full sm:w-64">
            <svg
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z"
              />
            </svg>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên video..."
              className="input py-2 pl-9"
            />
          </div>
        </div>

        {/* Loading Skeleton */}
        {isLoading && (
          <div className="space-y-3.5">
            {[0, 1, 2].map((i) => (
              <div key={i} className="card h-28 animate-pulse bg-slate-100/80" />
            ))}
          </div>
        )}

        {/* Empty State */}
        {!isLoading && visible.length === 0 && (
          <div className="card flex flex-col items-center justify-center py-14 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary-soft text-primary">
              <svg
                className="h-6 w-6"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="m15.75 10.5 4.72-4.72a.75.75 0 0 1 1.28.53v11.38a.75.75 0 0 1-1.28.53l-4.72-4.72M4.5 18.75h9a2.25 2.25 0 0 0 2.25-2.25v-9a2.25 2.25 0 0 0-2.25-2.25h-9A2.25 2.25 0 0 0 2.25 7.5v9a2.25 2.25 0 0 0 2.25 2.25Z"
                />
              </svg>
            </div>
            <h3 className="text-base font-bold text-ink">
              {search.trim() ? "Không tìm thấy video phù hợp" : "Chưa có tác vụ nào"}
            </h3>
            <p className="mt-1 max-w-sm text-sm text-ink-soft">
              {search.trim()
                ? "Thử xóa từ khóa tìm kiếm hoặc chuyển sang bộ lọc Tất cả."
                : "Dán link YouTube ở khung phía trên hoặc tải tệp video lên để bắt đầu lồng tiếng."}
            </p>
            {!search.trim() && (
              <Link to="/studio/new" className="btn-primary mt-4">
                + Tạo tác vụ đầu tiên
              </Link>
            )}
          </div>
        )}

        {/* Job List */}
        <div className="space-y-3.5">
          {visible.map((job) => {
            const st = STATUS_STYLE[job.status] ?? STATUS_STYLE.queued;
            return (
              <div key={job.id} className="card hover:shadow-card-hover">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <Link
                        to={`/studio/jobs/${job.id}`}
                        className="line-clamp-2 text-[15px] font-bold leading-snug text-ink transition hover:text-primary sm:truncate sm:text-base"
                        title={job.filename}
                      >
                        {job.filename}
                      </Link>
                      <span
                        className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${st.badge}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
                        {STATUS_LABELS[job.status] ?? job.status}
                      </span>
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-bold text-indigo-700 ring-1 ring-indigo-200">
                        v{job.current_version ?? 1}
                        {(job.version_count ?? 1) > 1 ? ` · ${job.version_count} bản` : ""}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-ink-soft">
                      Tạo lúc {new Date(job.created_at).toLocaleString("vi-VN")}
                    </p>
                    {job.config_summary && (
                      <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">
                          {job.config_summary.execution_mode === "GPU_LOCAL"
                            ? "🖥️ GPU Local"
                            : "⚡ Cloud AI"}
                        </span>
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                          {job.config_summary.source_language
                            ? languageName(job.config_summary.source_language)
                            : "Tự nhận"}{" "}
                          →{" "}
                          {job.config_summary.dubbing_enabled
                            ? languageName(job.config_summary.target_language)
                            : "Phụ đề"}
                        </span>
                        {job.config_summary.dubbing_enabled && (
                          <span className="rounded-md bg-orange-50 px-2 py-0.5 font-medium text-orange-800 ring-1 ring-orange-200/70">
                            🎙️ {voiceDisplayName(job.config_summary.voice, job.config_summary.custom_voice_id)}
                          </span>
                        )}
                        <span
                          className={
                            "inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-medium " +
                            (job.config_summary.burn_in
                              ? "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200/70"
                              : "bg-slate-100 text-slate-600")
                          }
                        >
                          {job.config_summary.burn_in ? (
                            <>
                              <span
                                className="h-2 w-2 rounded-full"
                                style={{
                                  backgroundColor:
                                    job.config_summary.subtitle_highlight_color || "#FACC15",
                                }}
                              />
                              Hardsub: {animationDisplayName(job.config_summary.subtitle_animation)} ·{" "}
                              {job.config_summary.subtitle_font}{" "}
                              {job.config_summary.subtitle_font_size}px
                            </>
                          ) : (
                            "Phụ đề rời"
                          )}
                        </span>
                        {job.config_summary.bgm_enabled ? (
                          <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-800 ring-1 ring-indigo-200/70">
                            🎵 Nhạc nền {Math.round((job.config_summary.bgm_volume ?? 0.22) * 100)}%
                          </span>
                        ) : job.config_summary.preserve_original_music ? (
                          <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-800 ring-1 ring-indigo-200/70">
                            🎼 Nhạc nền gốc AI{" "}
                            {Math.round((job.config_summary.original_music_volume ?? 0.85) * 100)}%
                          </span>
                        ) : null}
                        {job.config_summary.trim_seconds && (
                          <span className="rounded-md bg-amber-50 px-2 py-0.5 font-medium text-amber-800 ring-1 ring-amber-200/70">
                            ✂️ Cắt thử {job.config_summary.trim_seconds}s
                          </span>
                        )}
                        {job.config_summary.parent_job_id && (
                          <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700 ring-1 ring-indigo-200/70">
                            ↳ Bản chỉnh lại
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-2 sm:flex sm:shrink-0 sm:flex-wrap sm:items-center">
                    {job.status === "done" && (
                      <Link
                        to={`/studio/jobs/${job.id}`}
                        className="btn-primary col-span-2 whitespace-nowrap px-3.5 py-2 text-xs sm:col-span-1 sm:py-1.5"
                      >
                        Xem & Tải
                      </Link>
                    )}
                    {job.status !== "done" && (
                      <Link
                        to={`/studio/jobs/${job.id}`}
                        className="btn-ghost col-span-2 whitespace-nowrap px-3 py-2 text-xs sm:col-span-1 sm:py-1.5"
                      >
                        Chi tiết
                      </Link>
                    )}
                    <button
                      type="button"
                      className={
                        "btn-ghost whitespace-nowrap px-3 py-1.5 text-xs " +
                        (expandedConfigJobId === job.id
                          ? "border-primary bg-primary-soft text-primary"
                          : "")
                      }
                      onClick={() =>
                        setExpandedConfigJobId((curr) => (curr === job.id ? null : job.id))
                      }
                    >
                      {expandedConfigJobId === job.id ? "Ẩn cấu hình" : "Xem cấu hình"}
                    </button>
                    <Link
                      to={`/studio/new?fromJob=${encodeURIComponent(job.id)}`}
                      className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs font-semibold text-primary hover:border-primary/50"
                    >
                      ✏️ Tạo v{(job.current_version ?? 1) + 1}
                    </Link>
                    {job.status === "done" && (
                      <Link
                        to={`/studio/jobs/${job.id}/edit`}
                        className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs"
                      >
                        Sửa phụ đề
                      </Link>
                    )}
                    <button
                      className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs"
                      disabled={rerunJob.isPending && rerunJob.variables === job.id}
                      onClick={() => rerunJob.mutate(job.id)}
                    >
                      {rerunJob.isPending && rerunJob.variables === job.id && (
                        <Spinner className="h-3 w-3" />
                      )}
                      Chạy lại
                    </button>
                    <button
                      className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs text-rose-600 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
                      disabled={deleteJob.isPending && deleteJob.variables === job.id}
                      onClick={() => {
                        if (confirm(`Bạn có chắc muốn xóa vĩnh viễn tác vụ "${job.filename}"?`))
                          deleteJob.mutate(job.id);
                      }}
                    >
                      {deleteJob.isPending && deleteJob.variables === job.id && (
                        <Spinner className="h-3 w-3" />
                      )}
                      Xóa
                    </button>
                  </div>
                </div>

                {expandedConfigJobId === job.id && (
                  <div className="mt-4 min-w-0 border-t border-line/70 pt-4">
                    <JobConfigHistoryCard jobId={job.id} />
                  </div>
                )}

                {(job.status === "queued" || job.status === "running") && (
                  <div className="mt-4 border-t border-line/70 pt-3.5">
                    <StageProgress progress={job.progress} label={job.stage_label} />
                  </div>
                )}

                {job.error_message && (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-900">
                    {job.error_message}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </main>
    </div>
  );
}
