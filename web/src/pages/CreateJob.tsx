import type { Download } from "../lib/options.generated";
function downloadQuality(value?: string): Download["quality"] {
  return value === "1080p" || value === "720p" || value === "480p" ? value : "best";
}
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import BackgroundMusicEditor from "../components/BackgroundMusicEditor";
import ExecutionEngineToggle, { type ExecutionMode } from "../components/ExecutionModeToggle";
import NavBar from "../components/AppNavigation";
import Spinner from "../components/Spinner";
import SubtitlePlayground from "../components/SubtitlePlayground";
import { api } from "../lib/api_client";
import { findAnimationPreset, useSubtitleAnimations } from "../lib/subtitle_presets";
import {
  FONT_CHOICES,
  languageName,
  PRONUNCIATION_DOMAIN_CHOICES,
  RENDER_QUALITY_CHOICES,
  TRANSLATE_PRESETS,
  TRIM_CHOICES,
} from "../lib/job_options";
import {
  defaultOptions,
  type CustomVoiceOut,
  type JobConfigOut,
  type JobOptions,
  type JobOut,
  type SavedPresetOut,
  type VideoMetadata,
  type VoiceInfo,
} from "../lib/api_models";

const STEPS = [
  { key: "source", title: "Nguồn", desc: "Video và ngôn ngữ" },
  { key: "voice", title: "Giọng đọc", desc: "Âm thanh và người nói" },
  { key: "translate", title: "Dịch", desc: "Giọng điệu và ngữ cảnh" },
  { key: "subtitle", title: "Phụ đề", desc: "Kiểu dáng và cách hiển thị" },
  { key: "audio", title: "Âm thanh và tệp xuất", desc: "Phối âm và định dạng" },
  { key: "review", title: "Xem lại", desc: "Kiểm tra cấu hình" },
];

type SourceMode = "upload" | "download";

function formatDuration(seconds?: number | null): string {
  if (!seconds) return "";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export default function NewJob() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [step, setStep] = useState(0);
  const [, setMaxStepReached] = useState(0);
  const [options, setOptions] = useState<JobOptions>(defaultOptions());
  const [file, setFile] = useState<File | null>(null);
  const [bgmFile, setBgmFile] = useState<File | null>(null);
  const [sourceMode, setSourceMode] = useState<SourceMode>("upload");
  const [videoUrl, setVideoUrl] = useState("");
  const [videoMetadata, setVideoMetadata] = useState<VideoMetadata | null>(null);
  const [selectedQuality, setSelectedQuality] = useState("best");
  const [presetIndex, setPresetIndex] = useState(0);
  const [sampleUrl, setSampleUrl] = useState<string | null>(null);
  const [reusedUploadSource, setReusedUploadSource] = useState<{
    jobId: string;
    filename: string;
  } | null>(null);
  const [hydratedFromJobId, setHydratedFromJobId] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const { presets: animationPresets } = useSubtitleAnimations();

  const fromJobId = searchParams.get("fromJob");
  const fromVersionParam = searchParams.get("version");
  const requestedStepKey = searchParams.get("step");

  const {
    data: sourceJobConfig,
    isLoading: sourceConfigLoading,
    isError: sourceConfigError,
  } = useQuery({
    queryKey: ["job-config", fromJobId, fromVersionParam ?? "latest"],
    queryFn: () =>
      api.get<JobConfigOut>(
        `/api/jobs/${fromJobId}/config${fromVersionParam ? `?version=${fromVersionParam}` : ""}`
      ),
    enabled: Boolean(fromJobId),
  });
  const nextVersionNumber = (sourceJobConfig?.active_version ?? 1) + 1;

  const patch = (updates: Partial<JobOptions>) => setOptions((o) => ({ ...o, ...updates }));

  const { data: languages } = useQuery({
    queryKey: ["languages"],
    queryFn: () => api.get<{ targets: string[]; sources: string[] }>("/api/meta/languages"),
  });
  const { data: voices = [], isLoading: voicesLoading } = useQuery({
    queryKey: ["voices", options.dubbing.target_language],
    queryFn: () => api.get<VoiceInfo[]>(`/api/meta/voices/${options.dubbing.target_language}`),
  });
  const { data: customVoices = [] } = useQuery({
    queryKey: ["custom-voices"],
    queryFn: () => api.get<CustomVoiceOut[]>("/api/voices"),
  });
  const usingClonedVoice = Boolean(options.dubbing.custom_voice_id);

  const previewVoice = useMutation({
    mutationFn: async () => {
      const blob = (await api.post<Blob>("/api/meta/voice-sample", {
        language: options.dubbing.target_language,
        voice: options.dubbing.voice ?? voices[0]?.id,
        rate_percent: options.dubbing.rate_percent,
        pitch_hz: options.dubbing.pitch_hz,
      })) as Blob;
      return URL.createObjectURL(blob);
    },
    onSuccess: (url) => {
      setSampleUrl(url);
      setTimeout(() => audioRef.current?.play(), 50);
    },
  });

  const analyzeSource = useMutation({
    mutationFn: async () => {
      const submittedUrl = videoUrl.trim();
      if (!submittedUrl) throw new Error("Vui lòng nhập đường dẫn video trước.");
      return api.post<VideoMetadata>("/api/jobs/source/analyze", { url: submittedUrl });
    },
    onSuccess: (metadata) => {
      setVideoMetadata(metadata);
      setVideoUrl(metadata.url);
      setSelectedQuality(metadata.qualities[0]?.id ?? "best");
    },
  });

  const createJob = useMutation({
    mutationFn: async () => {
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
      // Neu dang chinh cau hinh tu 1 tac vu cu (va khong thay bang tep local moi),
      // goi endpoint /recreate de giu nguyen chuoi lich su phien ban + dung lai tep goc.
      if (fromJobId && !(sourceMode === "upload" && file)) {
        if (bgmCfg.enabled && bgmFile) {
          const bgmForm = new FormData();
          bgmForm.append("bgm_file", bgmFile);
          const uploaded = await api.postForm<{ stored_name: string; filename: string }>(
            `/api/jobs/${fromJobId}/bgm`,
            bgmForm
          );
          optionsToSubmit.background_music = {
            ...bgmCfg,
            stored_name: uploaded.stored_name,
            filename: uploaded.filename,
          };
        }
        return api.post<JobOut>(`/api/jobs/${fromJobId}/recreate`, {
          options: optionsToSubmit,
        });
      }
      if (fromJobId) {
        optionsToSubmit.meta = {
          ...(optionsToSubmit.meta ?? {}),
          parent_job_id: fromJobId,
          parent_filename: sourceJobConfig?.filename,
        };
      }
      const form = new FormData();
      form.append("options", JSON.stringify(optionsToSubmit));
      if (sourceMode === "upload" && file) form.append("file", file);
      if (bgmCfg.enabled && bgmFile) form.append("bgm_file", bgmFile);
      return api.postForm<JobOut>("/api/jobs", form);
    },
    onSuccess: (job) =>
      navigate(
        fromJobId && job.current_version
          ? `/studio/jobs/${job.id}?version=${job.current_version}`
          : `/studio/jobs/${job.id}`
      ),
  });

  const sourceValid =
    sourceMode === "upload"
      ? Boolean(file || reusedUploadSource)
      : Boolean(videoMetadata && selectedQuality);
  const sourceName =
    sourceMode === "upload"
      ? (file?.name ?? reusedUploadSource?.filename ?? "(chưa chọn tệp)")
      : (videoMetadata?.title ?? "(chưa phân tích đường dẫn)");
  // Only the source step has required user input; later steps have valid defaults.
  const canAdvanceFromStep = (index: number) => (index === 0 ? sourceValid : true);
  const selectedVoice =
    voices.find((v) => v.id === options.dubbing.voice) ?? voices[0] ?? null;

  const [activePresetId, setActivePresetId] = useState<string | null>(null);
  const [autoAppliedPresetKey, setAutoAppliedPresetKey] = useState<string | null>(null);
  const [savePresetOpen, setSavePresetOpen] = useState(false);
  const [newPresetName, setNewPresetName] = useState("");
  const [newPresetDesc, setNewPresetDesc] = useState("");
  const [savePresetNotice, setSavePresetNotice] = useState<string | null>(null);

  const { data: savedPresets = [] } = useQuery({
    queryKey: ["presets"],
    queryFn: () => api.get<SavedPresetOut[]>("/api/presets"),
  });

  const savePresetMutation = useMutation({
    mutationFn: () =>
      api.post<SavedPresetOut>("/api/presets", {
        name: newPresetName.trim(),
        description: newPresetDesc.trim(),
        options,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["presets"] });
      setActivePresetId(created.id);
      setNewPresetName("");
      setNewPresetDesc("");
      setSavePresetOpen(false);
      setSavePresetNotice(`Đã lưu bộ cấu hình "${created.name}" thành công!`);
    },
  });

  const deletePresetMutation = useMutation({
    mutationFn: (id: string) => api.del(`/api/presets/${id}`),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: ["presets"] });
      if (activePresetId === id) setActivePresetId(null);
    },
  });

  // Hydrate full config when opening "/studio/new?fromJob=<id>&step=<optional>"
  useEffect(() => {
    if (!fromJobId || !sourceJobConfig?.available || !sourceJobConfig.options) return;
    if (hydratedFromJobId === fromJobId) return;

    const defaults = defaultOptions();
    const loaded = sourceJobConfig.options;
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
        mode:"inbox", privacy_level:"SELF_ONLY", auto_publish:false,
      },
    };
    if (String(merged.subtitle.style.animation)==="pop_scale") merged.subtitle.style.animation="karaoke_pop";
    setOptions(merged);

    const matchedPreset = TRANSLATE_PRESETS.findIndex(
      (p) =>
        p.maxChars === merged.translation.max_chars_per_line &&
        p.maxLines === merged.translation.max_lines
    );
    if (matchedPreset >= 0) setPresetIndex(matchedPreset);

    if (sourceJobConfig.source_mode === "download" && sourceJobConfig.source_url) {
      const q = loaded.source?.download?.quality || "best";
      setSourceMode("download");
      setVideoUrl(sourceJobConfig.source_url);
      setSelectedQuality(q);
      setReusedUploadSource(null);
      setVideoMetadata({
        url: sourceJobConfig.source_url,
        title: loaded.source?.download?.title || sourceJobConfig.filename.replace(/\.mp4$/i, ""),
        qualities: [
          { id: "best", label: "Tốt nhất (mặc định)", format: "mp4" },
          { id: "1080p", label: "Full HD 1080p", format: "mp4" },
          { id: "720p", label: "HD 720p", format: "mp4" },
          { id: "480p", label: "SD 480p", format: "mp4" },
        ],
      });
    } else {
      setSourceMode("upload");
      setFile(null);
      if (sourceJobConfig.source_file_exists) {
        setReusedUploadSource({
          jobId: fromJobId,
          filename: sourceJobConfig.filename,
        });
      } else {
        setReusedUploadSource(null);
      }
    }

    setMaxStepReached(STEPS.length - 1);
    if (requestedStepKey) {
      const targetIdx = STEPS.findIndex((s) => s.key === requestedStepKey);
      if (targetIdx >= 0) setStep(targetIdx);
    }
    setHydratedFromJobId(fromJobId);
  }, [fromJobId, sourceJobConfig, hydratedFromJobId, requestedStepKey]);

  const applySavedPreset = (preset: SavedPresetOut) => {
    const defaults = defaultOptions();
    const p = preset.options ?? {};
    setOptions((o) => ({
      ...defaults,
      ...o,
      ...p,
      execution_mode: p.execution_mode ?? o.execution_mode ?? defaults.execution_mode,
      source: {
        ...defaults.source,
        ...o.source,
        ...(p.source ?? {}),
        download: o.source.download,
      },
      dubbing: {
        ...defaults.dubbing,
        ...(p.dubbing ?? {}),
      },
      translation: {
        ...defaults.translation,
        ...(p.translation ?? {}),
      },
      subtitle: {
        ...defaults.subtitle,
        ...(p.subtitle ?? {}),
        style: {
          ...defaults.subtitle.style,
          ...(p.subtitle?.style ?? {}),
          ...(String(p.subtitle?.style?.animation)==="pop_scale" ? {animation:"karaoke_pop" as const} : {}),
        },
      },
      audio: {
        ...defaults.audio,
        ...(p.audio ?? {}),
      },
      background_music: {
        ...defaults.background_music!,
        ...(p.background_music ?? {}),
      },
      output: {
        ...defaults.output,
        ...(p.output ?? {}),
      },
      tiktok: {
        ...defaults.tiktok!,
        ...(p.tiktok ?? {}),
        mode:"inbox", privacy_level:"SELF_ONLY", auto_publish:o.tiktok?.auto_publish ?? false,
      },
    }));
    if (p.execution_mode) {
      localStorage.setItem("vietdub_execution_mode", p.execution_mode);
    }
    setActivePresetId(preset.id);
  };

  useEffect(() => {
    if (fromJobId) return;
    const initialUrl = searchParams.get("url");
    if (initialUrl) {
      setSourceMode("download");
      setVideoUrl(initialUrl);
    }
  }, [searchParams, fromJobId]);

  useEffect(() => {
    if (fromJobId) return;
    const initialPreset = searchParams.get("preset");
    if (!initialPreset || savedPresets.length === 0) return;
    if (autoAppliedPresetKey === initialPreset) return;
    const matched = savedPresets.find((p) => p.id === initialPreset);
    if (matched) {
      applySavedPreset(matched);
      setAutoAppliedPresetKey(initialPreset);
    }
  }, [searchParams, fromJobId, savedPresets, autoAppliedPresetKey]);

  const resetCurrentStep = () => {
    const defaults = defaultOptions();
    const key = STEPS[step].key;

    if (key === "source") {
      patch({ source: defaults.source });
      setFile(null);
      setSourceMode("upload");
      setVideoUrl("");
      setVideoMetadata(null);
      setSelectedQuality("best");
      setMaxStepReached(0);
      return;
    }
    if (key === "voice") {
      patch({ dubbing: defaults.dubbing });
      setSampleUrl(null);
      return;
    }
    if (key === "translate") {
      patch({ translation: defaults.translation });
      setPresetIndex(0);
      return;
    }
    if (key === "subtitle") {
      patch({ subtitle: defaults.subtitle });
      return;
    }
    if (key === "audio") {
      patch({
        audio: defaults.audio,
        background_music: defaults.background_music,
        output: defaults.output,
      });
      setBgmFile(null);
      return;
    }

    setOptions(defaults);
    setFile(null);
    setBgmFile(null);
    setSourceMode("upload");
    setVideoUrl("");
    setVideoMetadata(null);
    setSelectedQuality("best");
    setPresetIndex(0);
    setSampleUrl(null);
    setMaxStepReached(0);
    setStep(0);
  };

  return (
    <div className="min-h-screen">
      <NavBar />
      <main className="mx-auto max-w-6xl px-4 py-8">
        <div className="mb-6 flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              {fromJobId ? `Tạo phiên bản v${nextVersionNumber} cho cùng video` : "Tạo video"} · Bước{" "}
              {step + 1} / {STEPS.length}
            </p>
            <h1 className="text-2xl font-bold">
              {fromJobId
                ? `Chỉnh sửa cấu hình → Tạo phiên bản v${nextVersionNumber}`
                : "Tạo video"}
            </h1>
          </div>
          <Link to={fromJobId ? `/studio/jobs/${fromJobId}` : "/studio"} className="btn-ghost">
            Hủy
          </Link>
        </div>

        {fromJobId && (
          <div className="mb-6 rounded-2xl border border-indigo-200 bg-indigo-50/70 p-4">
            {sourceConfigLoading ? (
              <p className="flex items-center gap-2 text-xs font-medium text-indigo-900">
                <Spinner className="h-3.5 w-3.5" /> Đang nạp toàn bộ cấu hình cũ từ lịch sử...
              </p>
            ) : sourceConfigError || !sourceJobConfig?.available ? (
              <p className="text-xs text-rose-700">
                Không tải được cấu hình cũ của tác vụ này. Bạn vẫn có thể cấu hình lại từ đầu bên dưới.
              </p>
            ) : (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="text-xs font-bold text-indigo-950">
                    📋 Đang tạo phiên bản{" "}
                    <span className="rounded bg-indigo-600 px-1.5 py-0.5 font-mono text-white">
                      v{nextVersionNumber}
                    </span>{" "}
                    ngay trong cùng tác vụ:{" "}
                    <span className="underline">{sourceJobConfig.filename}</span> (nạp từ v
                    {sourceJobConfig.current_version ?? 1})
                  </p>
                  <p className="mt-0.5 text-xs text-indigo-900/80">
                    Bản v{sourceJobConfig.current_version ?? 1} cũ vẫn được giữ nguyên để so sánh —
                    hãy nhảy thẳng sang bước cần chỉnh rồi bấm{" "}
                    <strong>Tạo phiên bản v{nextVersionNumber}</strong>.
                  </p>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  <Link
                    to={`/studio/jobs/${fromJobId}`}
                    className="rounded-xl border border-indigo-200 bg-white px-3 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-100/60"
                  >
                    Quay lại v{sourceJobConfig.current_version ?? 1}
                  </Link>
                  <button
                    type="button"
                    disabled={!sourceValid || createJob.isPending}
                    onClick={() => createJob.mutate()}
                    className="btn-primary px-4 py-2 text-xs"
                  >
                    {createJob.isPending && <Spinner className="h-3.5 w-3.5" />}
                    {createJob.isPending
                      ? `Đang khởi tạo v${nextVersionNumber}...`
                      : `🚀 Tạo phiên bản v${nextVersionNumber}`}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-col gap-4 sm:gap-6 lg:flex-row">
          {/* Stepper sidebar: compact scrollable pills on mobile, vertical cards on desktop */}
          <aside className="lg:w-60">
            <ol className="no-scrollbar -mx-1 flex gap-2 overflow-x-auto px-1 pb-1 lg:mx-0 lg:flex-col lg:overflow-visible lg:px-0 lg:pb-0">
              {STEPS.map((s, i) => {
                const locked = i > 0 && !sourceValid;
                return (
                  <li key={s.key} className="shrink-0 lg:shrink">
                    <button
                      disabled={locked}
                      onClick={() => {
                        setStep(i);
                        window.scrollTo({ top: 0, behavior: "smooth" });
                      }}
                      title={locked ? "Hoàn thành các bước trước để mở khóa" : undefined}
                      className={
                        "flex items-center whitespace-nowrap rounded-xl border px-3 py-2 text-left text-xs transition lg:block lg:w-full lg:whitespace-normal lg:px-4 lg:py-3 lg:text-sm " +
                        (i === step
                          ? "border-primary bg-primary-soft shadow-xs"
                          : locked
                            ? "cursor-not-allowed border-line bg-white opacity-50"
                            : "border-line bg-white hover:border-primary/40")
                      }
                    >
                      <span
                        className={
                          "mr-2 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold lg:h-6 lg:w-6 lg:text-xs " +
                          (i < step
                            ? "bg-green-500 text-white"
                            : i === step
                              ? "bg-primary text-white"
                              : "bg-cream-dark text-ink-soft")
                        }
                      >
                        {i < step ? "✓" : locked ? "🔒" : i + 1}
                      </span>
                      <span className="font-semibold">{s.title}</span>
                      <p className="ml-8 hidden text-xs text-ink-soft lg:block">{s.desc}</p>
                    </button>
                  </li>
                );
              })}
            </ol>
          </aside>

          {/* Step content */}
          <section className="min-w-0 flex-1">
            <div className="card">
              <div className="mb-5 flex flex-col gap-3 border-b border-line pb-4 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-primary">
                    Bước {step + 1}
                  </p>
                  <p className="text-sm text-ink-soft">{STEPS[step].desc}</p>
                </div>
                <button type="button" className="btn-ghost self-start" onClick={resetCurrentStep}>
                  {step === STEPS.length - 1 ? "Đặt lại tất cả" : "Đặt lại bước này"}
                </button>
              </div>

              {step === 0 && (
                <div className="space-y-5">
                  {/* Bộ lưu cấu hình (Saved Presets) — đồng bộ PC & Mobile */}
                  <div className="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-sm font-bold text-emerald-950">
                          📦 Bộ lưu cấu hình sẵn (áp dụng 1 chạm)
                        </p>
                        <p className="mt-0.5 text-xs text-emerald-900/80">
                          Chọn bộ lưu đã tối ưu để tự động điền toàn bộ giọng đọc, phụ đề, âm thanh & nhạc nền.
                        </p>
                      </div>
                      {sourceValid && (
                        <button
                          type="button"
                          disabled={createJob.isPending}
                          onClick={() => createJob.mutate()}
                          className="btn-primary shrink-0 whitespace-nowrap px-3.5 py-2 text-xs"
                        >
                          {createJob.isPending ? "Đang tạo..." : "▶ Chạy ngay"}
                        </button>
                      )}
                    </div>

                    <div className="grid gap-2.5 sm:grid-cols-2">
                      {savedPresets.map((preset) => {
                        const isSelected = activePresetId === preset.id;
                        const isHtx = preset.id === "htx_tech_review";
                        return (
                          <div
                            key={preset.id}
                            className={
                              "flex flex-col justify-between gap-2.5 rounded-xl border p-3 transition " +
                              (isSelected
                                ? "border-emerald-600 bg-white shadow-sm ring-2 ring-emerald-500/20"
                                : "border-emerald-200/80 bg-white/80 hover:border-emerald-400 hover:bg-white")
                            }
                          >
                            <div>
                              <div className="flex items-start justify-between gap-2">
                                <p className="text-xs font-bold text-ink sm:text-sm">
                                  {isHtx ? "⭐ " : "📦 "}
                                  {preset.name}
                                </p>
                                <span
                                  className={
                                    "shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold " +
                                    (isHtx
                                      ? "bg-emerald-100 text-emerald-800"
                                      : "bg-slate-100 text-slate-700")
                                  }
                                >
                                  {preset.badge}
                                </span>
                              </div>
                              {preset.description && (
                                <p className="mt-1 text-[11px] leading-relaxed text-ink-soft">
                                  {preset.description}
                                </p>
                              )}
                            </div>
                            <div className="flex items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => applySavedPreset(preset)}
                                className={
                                  "flex-1 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-semibold transition " +
                                  (isSelected
                                    ? "bg-emerald-600 text-white"
                                    : "bg-emerald-100 text-emerald-900 hover:bg-emerald-200")
                                }
                              >
                                {isSelected ? "✓ Đang áp dụng bộ lưu này" : "Áp dụng bộ lưu"}
                              </button>
                              {!preset.builtin && (
                                <button
                                  type="button"
                                  title="Xóa bộ lưu này"
                                  disabled={deletePresetMutation.isPending}
                                  onClick={() => deletePresetMutation.mutate(preset.id)}
                                  className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                                >
                                  Xóa
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-emerald-950">
                      <input
                        type="checkbox"
                        checked={Boolean(options.tiktok?.auto_publish)}
                        onChange={(e) =>
                          setOptions((o) => ({
                            ...o,
                            tiktok: {
                              auto_publish: e.target.checked,
                              mode: o.tiktok?.mode ?? "inbox",
                              privacy_level: o.tiktok?.privacy_level ?? "SELF_ONLY",
                              convert_vertical: o.tiktok?.convert_vertical ?? true,
                            },
                          }))
                        }
                        className="h-4 w-4 rounded border-emerald-400 text-emerald-600 focus:ring-emerald-500"
                      />
                      <span>Tự động chuyển khung dọc 9:16 & đẩy lên TikTok ngay khi làm xong</span>
                    </label>
                  </div>

                  <ExecutionEngineToggle
                    mode={options.execution_mode || "CLOUD_FREE_API"}
                    onChange={(m: ExecutionMode) => {
                      localStorage.setItem("vietdub_execution_mode", m);
                      setOptions((o) => ({ ...o, execution_mode: m }));
                    }}
                  />

                  <div className="flex flex-col gap-1.5 rounded-xl border border-primary/20 bg-primary-soft/40 px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between">
                    <span>
                      💡 Chỉ muốn tải video hoặc âm thanh về máy, không cần dịch bằng AI?
                    </span>
                    <Link to="/downloader" className="shrink-0 whitespace-nowrap font-semibold text-primary underline">
                      👉 Mở công cụ tải video
                    </Link>
                  </div>

                  <h2 className="text-lg font-semibold">Chọn nguồn video</h2>

                  <div className="grid gap-2 sm:grid-cols-2">
                    {(["upload", "download"] as SourceMode[]).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        className={
                          "rounded-lg border px-4 py-3 text-left transition " +
                          (sourceMode === mode
                            ? "border-primary bg-primary-soft"
                            : "border-line bg-white hover:border-primary/40")
                        }
                        onClick={() => {
                          if (sourceMode === mode) return;
                          setSourceMode(mode);
                          setMaxStepReached(0);
                        }}
                      >
                        <span className="font-semibold">
                          {mode === "upload" ? "Tải tệp lên" : "Tải từ đường dẫn"}
                        </span>
                        <p className="mt-1 text-xs text-ink-soft">
                          {mode === "upload"
                            ? "Chọn video hoặc âm thanh có sẵn trên máy."
                            : "Hỗ trợ YouTube, Douyin và các nguồn tương thích với yt-dlp."}
                        </p>
                      </button>
                    ))}
                  </div>

                  {sourceMode === "upload" && (
                    <div className="space-y-2.5">
                      {reusedUploadSource && !file && (
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-3.5 py-2.5 text-xs text-emerald-900">
                          <span>
                            ✓ Đang dùng lại tệp gốc từ lịch sử:{" "}
                            <strong>{reusedUploadSource.filename}</strong> (không cần tải lên lại).
                          </span>
                          <button
                            type="button"
                            onClick={() => setReusedUploadSource(null)}
                            className="font-semibold text-emerald-800 underline hover:text-emerald-950"
                          >
                            Đổi tệp khác
                          </button>
                        </div>
                      )}
                      <div>
                        <label className="label">
                          {reusedUploadSource && !file
                            ? "Hoặc chọn tệp mới để thay thế (tùy chọn)"
                            : "Tệp video hoặc âm thanh (tối đa 500 MB)"}
                        </label>
                        <input
                          type="file"
                          accept=".mp4,.mkv,.mov,.wav,.mp3,.m4a"
                          className="input"
                          onChange={(e) => {
                            const picked = e.target.files?.[0] ?? null;
                            setFile(picked);
                            if (picked) setReusedUploadSource(null);
                            setMaxStepReached(0);
                          }}
                        />
                        {file && (
                          <p className="mt-2 text-sm text-ink-soft">
                            {file.name} · {(file.size / 1024 / 1024).toFixed(1)} MB
                          </p>
                        )}
                      </div>
                    </div>
                  )}

                  {sourceMode === "download" && (
                    <div className="space-y-4">
                      <div>
                        <label className="label">Đường dẫn video</label>
                        <div className="flex flex-col gap-2 sm:flex-row">
                          <input
                            type="url"
                            className="input"
                            value={videoUrl}
                            placeholder="https://www.youtube.com/watch?v=..."
                            onChange={(e) => {
                              setVideoUrl(e.target.value);
                              setVideoMetadata(null);
                              setMaxStepReached(0);
                            }}
                          />
                          <button
                            type="button"
                            className="btn-ghost justify-center sm:w-36"
                            disabled={analyzeSource.isPending}
                            onClick={() => analyzeSource.mutate()}
                          >
                            {analyzeSource.isPending && <Spinner />}
                            {analyzeSource.isPending ? "Đang đọc..." : "Phân tích"}
                          </button>
                        </div>
                        <p className="mt-1 text-xs text-ink-soft">
                          Video tải về được lưu tạm trong thư mục tác vụ và tự xóa sau khi xử lý.
                        </p>
                      </div>

                      {analyzeSource.isError && (
                        <p className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">
                          {analyzeSource.error instanceof Error
                            ? analyzeSource.error.message
                            : "Không phân tích được đường dẫn video."}
                        </p>
                      )}

                      {videoMetadata && (
                        <div className="grid gap-4 rounded-lg border border-line bg-cream p-4 sm:grid-cols-[160px_1fr]">
                          {videoMetadata.thumbnail ? (
                            <img
                              src={videoMetadata.thumbnail}
                              alt=""
                              className="aspect-video w-full rounded-md object-cover"
                            />
                          ) : (
                            <div className="aspect-video rounded-md bg-cream-dark" />
                          )}
                          <div className="min-w-0 space-y-3">
                            <div>
                              <p className="break-words font-semibold">{videoMetadata.title}</p>
                              <p className="text-xs text-ink-soft">
                                {[videoMetadata.uploader, videoMetadata.source, formatDuration(videoMetadata.duration)]
                                  .filter(Boolean)
                                  .join(" · ")}
                              </p>
                            </div>
                            <div>
                              <label className="label">Chất lượng tải</label>
                              <select
                                className="input"
                                value={selectedQuality}
                                onChange={(e) => setSelectedQuality(e.target.value)}
                              >
                                {videoMetadata.qualities.map((q) => (
                                  <option key={q.id} value={q.id}>
                                    {q.label}
                                  </option>
                                ))}
                              </select>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <label className="label">Thời lượng xử lý thử</label>
                      <select
                        className="input"
                        value={String(options.source.trim_seconds)}
                        onChange={(e) =>
                          patch({
                            source: {
                              ...options.source,
                              trim_seconds:
                                e.target.value === "null" ? null : Number(e.target.value),
                            },
                          })
                        }
                      >
                        {TRIM_CHOICES.map((t) => (
                          <option key={String(t.value)} value={String(t.value)}>
                            {t.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="label">Ngôn ngữ nguồn</label>
                      <select
                        className="input"
                        value={options.source.source_language ?? "auto"}
                        onChange={(e) =>
                          patch({
                            source: {
                              ...options.source,
                              source_language: e.target.value === "auto" ? null : e.target.value,
                            },
                          })
                        }
                      >
                        <option value="auto">Tự phát hiện (khuyên dùng)</option>
                        {languages?.sources.map((l) => (
                          <option key={l} value={l}>
                            {languageName(l)}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>
              )}

              {step === 1 && (
                <div className="space-y-5">
                  <h2 className="text-lg font-semibold">Giọng đọc và cách diễn đạt</h2>
                  <label className="flex items-center gap-3">
                    <input
                      type="checkbox"
                      className="h-5 w-5 accent-primary"
                      checked={options.dubbing.enabled}
                      onChange={(e) =>
                        patch({ dubbing: { ...options.dubbing, enabled: e.target.checked } })
                      }
                    />
                    <span>Lồng tiếng tự động sau khi tạo phụ đề</span>
                  </label>

                  {options.dubbing.enabled && (
                    <>
                      <div>
                        <label className="label">Ngôn ngữ lồng tiếng</label>
                        <select
                          className="input"
                          value={options.dubbing.target_language}
                          onChange={(e) =>
                            patch({
                              dubbing: {
                                ...options.dubbing,
                                target_language: e.target.value,
                                voice: null,
                              },
                            })
                          }
                        >
                          {languages?.targets.map((l) => (
                            <option key={l} value={l}>
                              {languageName(l)}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="label">Kiểu giọng đọc</label>
                        <div className="flex gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              patch({ dubbing: { ...options.dubbing, custom_voice_id: null } })
                            }
                            className={
                              "rounded-lg border px-3 py-2 text-sm transition " +
                              (!usingClonedVoice
                                ? "border-primary bg-primary-soft"
                                : "border-line bg-white hover:border-primary/40")
                            }
                          >
                            Giọng có sẵn
                          </button>
                          <button
                            type="button"
                            disabled={customVoices.length === 0}
                            onClick={() =>
                              patch({
                                dubbing: {
                                  ...options.dubbing,
                                  custom_voice_id: customVoices[0]?.id ?? null,
                                },
                              })
                            }
                            className={
                              "rounded-lg border px-3 py-2 text-sm transition disabled:cursor-not-allowed disabled:opacity-40 " +
                              (usingClonedVoice
                                ? "border-primary bg-primary-soft"
                                : "border-line bg-white hover:border-primary/40")
                            }
                          >
                            Giọng đã tạo
                          </button>
                        </div>
                        {customVoices.length === 0 && (
                          <p className="mt-1 text-xs text-ink-soft">
                            Chưa có giọng nào được tạo. Hãy tạo giọng tại{" "}
                            <Link to="/voices" className="underline">
                              Giọng của tôi
                            </Link>
                            .
                          </p>
                        )}
                      </div>

                      {usingClonedVoice ? (
                        <div>
                          <label className="label">Chọn giọng đã tạo</label>
                          <select
                            className="input"
                            value={options.dubbing.custom_voice_id ?? ""}
                            onChange={(e) =>
                              patch({
                                dubbing: { ...options.dubbing, custom_voice_id: e.target.value },
                              })
                            }
                          >
                            {customVoices.map((v) => (
                              <option key={v.id} value={v.id}>
                                {v.name}
                              </option>
                            ))}
                          </select>
                          <p className="mt-1 text-xs text-ink-soft">
                            Giọng đã tạo áp dụng cho toàn bộ video (chưa hỗ trợ gán riêng theo
                            từng người nói, và bỏ qua tốc độ nói/cao độ bên dưới).
                          </p>
                        </div>
                      ) : (
                        <>
                          <div>
                            <label className="label">Giọng đọc</label>
                            {voicesLoading && (
                              <p className="flex items-center gap-2 py-2 text-sm text-ink-soft">
                                <Spinner /> Đang tải danh sách giọng...
                              </p>
                            )}
                            <div className="grid max-h-64 gap-2 overflow-y-auto sm:grid-cols-2">
                              {voices.map((v) => (
                                <button
                                  key={v.id}
                                  onClick={() =>
                                    patch({ dubbing: { ...options.dubbing, voice: v.id } })
                                  }
                                  className={
                                    "rounded-lg border px-3 py-2 text-left text-sm transition " +
                                    ((options.dubbing.voice ?? voices[0]?.id) === v.id
                                      ? "border-primary bg-primary-soft"
                                      : "border-line bg-white hover:border-primary/40")
                                  }
                                >
                                  <span className="font-medium">
                                    {v.recommended && "★ "}
                                    {v.label}
                                  </span>
                                  <p className="text-xs text-ink-soft">{v.style}</p>
                                </button>
                              ))}
                            </div>
                            <p className="mt-1 text-xs text-ink-soft">
                              ★ = giọng phù hợp với ngôn ngữ. Video có nhiều người nói sẽ được tự
                              động gán thêm các giọng khác nhau.
                            </p>
                          </div>

                          <div className="grid gap-4 sm:grid-cols-2">
                            <div>
                              <label className="label">
                                Tốc độ nói: {options.dubbing.rate_percent > 0 ? "+" : ""}
                                {options.dubbing.rate_percent}%
                              </label>
                              <input
                                type="range"
                                min={-50}
                                max={50}
                                value={options.dubbing.rate_percent}
                                className="w-full accent-primary"
                                onChange={(e) =>
                                  patch({
                                    dubbing: {
                                      ...options.dubbing,
                                      rate_percent: Number(e.target.value),
                                    },
                                  })
                                }
                              />
                            </div>
                            <div>
                              <label className="label">
                                Cao độ: {options.dubbing.pitch_hz > 0 ? "+" : ""}
                                {options.dubbing.pitch_hz}Hz
                              </label>
                              <input
                                type="range"
                                min={-20}
                                max={20}
                                value={options.dubbing.pitch_hz}
                                className="w-full accent-primary"
                                onChange={(e) =>
                                  patch({
                                    dubbing: {
                                      ...options.dubbing,
                                      pitch_hz: Number(e.target.value),
                                    },
                                  })
                                }
                              />
                            </div>
                          </div>

                          <div className="flex items-center gap-3">
                            <button
                              className="btn-ghost"
                              onClick={() => previewVoice.mutate()}
                              disabled={previewVoice.isPending}
                            >
                              {previewVoice.isPending && <Spinner />}
                              {previewVoice.isPending ? "Đang tạo mẫu..." : "▶ Nghe thử giọng này"}
                            </button>
                            {sampleUrl && <audio ref={audioRef} controls src={sampleUrl} />}
                          </div>
                          {previewVoice.isError && (
                            <p className="text-sm text-red-600">
                              Không tạo được mẫu giọng (cần internet).
                            </p>
                          )}
                        </>
                      )}
                    </>
                  )}
                </div>
              )}

              {step === 2 && (
                <div className="space-y-5">
                  <h2 className="text-lg font-semibold">Ngữ cảnh dịch</h2>
                  <p className="rounded-lg bg-cream px-4 py-2 text-sm text-ink-soft">
                    {options.dubbing.enabled ? (
                      <>
                        Đang dịch và lồng tiếng sang{" "}
                        <strong>{languageName(options.dubbing.target_language)}</strong> — đổi
                        ngôn ngữ ở{" "}
                        <button
                          type="button"
                          className="underline"
                          onClick={() => setStep(1)}
                        >
                          Bước 2 · Giọng đọc
                        </button>
                        .
                      </>
                    ) : (
                      <>
                        Tính năng lồng tiếng đang <strong>tắt</strong> ở Bước 2 nên bản dịch sẽ
                        không được tạo.
                      </>
                    )}
                  </p>
                  <div>
                    <label className="label">Cách trình bày phụ đề dịch</label>
                    <div className="flex flex-wrap gap-2">
                      {TRANSLATE_PRESETS.map((p, i) => (
                        <button
                          key={p.label}
                          onClick={() => {
                            setPresetIndex(i);
                            patch({
                              translation: {
                                ...options.translation,
                                max_chars_per_line: p.maxChars,
                                max_lines: p.maxLines,
                              },
                            });
                          }}
                          className={presetIndex === i ? "btn-primary" : "btn-ghost"}
                        >
                          {p.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="flex items-center justify-between">
                      <label className="label">
                        Chủ đề và lĩnh vực (đã chọn{" "}
                        {(options.translation.pronunciation_domains || ["it"]).length} /{" "}
                        {PRONUNCIATION_DOMAIN_CHOICES.length})
                      </label>
                      <div className="flex items-center gap-2 text-xs">
                        <button
                          type="button"
                          className="text-primary hover:underline font-medium"
                          onClick={() =>
                            patch({
                              translation: {
                                ...options.translation,
                                pronunciation_domains: PRONUNCIATION_DOMAIN_CHOICES.map((d) => d.id),
                              },
                            })
                          }
                        >
                          Chọn tất cả
                        </button>
                        <span className="text-line">|</span>
                        <button
                          type="button"
                          className="text-ink-soft hover:underline"
                          onClick={() =>
                            patch({
                              translation: {
                                ...options.translation,
                                pronunciation_domains: ["it"],
                              },
                            })
                          }
                        >
                          Mặc định (công nghệ thông tin)
                        </button>
                      </div>
                    </div>

                    <div className="space-y-3 pt-1">
                      {Array.from(
                        new Set(PRONUNCIATION_DOMAIN_CHOICES.map((d) => d.category))
                      ).map((category) => (
                        <div key={category} className="rounded-lg border border-line/60 bg-cream/30 p-2.5">
                          <p className="mb-2 text-xs font-semibold text-ink-soft uppercase tracking-wider">
                            {category}
                          </p>
                          <div className="flex flex-wrap gap-2">
                            {PRONUNCIATION_DOMAIN_CHOICES.filter((d) => d.category === category).map(
                              (dom) => {
                                const selected = (
                                  options.translation.pronunciation_domains || ["it"]
                                ).includes(dom.id);
                                return (
                                  <button
                                    key={dom.id}
                                    type="button"
                                    onClick={() => {
                                      const current =
                                        options.translation.pronunciation_domains || ["it"];
                                      const next = selected
                                        ? current.filter((id) => id !== dom.id)
                                        : [...current, dom.id];
                                      patch({
                                        translation: {
                                          ...options.translation,
                                          pronunciation_domains: next.length > 0 ? next : ["it"],
                                        },
                                      });
                                    }}
                                    className={
                                      "flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition " +
                                      (selected
                                        ? "border-primary bg-primary text-white shadow-sm"
                                        : "border-line bg-white text-ink hover:border-primary/50")
                                    }
                                  >
                                    <span>{dom.icon}</span>
                                    <span>{dom.label}</span>
                                  </button>
                                );
                              }
                            )}
                          </div>
                        </div>
                      ))}
                    </div>

                    <p className="mt-2 text-xs text-ink-soft">
                      💡 <strong>Tự động:</strong> Chọn chủ đề có trong video để hệ thống ưu tiên
                      cách đọc tiếng Việt phù hợp, không cần nhập từng từ.
                    </p>
                  </div>
                </div>
              )}


              {step === 3 && (
                <div className="space-y-6">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <h2 className="text-lg font-semibold">Studio phụ đề & Hiệu ứng động</h2>
                      <p className="text-xs text-ink-soft">
                        Chọn hiệu ứng viral cho TikTok/Shorts/YouTube và căn chỉnh trực tiếp trên khung hình 16:9 hoặc 9:16.
                      </p>
                    </div>
                    <label className="inline-flex cursor-pointer items-center gap-2.5 rounded-xl border border-line bg-slate-50 px-3.5 py-2 text-sm font-medium text-ink">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-primary"
                        checked={options.subtitle.burn_in}
                        onChange={(e) =>
                          patch({ subtitle: { ...options.subtitle, burn_in: e.target.checked } })
                        }
                      />
                      <span>Gắn phụ đề cứng vào video</span>
                    </label>
                  </div>

                  {/* Interactive Animated Subtitle Playground */}
                  <SubtitlePlayground
                    style={options.subtitle.style}
                    burnIn={options.subtitle.burn_in}
                    onEnableBurnIn={() =>
                      patch({ subtitle: { ...options.subtitle, burn_in: true } })
                    }
                    onChange={(stylePatch) =>
                      patch({
                        subtitle: {
                          ...options.subtitle,
                          style: { ...options.subtitle.style, ...stylePatch },
                        },
                      })
                    }
                  />

                  {/* Typography & Color Fine-Tuning */}
                  <div className="rounded-xl border border-line bg-slate-50/50 p-4">
                    <p className="mb-3 text-xs font-bold uppercase tracking-wide text-ink-soft">
                      Tinh chỉnh kiểu chữ & Màu cơ bản
                    </p>
                    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                      <div>
                        <label className="label">Phông chữ</label>
                        <select
                          className="input"
                          value={options.subtitle.style.font}
                          onChange={(e) =>
                            patch({
                              subtitle: {
                                ...options.subtitle,
                                style: { ...options.subtitle.style, font: e.target.value },
                              },
                            })
                          }
                        >
                          {FONT_CHOICES.map((f) => (
                            <option key={f}>{f}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="label">Cỡ chữ: {options.subtitle.style.font_size}px</label>
                        <input
                          type="range"
                          min={24}
                          max={96}
                          value={options.subtitle.style.font_size}
                          className="mt-2 w-full accent-primary"
                          onChange={(e) =>
                            patch({
                              subtitle: {
                                ...options.subtitle,
                                style: {
                                  ...options.subtitle.style,
                                  font_size: Number(e.target.value),
                                },
                              },
                            })
                          }
                        />
                      </div>
                      <div>
                        <label className="label">Màu chữ chính</label>
                        <input
                          type="color"
                          className="h-10 w-full cursor-pointer rounded-lg border border-line bg-white p-1"
                          value={options.subtitle.style.text_color}
                          onChange={(e) =>
                            patch({
                              subtitle: {
                                ...options.subtitle,
                                style: { ...options.subtitle.style, text_color: e.target.value },
                              },
                            })
                          }
                        />
                      </div>
                      <div>
                        <label className="label">Màu hộp nền</label>
                        <input
                          type="color"
                          className="h-10 w-full cursor-pointer rounded-lg border border-line bg-white p-1"
                          value={options.subtitle.style.background_color}
                          onChange={(e) =>
                            patch({
                              subtitle: {
                                ...options.subtitle,
                                style: {
                                  ...options.subtitle.style,
                                  background_color: e.target.value,
                                },
                              },
                            })
                          }
                        />
                      </div>
                      <label className="flex cursor-pointer items-center gap-3 self-end pb-2 sm:col-span-2">
                        <input
                          type="checkbox"
                          className="h-4 w-4 accent-primary"
                          checked={options.subtitle.style.opaque_box}
                          onChange={(e) =>
                            patch({
                              subtitle: {
                                ...options.subtitle,
                                style: { ...options.subtitle.style, opaque_box: e.target.checked },
                              },
                            })
                          }
                        />
                        <span className="text-sm text-ink">Hộp nền đặc sau chữ (chế độ Cổ điển / Cinema)</span>
                      </label>
                    </div>
                  </div>
                </div>
              )}

              {step === 4 && (
                <div>
                  <div className="grid gap-6 sm:grid-cols-2">
                  <div className="space-y-5">
                    <h2 className="text-lg font-semibold">Phối âm</h2>
                    <div>
                      <label className="label">
                        Âm lượng âm gốc: {Math.round(options.audio.original_volume * 100)}%
                      </label>
                      <input
                        type="range"
                        min={0}
                        max={100}
                        value={Math.round(options.audio.original_volume * 100)}
                        className="w-full accent-primary"
                        onChange={(e) =>
                          patch({
                            audio: {
                              ...options.audio,
                              original_volume: Number(e.target.value) / 100,
                              ducking:
                                Number(e.target.value) === 0 ? false : options.audio.ducking,
                            },
                          })
                        }
                      />
                      <p className="text-xs text-ink-soft">
                        0% = xóa hẳn tiếng gốc · &gt;0% = giữ nhạc nền (kiểu thuyết minh)
                      </p>
                    </div>
                    <div>
                      <label className="label">
                        Âm lượng giọng lồng tiếng: {Math.round(options.audio.dub_volume * 100)}%
                      </label>
                      <input
                        type="range"
                        min={50}
                        max={150}
                        value={Math.round(options.audio.dub_volume * 100)}
                        className="w-full accent-primary"
                        onChange={(e) =>
                          patch({
                            audio: { ...options.audio, dub_volume: Number(e.target.value) / 100 },
                          })
                        }
                      />
                    </div>
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        className="h-5 w-5 accent-primary"
                        disabled={options.audio.original_volume === 0}
                        checked={options.audio.ducking}
                        onChange={(e) =>
                          patch({ audio: { ...options.audio, ducking: e.target.checked } })
                        }
                      />
                      <span>
                        Giảm âm gốc khi có lời thoại{" "}
                        <span className="text-sm text-ink-soft">(tự giảm âm nền khi có lời)</span>
                      </span>
                    </label>
                    <div className="rounded-xl border border-indigo-200 bg-indigo-50/60 p-3.5 space-y-3">
                      <label className="flex cursor-pointer items-start gap-3">
                        <input
                          type="checkbox"
                          className="mt-0.5 h-5 w-5 accent-indigo-600"
                          checked={Boolean(options.audio.preserve_original_music)}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            patch({
                              audio: {
                                ...options.audio,
                                preserve_original_music: checked,
                                original_music_volume: options.audio.original_music_volume ?? 0.95,
                                original_music_ducking: options.audio.original_music_ducking ?? true,
                                original_volume: checked ? 0 : options.audio.original_volume,
                                ducking: checked ? false : options.audio.ducking,
                              },
                            });
                          }}
                        />
                        <span className="text-sm">
                          <strong className="text-indigo-950">
                            🎼 Tách lời gốc bằng AI & giữ nhạc nền gốc của video (UVR MDX-Net)
                          </strong>
                          <span className="mt-0.5 block text-xs text-indigo-900/80">
                            Tự động xóa giọng nói nước ngoài gốc, giữ nguyên nhạc nền & hiệu ứng âm thanh (SFX) của video rồi hạ nhẹ (~4 dB) khi giọng lồng tiếng Việt đọc.
                          </span>
                        </span>
                      </label>
                      {options.audio.preserve_original_music && (
                        <div className="space-y-2.5 border-t border-indigo-200/70 pt-2.5">
                          <div>
                            <label className="label text-indigo-950">
                              Âm lượng nhạc nền gốc:{" "}
                              {Math.round((options.audio.original_music_volume ?? 0.95) * 100)}%
                            </label>
                            <input
                              type="range"
                              min={20}
                              max={120}
                              step={5}
                              value={Math.round(
                                (options.audio.original_music_volume ?? 0.95) * 100
                              )}
                              className="w-full accent-indigo-600"
                              onChange={(e) =>
                                patch({
                                  audio: {
                                    ...options.audio,
                                    original_music_volume: Number(e.target.value) / 100,
                                  },
                                })
                              }
                            />
                            <p className="text-[11px] text-indigo-900/75">
                              Khuyên dùng 90–100% (chỉ hạ nhẹ ~4 dB khi có giọng đọc để giữ trọn không khí & SFX gốc).
                            </p>
                          </div>
                          <label className="flex cursor-pointer items-center gap-2.5 text-xs font-medium text-indigo-950">
                            <input
                              type="checkbox"
                              className="h-4 w-4 accent-indigo-600"
                              checked={options.audio.original_music_ducking ?? true}
                              onChange={(e) =>
                                patch({
                                  audio: {
                                    ...options.audio,
                                    original_music_ducking: e.target.checked,
                                  },
                                })
                              }
                            />
                            <span>
                              Tự giảm nhẹ nhạc nền gốc khi đang đọc lời Việt (Auto-Ducking)
                            </span>
                          </label>
                        </div>
                      )}
                    </div>
                    <label className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50/50 p-3">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-5 w-5 accent-emerald-600"
                        checked={options.audio.broadcast_mastering ?? true}
                        onChange={(e) =>
                          patch({
                            audio: { ...options.audio, broadcast_mastering: e.target.checked },
                          })
                        }
                      />
                      <span className="text-sm">
                        <strong className="text-emerald-900">Chuẩn hóa phát sóng Broadcast (-14 LUFS)</strong>
                        <span className="mt-0.5 block text-xs text-emerald-800/80">
                          Lọc tạp âm trầm 75Hz, nâng EQ giọng ấm/sắc nét và cân bằng âm lượng chuẩn YouTube/TikTok.
                        </span>
                      </span>
                    </label>
                  </div>
                  <div className="space-y-5">
                    <h2 className="text-lg font-semibold">Đầu ra</h2>
                    <div>
                      <label className="label">Định dạng</label>
                      <select
                        className="input"
                        value={options.output.format}
                        onChange={(e) =>
                          patch({
                            output: {
                              ...options.output,
                              format: e.target.value as "mp4" | "mkv",
                            },
                          })
                        }
                      >
                        <option value="mp4">MP4</option>
                        <option value="mkv">MKV</option>
                      </select>
                    </div>
                    <div>
                      <label className="label">Tốc độ dựng (khi gắn phụ đề cứng)</label>
                      <select
                        className="input"
                        value={options.output.quality}
                        onChange={(e) =>
                          patch({
                            output: {
                              ...options.output,
                              quality: e.target.value as "fast" | "balanced" | "high",
                            },
                          })
                        }
                      >
                        {RENDER_QUALITY_CHOICES.map((q) => (
                          <option key={q.value} value={q.value}>
                            {q.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  </div>
                  <BackgroundMusicEditor
                    value={options.background_music ?? defaultOptions().background_music!}
                    file={bgmFile}
                    reusedJobId={fromJobId}
                    onChange={(nextBgm) => patch({ background_music: nextBgm })}
                    onFileChange={setBgmFile}
                  />
                </div>
              )}

              {step === 5 && (
                <div className="space-y-4">
                  <h2 className="text-lg font-semibold">Xem lại cấu hình đã xác nhận</h2>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <ReviewCard title="CHẾ ĐỘ XỬ LÝ">
                      <p className="font-medium flex items-center gap-1.5">
                        {options.execution_mode === "GPU_LOCAL"
                          ? "🖥️ GPU trên máy tính"
                          : "⚡ Dịch vụ đám mây"}
                      </p>
                      <p className="text-xs text-ink-soft">
                        {options.execution_mode === "GPU_LOCAL"
                          ? "Faster-Whisper CUDA · Pyannote · VieNeu-TTS"
                          : "Groq Whisper Large-v3 · Gemini · Edge-TTS"}
                      </p>
                    </ReviewCard>
                    <ReviewCard title="TỆP NGUỒN">

                      <p className="break-all font-medium">
                        {sourceName}
                      </p>
                      <p className="text-xs text-ink-soft">
                        {sourceMode === "download"
                          ? `Tải từ đường dẫn · ${selectedQuality}`
                          : "Tải tệp lên"}{" "}
                        ·{" "}
                        {options.source.source_language
                          ? languageName(options.source.source_language)
                          : "Tự phát hiện"}{" "}
                        →{" "}
                        {options.dubbing.enabled
                          ? languageName(options.dubbing.target_language)
                          : "chỉ tạo phụ đề"}
                        {options.source.trim_seconds
                          ? ` · ${options.source.trim_seconds}s đầu`
                          : " · toàn bộ video"}
                      </p>
                    </ReviewCard>
                    <ReviewCard title="GIỌNG ĐỌC">
                      <p className="font-medium">
                        {options.dubbing.enabled
                          ? (selectedVoice?.label ?? "mặc định")
                          : "(tắt lồng tiếng)"}
                      </p>
                      <p className="text-xs text-ink-soft">
                        Tốc độ {options.dubbing.rate_percent >= 0 ? "+" : ""}
                        {options.dubbing.rate_percent}% · Cao độ{" "}
                        {options.dubbing.pitch_hz >= 0 ? "+" : ""}
                        {options.dubbing.pitch_hz}Hz
                      </p>
                    </ReviewCard>
                    <ReviewCard title="DỊCH">
                      <p className="font-medium">{TRANSLATE_PRESETS[presetIndex].label}</p>
                      <p className="text-xs text-ink-soft">
                        Số thuật ngữ:{" "}
                        {
                          options.translation.glossary
                            .split("\n")
                            .filter((l) => l.includes("=")).length
                        }{" "}
                        mục · Số cách đọc tùy chỉnh:{" "}
                        {
                          options.translation.pronunciation
                            .split("\n")
                            .filter((l) => l.includes("=")).length
                        }{" "}
                        mục
                      </p>
                    </ReviewCard>
                    <ReviewCard title="PHỤ ĐỀ">
                      <p className="font-medium flex flex-wrap items-center gap-2">
                        <span>
                          {options.subtitle.burn_in ? "Gắn phụ đề vào video" : "Xuất tệp phụ đề riêng"}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded-full bg-white px-2 py-0.5 text-[11px] font-semibold text-ink ring-1 ring-line">
                          <span
                            className="h-2 w-2 rounded-full"
                            style={{
                              backgroundColor: options.subtitle.style.highlight_color || "#FACC15",
                            }}
                          />
                          {findAnimationPreset(animationPresets, options.subtitle.style.animation).name}
                        </span>
                      </p>
                      <p className="text-xs text-ink-soft">
                        {options.subtitle.style.font} {options.subtitle.style.font_size}px · vị trí{" "}
                        ({Math.round(options.subtitle.style.position_x)}%,{" "}
                        {Math.round(options.subtitle.style.position_y)}%)
                      </p>
                    </ReviewCard>
                    <ReviewCard title="ÂM THANH VÀ TỆP XUẤT">
                      <p className="font-medium">
                        Gốc {Math.round(options.audio.original_volume * 100)}% / Giọng{" "}
                        {Math.round(options.audio.dub_volume * 100)}%
                        {options.background_music?.enabled &&
                        (bgmFile || options.background_music.stored_name)
                          ? ` · 🎵 Nhạc nền ${Math.round(options.background_music.volume * 100)}%`
                          : ""}
                      </p>
                      <p className="text-xs text-ink-soft">
                        {options.audio.broadcast_mastering ?? true ? "Broadcast -14 LUFS · " : ""}
                        {options.audio.ducking ? "Tự giảm âm nền · " : ""}
                        {options.audio.preserve_original_music &&
                        !(options.background_music?.enabled && (bgmFile || options.background_music.stored_name))
                          ? `Giữ nhạc nền gốc AI (${Math.round((options.audio.original_music_volume ?? 0.95) * 100)}%) · `
                          : ""}
                        {options.background_music?.enabled &&
                        (bgmFile || options.background_music.stored_name)
                          ? `Nhạc: ${bgmFile?.name ?? options.background_music.filename} (${options.background_music.ducking ? "Auto-Ducking" : "Không ducking"}) · `
                          : ""}
                        {options.output.format.toUpperCase()} ·{" "}
                        {RENDER_QUALITY_CHOICES.find(
                          (quality) => quality.value === options.output.quality
                        )?.label ?? options.output.quality}
                      </p>
                    </ReviewCard>
                  </div>

                  {/* Lưu cấu hình hiện tại thành bộ lưu mới dùng lại về sau */}
                  <div className="rounded-xl border border-indigo-200/80 bg-indigo-50/50 p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-indigo-950">
                        💾 Muốn dùng lại cấu hình này cho các video sau?
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setSavePresetOpen((v) => !v);
                          setSavePresetNotice(null);
                        }}
                        className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-indigo-800 shadow-xs ring-1 ring-indigo-200 hover:bg-indigo-50"
                      >
                        {savePresetOpen ? "Đóng" : "+ Lưu thành bộ lưu mới"}
                      </button>
                    </div>
                    {savePresetNotice && (
                      <p className="mt-2 text-xs font-semibold text-emerald-700">
                        ✓ {savePresetNotice}
                      </p>
                    )}
                    {savePresetOpen && (
                      <div className="mt-3 space-y-2.5">
                        <input
                          type="text"
                          className="input"
                          placeholder="Tên bộ lưu (vd. Bộ lưu Review Công nghệ HTX)"
                          value={newPresetName}
                          onChange={(e) => setNewPresetName(e.target.value)}
                        />
                        <input
                          type="text"
                          className="input"
                          placeholder="Mô tả ngắn (tùy chọn)"
                          value={newPresetDesc}
                          onChange={(e) => setNewPresetDesc(e.target.value)}
                        />
                        <button
                          type="button"
                          disabled={!newPresetName.trim() || savePresetMutation.isPending}
                          onClick={() => savePresetMutation.mutate()}
                          className="btn-primary w-full justify-center py-2 text-xs sm:w-auto"
                        >
                          {savePresetMutation.isPending ? "Đang lưu..." : "💾 Lưu bộ cấu hình"}
                        </button>
                      </div>
                    )}
                  </div>

                  {!sourceValid && (
                    <p className="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-800">
                      Chưa có nguồn hợp lệ. Hãy quay lại Bước 1 để chọn tệp hoặc kiểm tra đường dẫn.
                    </p>
                  )}
                  {createJob.isError && (
                    <p className="text-sm text-red-600">
                      {createJob.error instanceof Error
                        ? createJob.error.message
                        : "Không tạo được tác vụ."}
                    </p>
                  )}
                  <button
                    className="btn-primary w-full justify-center py-3 text-lg"
                    disabled={!sourceValid || createJob.isPending}
                    onClick={() => createJob.mutate()}
                  >
                    {createJob.isPending && <Spinner className="h-5 w-5" />}
                    {createJob.isPending
                      ? sourceMode === "download"
                        ? "Đang tạo tác vụ tải video..."
                        : "Đang tạo tác vụ và tải tệp lên..."
                      : "🚀 Tạo và khởi chạy"}
                  </button>
                </div>
              )}
            </div>

            {/* Prev/next: sticky thumb-bar on mobile right above Bottom Nav */}
            <div className="sticky bottom-[4.4rem] z-20 mt-4 flex items-center justify-between gap-2.5 rounded-2xl border border-line/90 bg-white/95 p-2.5 shadow-lg backdrop-blur-md md:static md:mt-4 md:border-0 md:bg-transparent md:p-0 md:shadow-none md:backdrop-blur-none">
              <button
                className="btn-ghost flex-1 whitespace-nowrap px-4 md:flex-none"
                disabled={step === 0}
                onClick={() => {
                  setStep((s) => Math.max(0, s - 1));
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
              >
                ← Quay lại
              </button>
              {step < STEPS.length - 1 && (
                <button
                  className="btn-primary flex-1 whitespace-nowrap px-4 md:flex-none"
                  disabled={!canAdvanceFromStep(step)}
                  title={
                    canAdvanceFromStep(step)
                      ? undefined
                      : "Vui lòng chọn tệp video trước khi tiếp tục."
                  }
                  onClick={() => {
                    setMaxStepReached((m) => Math.max(m, step + 1));
                    setStep((s) => s + 1);
                    window.scrollTo({ top: 0, behavior: "smooth" });
                  }}
                >
                  Tiếp tục →
                </button>
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}

function ReviewCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-line bg-cream p-4">
      <p className="mb-1 text-xs font-bold tracking-wide text-ink-soft">{title}</p>
      {children}
    </div>
  );
}
