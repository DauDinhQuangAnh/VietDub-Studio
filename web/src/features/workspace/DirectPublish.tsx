import { useState } from "react";
import { Link } from "react-router-dom";
import Spinner from "../../components/Spinner";
import type { DirectTask } from "../../lib/tiktok_web";
import { isActiveTask, useDirectPublish, type DirectVideo } from "./useDirectPublish";

type Props = DirectVideo & { disabled: boolean; renderStatus: string };

function FailureDetails({ row }: { row: DirectTask }) {
  if (row.status !== "failed") return null;
  const d = row.diagnostic;
  if (!d) {
    if (row.progress !== 65 || !row.message.startsWith("TikTok chưa xác nhận")) return null;
    return (
      <p className="mt-1">Lượt cũ không lưu mã lỗi gốc. Hãy kiểm tra kênh trước khi đăng lại.</p>
    );
  }
  return (
    <div className="mt-1.5 space-y-1">
      <p className="font-semibold">{d.stage_label}</p>
      <div className="flex flex-wrap gap-1.5 font-mono text-[11px]">
        {d.http_status != null && <span>HTTP {d.http_status}</span>}
        {d.tiktok_code != null && <span>TikTok {d.tiktok_code}</span>}
        <span>{d.error_type}</span>
        <span>#{row.task_id.slice(0, 8)}</span>
      </div>
    </div>
  );
}

export default function DirectPublish({ disabled, renderStatus, ...video }: Props) {
  const { version, filename } = video;
  const [visibility, setVisibility] = useState<DirectTask["visibility"]>("public");
  const [ai, setAi] = useState(false);
  const [comment, setComment] = useState(true);
  const [duet, setDuet] = useState(true);
  const [stitch, setStitch] = useState(true);
  const {
    session,
    isLoading,
    isError,
    rows,
    activeTask,
    current,
    busy,
    publish,
    historyReady,
    statusError,
    enqueue,
    addToQueue,
  } = useDirectPublish(video, { visibility, ai, comment, duet, stitch });
  const ready = session?.available && session?.connected;
  const hasVideo = filename?.toLowerCase().endsWith(".mp4");
  const canQueue =
    ["running", "queued"].includes(renderStatus) || (renderStatus === "done" && hasVideo);
  const isHostChrome = session?.auth_mode === "host_chrome";
  return (
    <section className="space-y-3 text-xs">
      {isLoading ? (
        <p>Đang kiểm tra phiên...</p>
      ) : !ready ? (
        <div className="space-y-2 rounded-xl bg-cream-soft p-3">
          <p className="text-ink-soft">
            {isError
              ? "Không đọc được phiên TikTok."
              : isHostChrome && session?.bridge_online === false
                ? "Host Chrome Bridge trên Windows chưa bật. Chạy .\\scripts\\bridge.ps1 rồi tải lại."
                : session?.available === false
                  ? "Máy chủ chưa sẵn sàng để đăng ngay."
                  : isHostChrome
                    ? "Hãy đăng nhập bằng Chrome riêng (quét mã QR 1 lần) trong Cài đặt để đăng trực tiếp an toàn."
                    : "Hãy kết nối tài khoản bằng cookie để đăng trực tiếp từ máy này."}
          </p>
          <Link className="btn-ghost w-full text-xs" to="/admin#tiktok-web">
            {isHostChrome ? "Đăng nhập TikTok bằng Chrome riêng" : "Thiết lập Cookie đăng ngay"}
          </Link>
        </div>
      ) : (
        <>
          <p className="break-words font-semibold text-emerald-700 dark:text-emerald-300">
            {session.provider === "host_chrome" ? "Phiên Chrome riêng" : "Phiên web"} ·{" "}
            {session.account_name} ·{" "}
            {session.last_checked_at ? "Đã kiểm tra" : "Đã lưu, chưa kiểm tra"}
          </p>
        </>
      )}
      {(hasVideo || canQueue) && (
        <fieldset disabled={busy} className="min-w-0 space-y-3">
          <legend className="font-semibold text-ink-soft">Ai có thể xem video?</legend>
          <div className="grid grid-cols-2 gap-1 rounded-xl bg-cream-soft p-1">
            {(["public", "private"] as const).map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={visibility === value}
                onClick={() => setVisibility(value)}
                className={
                  "rounded-lg px-1 py-2 text-xs font-semibold " +
                  (visibility === value
                    ? "bg-surface text-primary shadow-sm ring-1 ring-primary/40"
                    : "text-ink-soft")
                }
              >
                {value === "public" ? "Công khai" : "Chỉ mình tôi (Test)"}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={ai}
              onChange={(e) => setAi(e.target.checked)}
              className="accent-primary"
            />
            Gắn nhãn nội dung do AI tạo
          </label>
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-ink-soft">
            <label>
              <input
                type="checkbox"
                checked={comment}
                onChange={(e) => setComment(e.target.checked)}
              />{" "}
              Bình luận
            </label>
            <label>
              <input type="checkbox" checked={duet} onChange={(e) => setDuet(e.target.checked)} />{" "}
              Duet
            </label>
            <label>
              <input
                type="checkbox"
                checked={stitch}
                onChange={(e) => setStitch(e.target.checked)}
              />{" "}
              Ghép nối
            </label>
          </div>
          {ready && hasVideo && (
            <>
              <p
                className={
                  visibility === "public"
                    ? "font-medium text-amber-700 dark:text-amber-300"
                    : "text-ink-soft"
                }
              >
                {visibility === "public"
                  ? `Lưu ý: Bản v${version} sẽ được đăng CÔNG KHAI lên kênh ngay khi bấm nút.`
                  : `Bản v${version} sẽ được đăng ở chế độ riêng tư (Chỉ mình tôi) để bạn kiểm tra an toàn.`}
              </p>
              <button
                type="button"
                className="btn-primary w-full text-sm"
                disabled={disabled || !historyReady || busy || enqueue.isPending}
                onClick={() => publish.mutate()}
              >
                {busy ? (
                  <>
                    <Spinner className="h-4 w-4" />
                    {activeTask
                      ? "Tiến trình " + activeTask.progress + "% · " + activeTask.message
                      : "Đang chuẩn bị..."}
                  </>
                ) : visibility === "public" ? (
                  "Đăng công khai ngay lên TikTok"
                ) : (
                  "Đăng ngay lên TikTok"
                )}
              </button>
            </>
          )}
          {canQueue && (
            <>
              <button
                type="button"
                className="btn-ghost w-full text-sm"
                disabled={disabled || busy || enqueue.isPending || enqueue.isSuccess}
                onClick={addToQueue}
              >
                {enqueue.isSuccess ? "Đã thêm vào hàng đợi" : "Thêm vào hàng đợi tự đăng"}
              </button>
              <p className="text-ink-soft">
                Tự đăng {visibility === "public" ? "công khai" : "riêng tư"} qua Chrome khi đến
                lượt.{" "}
                <Link to="/#auto-publish" className="font-semibold text-primary underline">
                  Xem hàng đợi
                </Link>
              </p>
              {enqueue.isError && (
                <p role="alert" className="text-rose-600">
                  {enqueue.error.message}
                </p>
              )}
            </>
          )}
        </fieldset>
      )}
      {publish.isError && (
        <p className="text-rose-700 dark:text-rose-300" role="alert">
          {publish.error.message}
        </p>
      )}
      {statusError && (
        <p role="alert">Chưa cập nhật được trạng thái. Hãy kiểm tra kênh trước khi đăng lại.</p>
      )}
      {current && !isActiveTask(current) && (
        <div
          role="status"
          className={
            "rounded-xl p-3 " +
            (current.status === "done"
              ? "bg-emerald-50 text-emerald-900 dark:bg-emerald-500/15 dark:text-emerald-200"
              : "bg-rose-50 text-rose-800 dark:bg-rose-500/15 dark:text-rose-200")
          }
        >
          {current.error ?? current.message}{" "}
          {current.video_id && <span className="break-all">Mã video {current.video_id}</span>}
          <FailureDetails row={current} />
        </div>
      )}
      {rows.length > 0 && (
        <div className="space-y-1">
          <h3 className="font-semibold">Lượt đăng gần đây</h3>
          {rows.slice(0, 5).map((r) => (
            <div
              key={r.task_id}
              className="flex flex-wrap justify-between gap-1 rounded-lg bg-cream-soft p-2 text-ink-soft"
            >
              <span>
                v{r.version} · {r.visibility === "private" ? "Riêng tư" : "Công khai"} ·{" "}
                {new Date(r.created_at).toLocaleString("vi-VN")}
              </span>
              <strong title={r.message}>
                {isActiveTask(r) ? r.progress + "%" : r.status === "done" ? "Đã gửi" : "Thất bại"}
              </strong>
              {r.status === "failed" && r.task_id !== current?.task_id && (
                <details className="w-full">
                  <summary className="cursor-pointer text-ink">Chi tiết lỗi</summary>
                  <p className="mt-1">{r.error ?? r.message}</p>
                  <FailureDetails row={r} />
                </details>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
