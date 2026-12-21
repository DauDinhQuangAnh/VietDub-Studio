import { Link } from "react-router-dom";

import Spinner from "../../components/Spinner";

import {
  BatchChannelPresetId,
  BatchSubtitleOption,
  BATCH_CHANNEL_PRESETS,
  BATCH_SUBTITLE_CHOICES,
} from "./options";
import type { DashboardState } from "./useDashboard";

export default function BatchForm({
  state,
}: {
  state: Pick<
    DashboardState,
    | "batchAutoTikTok"
    | "batchError"
    | "batchPresetId"
    | "batchResult"
    | "batchSubtitle"
    | "batchText"
    | "batchTooMany"
    | "createBatch"
    | "handleBatchSubmit"
    | "parsedBatchUrls"
    | "setBatchAutoTikTok"
    | "setBatchError"
    | "setBatchPresetId"
    | "setBatchSubtitle"
    | "setBatchText"
  >;
}) {
  const {
    batchAutoTikTok,
    batchError,
    batchPresetId,
    batchResult,
    batchSubtitle,
    batchText,
    batchTooMany,
    createBatch,
    handleBatchSubmit,
    parsedBatchUrls,
    setBatchAutoTikTok,
    setBatchError,
    setBatchPresetId,
    setBatchSubtitle,
    setBatchText,
  } = state;
  return (
    <form onSubmit={handleBatchSubmit} className="mt-4 space-y-4">
      <div>
        <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">
          Khởi tạo hàng loạt để xây kênh tự động
        </h1>
        <p className="mt-1.5 text-sm leading-relaxed text-slate-300">
          Dán 2–15 đường dẫn YouTube/TikTok/Bilibili (mỗi dòng 1 link). Toàn bộ hàng đợi sẽ chạy
          song song theo cùng giọng đọc, hiệu ứng phụ đề và chuẩn âm thanh phát sóng.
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
                Gắn phụ đề Cổ điển (khổ dọc 9:16)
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
              <span>Tự gửi vào hộp thư TikTok sau khi xong</span>
            </label>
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
  );
}
