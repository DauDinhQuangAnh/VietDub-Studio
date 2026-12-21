import Spinner from "../../components/Spinner";

import { HTX_CLEAR, pitchLabel, languageName, RENDER_QUALITY_CHOICES } from "../../lib/job_options";

import type { CreationState } from "./useCreation";

export default function ReviewStep({
  state,
}: {
  state: Pick<
    CreationState,
    | "bgmFile"
    | "canSubmit"
    | "createJob"
    | "newPresetDesc"
    | "newPresetName"
    | "options"
    | "savePresetMutation"
    | "savePresetNotice"
    | "savePresetOpen"
    | "selectedQuality"
    | "selectedVoice"
    | "setNewPresetDesc"
    | "setNewPresetName"
    | "setSavePresetNotice"
    | "setSavePresetOpen"
    | "sourceMode"
    | "sourceName"
    | "sourceValid"
  >;
}) {
  const {
    bgmFile,
    canSubmit,
    createJob,
    newPresetDesc,
    newPresetName,
    options,
    savePresetMutation,
    savePresetNotice,
    savePresetOpen,
    selectedQuality,
    selectedVoice,
    setNewPresetDesc,
    setNewPresetName,
    setSavePresetNotice,
    setSavePresetOpen,
    sourceMode,
    sourceName,
    sourceValid,
  } = state;
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Xem lại cấu hình đã xác nhận</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <ReviewCard title="CHẾ ĐỘ XỬ LÝ">
          <p className="font-medium flex items-center gap-1.5">
            {options.execution_mode === "GPU_LOCAL" ? "🖥️ GPU trên máy tính" : "⚡ Dịch vụ đám mây"}
          </p>
          <p className="text-xs text-ink-soft">
            {options.execution_mode === "GPU_LOCAL"
              ? "Faster-Whisper CUDA · Pyannote · Edge-TTS"
              : "Groq Whisper Large-v3 · Gemini · Edge-TTS"}
          </p>
        </ReviewCard>
        <ReviewCard title="TỆP NGUỒN">
          <p className="break-all font-medium">{sourceName}</p>
          <p className="text-xs text-ink-soft">
            {sourceMode === "download" ? `Tải từ đường dẫn · ${selectedQuality}` : "Tải tệp lên"} ·{" "}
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
            {options.dubbing.enabled ? (selectedVoice?.label ?? "mặc định") : "(tắt lồng tiếng)"}
          </p>
          <p className="text-xs text-ink-soft">
            Tốc độ {options.dubbing.rate_percent >= 0 ? "+" : ""}
            {options.dubbing.rate_percent}% · Cao độ {pitchLabel(options.dubbing.voice, options.dubbing.pitch_hz)}
            {options.dubbing.voice !== HTX_CLEAR && options.dubbing.prefer_quality && !options.dubbing.voice?.startsWith("gemini:") &&
              " · Ưu tiên Gemini khi Edge lỗi trên video dài"}
          </p>
        </ReviewCard>
        <ReviewCard title="PHỤ ĐỀ & KHUNG HÌNH">
          <p className="font-medium">
            {options.subtitle.burn_in
              ? "Có — Gắn phụ đề Cổ điển (khổ dọc 9:16)"
              : "Không — Chỉ xuất phụ đề rời (khổ dọc 9:16)"}
          </p>
          <p className="text-xs text-ink-soft">
            {options.subtitle.burn_in
              ? "Be Vietnam Pro đậm · trải rộng 94% · đặt ngay sát dưới video"
              : "Video khổ dọc 9:16 sạch chữ, kèm tệp .srt/.vtt/.ass"}
          </p>
        </ReviewCard>
        <ReviewCard title="ÂM THANH VÀ TỆP XUẤT">
          <p className="font-medium">
            Gốc {Math.round(options.audio.original_volume * 100)}% / Giọng{" "}
            {Math.round(options.audio.dub_volume * 100)}%
            {options.background_music?.enabled && (bgmFile || options.background_music.stored_name)
              ? ` · 🎵 Nhạc nền ${Math.round(options.background_music.volume * 100)}%`
              : ""}
          </p>
          <p className="text-xs text-ink-soft">
            {(options.audio.broadcast_mastering ?? true) ? "Broadcast -14 LUFS · " : ""}
            {options.audio.ducking ? "Tự giảm âm nền · " : ""}
            {options.audio.preserve_original_music &&
            !(
              options.background_music?.enabled &&
              (bgmFile || options.background_music.stored_name)
            )
              ? `Giữ nhạc nền gốc AI (${Math.round((options.audio.original_music_volume ?? 0.95) * 100)}%) · `
              : ""}
            {options.background_music?.enabled && (bgmFile || options.background_music.stored_name)
              ? `Nhạc: ${bgmFile?.name ?? options.background_music.filename} (${options.background_music.ducking ? "Auto-Ducking" : "Không ducking"}) · `
              : ""}
            {options.output.format.toUpperCase()} ·{" "}
            {RENDER_QUALITY_CHOICES.find((quality) => quality.value === options.output.quality)
              ?.label ?? options.output.quality}
          </p>
        </ReviewCard>
      </div>

      {/* Lưu cấu hình hiện tại thành bộ lưu mới dùng lại về sau */}
      <div className="rounded-xl border border-indigo-200/80 bg-indigo-50/50 p-3.5 dark:border-indigo-500/30 dark:bg-indigo-500/10">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-semibold text-indigo-950 dark:text-indigo-200">
            💾 Muốn dùng lại cấu hình này cho các video sau?
          </span>
          <button
            type="button"
            onClick={() => {
              setSavePresetOpen((v) => !v);
              setSavePresetNotice(null);
            }}
            className="rounded-lg bg-surface px-3 py-1.5 text-xs font-semibold text-indigo-800 shadow-xs ring-1 ring-indigo-200 hover:bg-indigo-50 dark:text-indigo-200 dark:ring-indigo-500/35 dark:hover:bg-indigo-500/20"
          >
            {savePresetOpen ? "Đóng" : "+ Lưu thành bộ lưu mới"}
          </button>
        </div>
        {savePresetNotice && (
          <p className="mt-2 text-xs font-semibold text-emerald-700 dark:text-emerald-400">✓ {savePresetNotice}</p>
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
        <p className="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-500/15 dark:text-amber-200">
          Chưa có nguồn hợp lệ. Hãy quay lại Bước 1 để chọn tệp hoặc kiểm tra đường dẫn.
        </p>
      )}
      {createJob.isError && (
        <p className="text-sm text-red-600 dark:text-rose-400">
          {createJob.error instanceof Error ? createJob.error.message : "Không tạo được tác vụ."}
        </p>
      )}
      <button
        className="btn-primary w-full justify-center py-3 text-lg"
        disabled={!canSubmit || createJob.isPending}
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
