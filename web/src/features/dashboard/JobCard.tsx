import { Link } from "react-router-dom";

import JobConfigHistoryCard from "../../components/JobConfigHistoryCard";
import StageProgress from "../../components/JobProgress";
import Spinner from "../../components/Spinner";

import { type JobOut } from "../../lib/api_models";
import {
  animationDisplayName,
  formatEngineLabel,
  languageName,
  STATUS_LABELS,
  voiceDisplayName,
} from "../../lib/job_options";

import { STATUS_STYLE } from "./options";
import type { DashboardState } from "./useDashboard";

export default function JobCard({
  state,
  job,
}: {
  state: Pick<
    DashboardState,
    "deleteJob" | "expandedConfigJobId" | "rerunJob" | "setExpandedConfigJobId"
  >;
  job: JobOut;
}) {
  const { deleteJob, expandedConfigJobId, rerunJob, setExpandedConfigJobId } = state;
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
            <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-bold text-indigo-700 ring-1 ring-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30">
              v{job.current_version ?? 1}
              {(job.version_count ?? 1) > 1 ? ` · ${job.version_count} bản` : ""}
            </span>
          </div>
          <p className="mt-1 text-xs text-ink-soft">
            Tạo lúc {new Date(job.created_at).toLocaleString("vi-VN")}
          </p>
          {job.config_summary && (
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="rounded-md bg-cream-soft px-2 py-0.5 font-semibold text-ink">
                {job.config_summary.execution_mode === "GPU_LOCAL" ? "🖥️ GPU Local" : "⚡ Cloud AI"}
              </span>
              <span className="rounded-md bg-cream-soft px-2 py-0.5 font-medium text-ink">
                {job.config_summary.source_language
                  ? languageName(job.config_summary.source_language)
                  : "Tự nhận"}{" "}
                →{" "}
                {job.config_summary.dubbing_enabled
                  ? languageName(job.config_summary.target_language)
                  : "Phụ đề"}
              </span>
              {job.config_summary.dubbing_enabled && (
                <span className="rounded-md bg-orange-50 px-2 py-0.5 font-medium text-orange-800 ring-1 ring-orange-200/70 dark:bg-orange-500/15 dark:text-orange-300 dark:ring-orange-500/30">
                  🎙️ Đã chọn{" "}
                  {voiceDisplayName(job.config_summary.voice, job.config_summary.custom_voice_id)}
                </span>
              )}
              {job.tts_engine && (
                <span className="rounded-md bg-cream-soft px-2 py-0.5 font-medium text-ink">
                  {job.tts_fallback ? "Đã dùng dự phòng" : "Đã dùng"}{" "}
                  {formatEngineLabel(job.tts_engine)}
                  {job.tts_voice && " · " + job.tts_voice}
                </span>
              )}
              <span
                className={
                  "inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-medium " +
                  (job.config_summary.burn_in
                    ? "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200/70 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                    : "bg-cream-soft text-ink-soft")
                }
              >
                {job.config_summary.burn_in ? (
                  <>
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{
                        backgroundColor: job.config_summary.subtitle_highlight_color || "#FACC15",
                      }}
                    />
                    Hardsub: {animationDisplayName(job.config_summary.subtitle_animation)} ·{" "}
                    {job.config_summary.subtitle_font} {job.config_summary.subtitle_font_size}px
                  </>
                ) : (
                  "Phụ đề rời"
                )}
              </span>
              {job.config_summary.bgm_enabled ? (
                <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-800 ring-1 ring-indigo-200/70 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30">
                  🎵 Nhạc nền {Math.round((job.config_summary.bgm_volume ?? 0.22) * 100)}%
                </span>
              ) : job.config_summary.preserve_original_music ? (
                <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-800 ring-1 ring-indigo-200/70 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30">
                  🎼 Nhạc nền gốc AI{" "}
                  {Math.round((job.config_summary.original_music_volume ?? 0.95) * 100)}%
                </span>
              ) : null}
              {job.config_summary.trim_seconds && (
                <span className="rounded-md bg-amber-50 px-2 py-0.5 font-medium text-amber-800 ring-1 ring-amber-200/70 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30">
                  ✂️ Cắt thử {job.config_summary.trim_seconds}s
                </span>
              )}
              {job.config_summary.parent_job_id && (
                <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700 ring-1 ring-indigo-200/70 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30">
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
              (expandedConfigJobId === job.id ? "border-primary bg-primary-soft text-primary" : "")
            }
            onClick={() => setExpandedConfigJobId((curr) => (curr === job.id ? null : job.id))}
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
            {rerunJob.isPending && rerunJob.variables === job.id && <Spinner className="h-3 w-3" />}
            Chạy lại
          </button>
          <button
            className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs text-rose-600 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700 dark:text-rose-400 dark:hover:border-rose-500/40 dark:hover:bg-rose-500/10 dark:hover:text-rose-300"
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

      {[deleteJob, rerunJob].map((action, i) =>
        action.variables === job.id && action.error ? (
          <p className="mt-2 text-sm text-rose-700 dark:text-rose-400" role="alert" key={i}>
            {action.error.message}
          </p>
        ) : null,
      )}
      {(job.status === "queued" || job.status === "running") && (
        <div className="mt-4 border-t border-line/70 pt-3.5">
          <StageProgress progress={job.progress} label={job.stage_label} />
        </div>
      )}

      {job.error_message && (
        <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
          {job.error_message}
        </div>
      )}
    </div>
  );
}
