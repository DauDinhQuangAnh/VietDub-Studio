import ExecutionEngineToggle, { type ExecutionMode } from "../../components/ExecutionModeToggle";

import Spinner from "../../components/Spinner";

import { languageName, TRIM_CHOICES } from "../../lib/job_options";

import { SourceMode, formatDuration } from "./options";
import type { CreationState } from "./useCreation";

export default function SourceStep({
  state,
}: {
  state: Pick<
    CreationState,
    | "activePresetId"
    | "analyzeSource"
    | "applySavedPreset"
    | "createJob"
    | "deletePresetMutation"
    | "file"
    | "languages"
    | "options"
    | "patch"
    | "reusedUploadSource"
    | "savedPresets"
    | "selectedQuality"
    | "setFile"
    | "setMaxStepReached"
    | "setOptions"
    | "setReusedUploadSource"
    | "setSelectedQuality"
    | "setSourceMode"
    | "setVideoMetadata"
    | "setVideoUrl"
    | "sourceMode"
    | "sourceValid"
    | "videoMetadata"
    | "videoUrl"
  >;
}) {
  const {
    activePresetId,
    analyzeSource,
    applySavedPreset,
    createJob,
    deletePresetMutation,
    file,
    languages,
    options,
    patch,
    reusedUploadSource,
    savedPresets,
    selectedQuality,
    setFile,
    setMaxStepReached,
    setOptions,
    setReusedUploadSource,
    setSelectedQuality,
    setSourceMode,
    setVideoMetadata,
    setVideoUrl,
    sourceMode,
    sourceValid,
    videoMetadata,
    videoUrl,
  } = state;
  return (
    <div className="space-y-5">
      {/* Bộ lưu cấu hình (Saved Presets) — đồng bộ PC & Mobile */}
      <div className="space-y-3 rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4 dark:border-emerald-500/30 dark:bg-emerald-500/10">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-sm font-bold text-emerald-950 dark:text-emerald-200">
              📦 Bộ lưu cấu hình sẵn (áp dụng 1 chạm)
            </p>
            <p className="mt-0.5 text-xs text-emerald-900/80 dark:text-emerald-300/80">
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
                    ? "border-emerald-600 bg-surface shadow-sm ring-2 ring-emerald-500/20 dark:border-emerald-400"
                    : "border-emerald-200/80 bg-surface/85 hover:border-emerald-400 hover:bg-surface dark:border-emerald-500/25")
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
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300"
                          : "bg-cream-soft text-ink-soft")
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
                        : "bg-emerald-100 text-emerald-900 hover:bg-emerald-200 dark:bg-emerald-500/20 dark:text-emerald-200 dark:hover:bg-emerald-500/30")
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
                      className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 dark:border-rose-500/35 dark:bg-rose-500/15 dark:text-rose-300 dark:hover:bg-rose-500/25"
                    >
                      Xóa
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-emerald-950 dark:text-emerald-200">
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
          <span>Gửi vào hộp thư TikTok khi hoàn tất. Chỉ chuyển khung dọc với video ngang.</span>
        </label>
      </div>

      <ExecutionEngineToggle
        mode={options.execution_mode || "CLOUD_FREE_API"}
        onChange={(m: ExecutionMode) => {
          localStorage.setItem("vietdub_execution_mode", m);
          setOptions((o) => ({ ...o, execution_mode: m }));
        }}
      />

      <h2 className="text-lg font-semibold">Chọn nguồn video</h2>

      <div className="grid gap-2 sm:grid-cols-2">
        {(["upload", "download"] as SourceMode[]).map((mode) => {
          const selected = sourceMode === mode;
          return (
            <button
              key={mode}
              type="button"
              aria-pressed={selected}
              className={
                "group flex min-h-24 w-full items-start gap-3 rounded-2xl border-2 p-4 text-left transition-all duration-200 focus-visible:ring-4 focus-visible:ring-primary/20 " +
                (selected
                  ? "border-primary bg-primary-soft shadow-md ring-2 ring-primary/15"
                  : "border-line bg-surface hover:border-primary/50 hover:bg-cream-soft hover:shadow-sm")
              }
              onClick={() => {
                if (selected) return;
                setSourceMode(mode);
                setMaxStepReached(0);
              }}
            >
              <span
                className={
                  "flex h-11 w-11 shrink-0 items-center justify-center rounded-xl transition-colors " +
                  (selected
                    ? "bg-primary text-white shadow-sm"
                    : "bg-cream-soft text-ink-soft group-hover:bg-primary-soft group-hover:text-primary")
                }
                aria-hidden="true"
              >
                {mode === "upload" ? (
                  <svg
                    className="h-5 w-5"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M12 16V4m0 0L7 9m5-5 5 5M5 14v4a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-4"
                    />
                  </svg>
                ) : (
                  <svg
                    className="h-5 w-5"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="m10 13.5 4-4m-6.5 6.5-1 1a4 4 0 0 1-5.7-5.7l4-4a4 4 0 0 1 5.7 0m3 3a4 4 0 0 1 5.7 0 4 4 0 0 1 0 5.7l-4 4a4 4 0 0 1-5.7 0"
                    />
                  </svg>
                )}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center justify-between gap-2">
                  <span className="font-bold text-ink">
                    {mode === "upload" ? "Tải tệp lên" : "Tải từ đường dẫn"}
                  </span>
                  <span
                    className={
                      "inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border transition-colors " +
                      (selected
                        ? "border-primary bg-primary text-white"
                        : "border-line bg-surface text-transparent group-hover:border-primary/50")
                    }
                    aria-hidden="true"
                  >
                    <svg
                      className="h-3.5 w-3.5"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="3"
                    >
                      <path strokeLinecap="round" strokeLinejoin="round" d="m5 12 4 4L19 6" />
                    </svg>
                  </span>
                </span>
                <span className="mt-1 block text-xs leading-relaxed text-ink-soft">
                  {mode === "upload"
                    ? "Chọn video hoặc âm thanh có sẵn trên máy."
                    : "Dán liên kết video cần lồng tiếng."}
                </span>
                <span
                  className={
                    "mt-2 inline-flex rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide transition-colors " +
                    (selected
                      ? "bg-primary/10 text-primary"
                      : "bg-cream-soft text-ink-soft group-hover:text-primary")
                  }
                >
                  {selected ? "Đang chọn" : mode === "upload" ? "Từ thiết bị" : "Từ liên kết"}
                </span>
              </span>
            </button>
          );
        })}
      </div>

      {sourceMode === "upload" && (
        <div className="space-y-2.5">
          {reusedUploadSource && !file && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-3.5 py-2.5 text-xs text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200">
              <span>
                ✓ Đang dùng lại tệp gốc từ lịch sử: <strong>{reusedUploadSource.filename}</strong>{" "}
                (không cần tải lên lại).
              </span>
              <button
                type="button"
                onClick={() => setReusedUploadSource(null)}
                className="font-semibold text-emerald-800 underline hover:text-emerald-950 dark:text-emerald-300 dark:hover:text-emerald-100"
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
            <p className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-rose-500/15 dark:text-rose-200">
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
                    {[
                      videoMetadata.uploader,
                      videoMetadata.source,
                      formatDuration(videoMetadata.duration),
                    ]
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
                  trim_seconds: e.target.value === "null" ? null : Number(e.target.value),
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
  );
}
