import { useEffect, useState } from "react";
import DirectPublish from "./DirectPublish";
import { Link } from "react-router-dom";

import { CaptionCopyButton, CaptionSafetyToast } from "../../components/CaptionSafetyToast";
import Spinner from "../../components/Spinner";

import type { WorkspaceState } from "../../pages/JobWorkspace";

export default function Publishing({
  state,
}: {
  state: Pick<
    WorkspaceState,
    | "id"
    | "videoKey"
    | "sourceUploader"
    | "captionSafety"
    | "viewingVersion"
    | "viewingStatus"
    | "generateCaption"
    | "isPublishingTikTok"
    | "publishTikTok"
    | "resultVideo"
    | "setTiktokCaption"
    | "tiktokCaption"
    | "tiktokResult"
    | "tiktokStatus"
    | "tiktokTask"
  >;
}) {
  const {
    captionSafety,
    generateCaption,
    isPublishingTikTok,
    publishTikTok,
    resultVideo,
    setTiktokCaption,
    tiktokCaption,
    tiktokResult,
    tiktokStatus,
    tiktokTask,
  } = state;
  const [showSafetyToast, setShowSafetyToast] = useState(false);
  const [creditDraft, setCreditDraft] = useState<{ key: string; value: string } | null>(null);
  const credit = creditDraft?.key === state.videoKey ? creditDraft.value : state.sourceUploader;

  useEffect(() => {
    setShowSafetyToast(Boolean(captionSafety && captionSafety.warnings.length > 0));
  }, [captionSafety]);

  return (
    <div className="card min-w-0">
      <h2 className="text-base font-bold text-ink">Đăng lên TikTok</h2>
      <div className="mt-3 space-y-3">
        {!resultVideo && (
          <p className="text-xs text-ink-soft">Studio sẽ đợi video render xong trước khi đăng.</p>
        )}
        <div>
          <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <label htmlFor="tiktok-caption" className="text-xs font-semibold text-ink-soft">
                Caption & Hashtag
              </label>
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
              {captionSafety && captionSafety.warnings.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowSafetyToast(true)}
                  title="Xem lại cảnh báo chính sách TikTok"
                  className={
                    "rounded-full px-1.5 py-0.5 text-[10px] font-semibold transition hover:opacity-85 " +
                    (captionSafety.level === "high_risk"
                      ? "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                      : "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200")
                  }
                >
                  ⚠️ {captionSafety.warnings.length} lưu ý
                </button>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              <CaptionCopyButton text={tiktokCaption} />
              <button
                type="button"
                disabled={generateCaption.isPending || !resultVideo}
                onClick={() => generateCaption.mutate({ selection: state.videoKey, credit })}
                className="text-xs font-semibold text-primary hover:underline disabled:opacity-50"
              >
                {generateCaption.isPending ? "Đang viết..." : "✨ AI tự viết"}
              </button>
            </div>
          </div>
          <label className="my-2 flex items-center gap-2 text-xs font-medium text-ink-soft">
            <span className="shrink-0">Nguồn (Cre:)</span>
            <input
              className="input min-w-0 flex-1 text-base sm:text-sm"
              placeholder="Tên kênh gốc"
              value={credit}
              maxLength={255}
              disabled={generateCaption.isPending}
              onChange={(e) => setCreditDraft({ key: state.videoKey, value: e.target.value })}
            />
          </label>
          <textarea
            id="tiktok-caption"
            rows={6}
            maxLength={2200}
            aria-label="Caption và hashtag"
            value={tiktokCaption}
            onChange={(e) => setTiktokCaption(e.target.value)}
            placeholder="Để trống AI sẽ tự viết hook chuẩn nội dung + đúng 5 hashtag xu hướng TikTok..."
            className="input text-base sm:text-xs"
          />
          <CaptionSafetyToast
            safety={captionSafety}
            open={showSafetyToast}
            onClose={() => setShowSafetyToast(false)}
            durationMs={3000}
          />
        </div>

        {resultVideo && !resultVideo.name.endsWith(".mp4") && <p>Chỉ gửi được tệp MP4.</p>}
        <p className="text-xs text-ink-soft">
          ✓ Video luôn xuất chuẩn <strong>khổ dọc 9:16 TikTok</strong>.
        </p>

        {tiktokResult && !tiktokTask && (
          <p className="rounded-xl bg-cream-soft p-2.5 text-xs leading-relaxed text-ink">
            {tiktokResult}
          </p>
        )}

        <DirectPublish
          key={state.videoKey}
          jobId={state.id}
          version={state.viewingVersion}
          filename={resultVideo?.name}
          title={tiktokCaption}
          credit={credit}
          renderStatus={state.viewingStatus}
          disabled={isPublishingTikTok || generateCaption.isPending}
        />
        <div className="space-y-2 border-t border-line pt-3 text-xs">
          <p className="font-semibold">Hộp thư TikTok (OAuth)</p>
          {!tiktokStatus?.connected ? (
            <Link to="/admin" className="text-primary hover:underline">
              Kết nối OAuth để gửi bản nháp về điện thoại
            </Link>
          ) : (
            <>
              <p className="text-ink-soft">
                {tiktokStatus.display_name || "Đã kết nối"} · Có thể gắn sản phẩm trên điện thoại.
              </p>
              <button
                type="button"
                disabled={isPublishingTikTok || !resultVideo?.name.endsWith(".mp4")}
                onClick={() => publishTikTok.mutate()}
                className="btn-ghost w-full py-2.5 text-xs"
              >
                {isPublishingTikTok && <Spinner className="h-3.5 w-3.5" />}
                {isPublishingTikTok
                  ? `${tiktokTask?.progress ?? 5}% · Đang gửi vào hộp thư...`
                  : "Gửi vào hộp thư TikTok (OAuth)"}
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
            </>
          )}
        </div>
      </div>
    </div>
  );
}
