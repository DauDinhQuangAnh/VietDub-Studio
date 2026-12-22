import { scheduleLabel } from "./status";
import { Link } from "react-router-dom";

import Spinner from "../../components/Spinner";

import type { WorkspaceState } from "../../pages/JobWorkspace";

export default function Publishing({
  state,
}: {
  state: Pick<
    WorkspaceState,
    | "cancelSchedule"
    | "captionSafety"
    | "viewingVersion"
    | "createSchedule"
    | "generateCaption"
    | "isPublishingTikTok"
    | "publishTikTok"
    | "resultVideo"
    | "schedAt"
    | "schedInterval"
    | "schedMsg"
    | "schedParts"
    | "schedStyle"
    | "schedules"
    | "setSchedAt"
    | "setSchedInterval"
    | "setSchedParts"
    | "setSchedStyle"
    | "setTiktokCaption"
    | "tiktokCaption"
    | "tiktokResult"
    | "tiktokStatus"
    | "tiktokTask"
  >;
}) {
  const {
    captionSafety,
    createSchedule,
    generateCaption,
    isPublishingTikTok,
    publishTikTok,
    resultVideo,
    schedAt,
    schedInterval,
    schedMsg,
    schedParts,
    schedStyle,
    schedules,
    setSchedAt,
    setSchedInterval,
    setSchedParts,
    setSchedStyle,
    setTiktokCaption,
    tiktokCaption,
    tiktokResult,
    tiktokStatus,
    tiktokTask,
  } = state;
  return (
    <div className="card min-w-0">
      <div className="flex items-center justify-between gap-2">
        <h2 className="shrink-0 text-sm font-bold text-ink">Gửi vào hộp thư TikTok</h2>
        <span
          className={
            "max-w-[60%] truncate rounded-full px-2.5 py-0.5 text-[11px] font-semibold " +
            (tiktokStatus?.connected
              ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
              : "bg-cream-soft text-ink-soft")
          }
        >
          {tiktokStatus?.connected ? tiktokStatus.display_name || "Đã kết nối" : "Chưa kết nối"}
        </span>
      </div>

      {schedules.length > 0 && (
        <div className="mt-3 space-y-2">
          <h3 className="text-xs font-semibold">Lịch và lượt gửi của tác vụ</h3>
          {schedules.map((sc) => (
            <div
              key={sc.id}
              className="flex flex-wrap items-center gap-2 rounded-lg bg-cream-soft p-2 text-xs text-ink"
            >
              <span>
                {sc.version ? "v" + sc.version : "Bản cũ"} · {sc.part_label || "Video"} ·{" "}
                {new Date(sc.scheduled_at).toLocaleString("vi-VN")}
              </span>
              <strong>{scheduleLabel(sc)}</strong>
              {["pending", "held", "unknown"].includes(sc.status) && (
                <button
                  type="button"
                  className="ml-auto text-rose-700 hover:underline dark:text-rose-400"
                  disabled={state.cancelSchedule.isPending}
                  onClick={() => {
                    if (
                      window.confirm(
                        sc.status === "unknown"
                          ? "Dừng đối soát trên máy? Thao tác này không thu hồi video đã gửi."
                          : "Hủy lịch đã chọn?",
                      )
                    )
                      state.cancelSchedule.mutate(sc.id);
                  }}
                >
                  {sc.status === "unknown" ? "Dừng theo dõi" : "Hủy lịch"}
                </button>
              )}
            </div>
          ))}
          {state.cancelSchedule.error && <p role="alert">{state.cancelSchedule.error.message}</p>}
        </div>
      )}
      {!tiktokStatus?.connected ? (
        <div className="mt-3 rounded-xl border border-line bg-cream-soft p-3 text-xs text-ink-soft">
          <p>Kết nối tài khoản TikTok để gửi bản nháp vào hộp thư.</p>
          <Link to="/admin" className="btn-primary mt-2.5 w-full py-2 text-xs">
            Đi tới Cài đặt kết nối TikTok
          </Link>
        </div>
      ) : !resultVideo ? (
        <p className="text-xs">Chưa có video để gửi.</p>
      ) : (
        <div className="mt-3 space-y-3">
          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <label className="text-xs font-semibold text-ink-soft">Caption & Hashtag</label>
                {(() => {
                  const tagCount = (tiktokCaption.match(/#[^\s#]+/g) ?? []).length;
                  if (!tagCount) return null;
                  return (
                    <span
                      className={
                        "rounded-full px-1.5 py-0.5 text-[10px] font-semibold " +
                        (tagCount > 5
                          ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300"
                          : "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300")
                      }
                    >
                      {tagCount}/5 hashtag
                    </span>
                  );
                })()}
              </div>
              <button
                type="button"
                disabled={generateCaption.isPending || !resultVideo}
                onClick={() => generateCaption.mutate()}
                className="text-xs font-semibold text-primary hover:underline disabled:opacity-50"
              >
                {generateCaption.isPending ? "Đang viết..." : "✨ AI tự viết"}
              </button>
            </div>
            <textarea
              rows={4}
              value={tiktokCaption}
              onChange={(e) => setTiktokCaption(e.target.value)}
              placeholder="Để trống AI sẽ tự viết hook chuẩn nội dung + đúng 5 hashtag xu hướng TikTok..."
              className="input text-base sm:text-xs"
            />
            {captionSafety && captionSafety.warnings.length > 0 && (
              <div
                className={
                  "mt-2 rounded-lg border p-2 text-[11px] leading-relaxed " +
                  (captionSafety.level === "high_risk"
                    ? "border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200"
                    : "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200")
                }
              >
                <p className="font-semibold">
                  {captionSafety.level === "high_risk"
                    ? "⚠️ Cảnh báo chính sách TikTok (rủi ro cao):"
                    : "⚠️ Lưu ý an toàn TikTok:"}
                </p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  {captionSafety.warnings.map((w) => (
                    <li key={w.code}>{w.message}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {resultVideo && !resultVideo.name.endsWith(".mp4") && <p>Chỉ gửi được tệp MP4.</p>}
          <p className="text-xs text-ink-soft">
            ✓ Video luôn xuất chuẩn <strong>khổ dọc 9:16 TikTok</strong>.
          </p>

          <button
            type="button"
            disabled={isPublishingTikTok || !resultVideo?.name.endsWith(".mp4")}
            onClick={() => publishTikTok.mutate()}
            className="btn-primary w-full py-2.5 text-xs"
          >
            {isPublishingTikTok && <Spinner className="h-3.5 w-3.5" />}
            {isPublishingTikTok
              ? `${tiktokTask?.progress ?? 5}% · Đang gửi vào hộp thư...`
              : "Gửi vào hộp thư TikTok"}
          </button>

          {tiktokTask && (
            <div
              className={
                "rounded-xl border p-2.5 text-xs leading-relaxed " +
                (tiktokTask.status === "done"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200"
                  : tiktokTask.status === "failed"
                    ? "border-red-200 bg-red-50 text-red-900 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-200"
                    : "border-orange-200 bg-orange-50/70 text-ink dark:border-primary/35 dark:bg-primary-soft")
              }
            >
              <div className="flex items-center justify-between gap-2 font-semibold">
                <span>{tiktokTask.message}</span>
                <span className="shrink-0 font-mono text-[11px]">{tiktokTask.progress}%</span>
              </div>
              {tiktokTask.status === "running" && (
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-orange-200/70 dark:bg-primary/25">
                  <div
                    className="h-full rounded-full bg-primary transition-all duration-300"
                    style={{ width: `${Math.max(8, tiktokTask.progress)}%` }}
                  />
                </div>
              )}
            </div>
          )}

          {tiktokResult && !tiktokTask && (
            <p className="rounded-xl bg-cream-soft p-2.5 text-xs leading-relaxed text-ink">
              {tiktokResult}
            </p>
          )}

          <div className="mt-3 border-t border-line pt-3">
            <h3 className="text-xs font-bold text-ink">Chia phần & Hẹn giờ gửi tự động</h3>
            <p className="mt-0.5 text-[11px] text-ink-soft">
              Tự cắt theo đúng ranh giới câu (vd. 10p → 2 phần × 5p) và gửi vào hộp thư đúng giờ.
            </p>
            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
              <select
                value={schedParts}
                onChange={(e) => setSchedParts(Number(e.target.value))}
                className="input py-2 text-base sm:py-1.5 sm:text-xs"
              >
                <option value={1}>Giữ nguyên 1 phần</option>
                <option value={2}>Chia 2 phần (Phần 1/2, 2/2)</option>
                <option value={3}>Chia 3 phần</option>
              </select>
              <select
                value={schedInterval}
                onChange={(e) => setSchedInterval(Number(e.target.value))}
                className="input py-2 text-base sm:py-1.5 sm:text-xs"
              >
                <option value={5}>Cách nhau 5 phút (Test nhanh)</option>
                <option value={15}>Cách nhau 15 phút</option>
                <option value={30}>Cách nhau 30 phút</option>
                <option value={120}>Cách nhau 2 giờ</option>
                <option value={360}>Cách nhau 6 giờ</option>
                <option value={1440}>Cách nhau 1 ngày</option>
              </select>
            </div>
            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="datetime-local"
                value={schedAt}
                onChange={(e) => setSchedAt(e.target.value)}
                className="input py-2 text-base sm:py-1.5 sm:text-xs"
              />
              <select
                value={schedStyle}
                onChange={(e) => setSchedStyle(e.target.value)}
                className="input py-2 text-base sm:py-1.5 sm:text-xs"
              >
                <option value="lifestyle">Chủ đề Đời sống</option>
                <option value="info">Thông tin / Kiến thức</option>
                <option value="tech">Công nghệ / AI</option>
                <option value="general">Đa chủ đề</option>
              </select>
            </div>
            <button
              type="button"
              disabled={createSchedule.isPending || !resultVideo?.name.endsWith(".mp4")}
              onClick={() => createSchedule.mutate()}
              className="btn-ghost mt-2 w-full py-2 text-xs font-semibold"
            >
              {createSchedule.isPending
                ? "Đang chia video & tạo lịch..."
                : `Hẹn giờ gửi (${schedParts} phần)`}
            </button>
            {schedMsg && (
              <p className="mt-2 rounded-lg bg-emerald-50 px-2.5 py-1.5 text-[11px] font-medium text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200">
                {schedMsg}
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
