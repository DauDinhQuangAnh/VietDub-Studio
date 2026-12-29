import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CaptionCopyButton } from "./CaptionSafetyToast";

import {
  useAutoQueue,
  useQueueAction,
  type QueueAction,
  type QueueConfig,
  type QueueItem,
} from "../lib/auto_publish";

const jobLabels: Record<string, string> = {
  queued: "Chờ render",
  running: "Đang render",
  done: "Đã render",
  failed: "Render lỗi",
  cancelled: "Đã hủy",
  deleted: "Đã xóa",
};
const labels: Record<string, string> = {
  done: "Đã đăng",
  skipped: "Đã bỏ qua đăng",
  uncertain: "Chưa xác định",
  failed: "Đăng thất bại",
  blocked_safety: "Cần duyệt chính sách",
};
const bufferLabels: Record<number, string> = {
  0: "0 — Xong là đăng ngay",
  1: "1 — Đợi clip kế xong mới đăng",
  2: "2 — Đợi xong trước 2 clip",
};
const smallButton = "btn-ghost px-2.5 py-1.5 text-xs";
type Send = (action: QueueAction) => void;

function Countdown({ at }: { at: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.ceil((Date.parse(at) - now) / 1000));
  const digits = (n: number) => String(n).padStart(2, "0");
  return seconds ? (
    <span className="tabular-nums">
      Tự đăng sau {digits(Math.floor(seconds / 60))}:{digits(seconds % 60)}
    </span>
  ) : (
    <>Đợi lượt kiểm tra</>
  );
}

function Settings({ config, send }: { config: QueueConfig; send: Send }) {
  const [draft, setDraft] = useState(config);
  const unchanged = JSON.stringify(config) === JSON.stringify(draft);
  return (
    <form
      className="flex flex-wrap items-end gap-3 rounded-xl bg-cream-soft p-3 text-xs"
      onSubmit={(e) => {
        e.preventDefault();
        send({ path: "config", method: "PATCH", body: draft });
      }}
    >
      <label
        className="min-w-0"
        title="Số clip phía sau phải render xong trước khi đăng clip hiện tại (ví dụ: 1 = clip #2 xong mới đăng clip #1)"
      >
        Đợi xong trước khi đăng
        <select
          className="input mt-1 block max-w-full text-sm"
          value={draft.buffer_ahead}
          onChange={(e) => setDraft({ ...draft, buffer_ahead: Number(e.target.value) })}
        >
          {[0, 1, 2].map((n) => (
            <option key={n} value={n}>
              {bufferLabels[n]}
            </option>
          ))}
        </select>
      </label>
      {(["min_gap_minutes", "tail_delay_minutes"] as const).map((key) => (
        <label
          key={key}
          title={
            key === "min_gap_minutes"
              ? "Khoảng nghỉ tối thiểu giữa 2 lần tự đăng liên tiếp để tránh bị TikTok quét spam"
              : "Thời gian chờ thêm trước khi đăng clip cuối cùng (khi không còn clip kế tiếp làm đệm)"
          }
        >
          {key === "min_gap_minutes" ? "Cách nhau tối thiểu (phút)" : "Chờ thêm clip cuối (phút)"}
          <input
            type="number"
            min="0"
            max="525600"
            required
            className="input mt-1 block max-w-32 text-sm"
            value={Number.isNaN(draft[key]) ? "" : draft[key]}
            onChange={(e) => setDraft({ ...draft, [key]: e.target.valueAsNumber })}
          />
        </label>
      ))}
      <label
        className="flex items-center gap-2 py-2"
        title="Tự động tạm dừng hàng đợi nếu phát hiện từ khóa nhạy cảm chính sách TikTok để bạn kiểm tra và sửa lại"
      >
        <input
          type="checkbox"
          className="accent-primary"
          checked={draft.pause_on_high_risk}
          onChange={(e) => setDraft({ ...draft, pause_on_high_risk: e.target.checked })}
        />
        Tự dừng nếu caption rủi ro cao
      </label>
      <button
        className={smallButton}
        disabled={unchanged}
        title={unchanged ? "Chưa có thay đổi để lưu" : "Áp dụng cài đặt nhịp tự đăng mới"}
      >
        Lưu cài đặt
      </button>
    </form>
  );
}

function Clip({
  item,
  number,
  position,
  movable,
  canManage,
  send,
}: {
  item: QueueItem;
  number: number;
  position: number;
  movable: string[];
  canManage: boolean;
  send: Send;
}) {
  const [draft, setDraft] = useState<string>();
  const caption = draft ?? item.caption ?? "";
  const blocked = ["failed", "blocked_safety", "uncertain"].includes(item.status);
  const finished = ["done", "skipped"].includes(item.status);
  const publishing = item.status === "publishing";
  const path = "items/" + item.item_id;
  const version = item.version ?? item.resolved_version;
  function move(offset: number) {
    const ids = [...movable];
    const target = position + offset;
    [ids[position], ids[target]] = [ids[target], ids[position]];
    send({ path: "reorder", body: { item_ids: ids } });
  }
  const retry = () => {
    if (
      item.status === "uncertain" &&
      !window.confirm("Bạn đã kiểm tra kênh và xác nhận video chưa được đăng?")
    )
      return;
    send({ path: path + "/retry", body: { caption } });
  };
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line py-3 text-xs">
      <span className="font-mono font-bold text-ink-soft">#{number}</span>
      <div className="min-w-0 flex-1 basis-44">
        <Link
          className="block truncate text-sm font-semibold hover:underline"
          to={"/studio/jobs/" + item.job_id + (version ? "?version=" + version : "")}
        >
          {item.job_filename || "Tác vụ đã xóa"}
        </Link>
        <div className="mt-1 text-ink-soft">
          {version && "v" + version + " · "}
          {jobLabels[item.job_status] ?? item.job_status}
          {" · "}
          {item.visibility === "public" ? "Công khai" : "Riêng tư"}
        </div>
      </div>
      <span
        className={
          "font-semibold " +
          (blocked
            ? "text-rose-600"
            : item.status === "done"
              ? "text-emerald-600 dark:text-emerald-400"
              : finished
                ? "text-ink-soft"
                : "text-primary")
        }
      >
        {publishing ? (
          "Đang đăng " + item.progress + "%"
        ) : item.ready_at ? (
          <Countdown at={item.ready_at} />
        ) : (
          (labels[item.state] ?? item.wait_reason)
        )}
      </span>
      {item.caption?.trim() && (
        <CaptionCopyButton
          text={item.caption}
          label="Chép caption"
          title="Sao chép toàn bộ caption, nguồn (Cre:) và hashtag của clip này"
        />
      )}
      {canManage && !publishing && (
        <div className="flex flex-wrap items-center gap-1.5">
          {position >= 0 && (
            <>
              <button
                type="button"
                className={smallButton}
                aria-label={"Đưa clip " + number + " lên đăng sớm hơn"}
                title="Đẩy lên đăng sớm hơn"
                disabled={!position}
                onClick={() => move(-1)}
              >
                ↑ Lên
              </button>
              <button
                type="button"
                className={smallButton}
                aria-label={"Đưa clip " + number + " xuống đăng sau"}
                title="Lùi xuống đăng sau"
                disabled={position === movable.length - 1}
                onClick={() => move(1)}
              >
                ↓ Xuống
              </button>
            </>
          )}
          {item.status === "uncertain" && (
            <button
              type="button"
              className={smallButton}
              title="Chọn nếu bạn đã kiểm tra kênh TikTok và thấy video này đã lên thành công"
              onClick={() => send({ path: path + "/mark-done" })}
            >
              Xác nhận đã đăng
            </button>
          )}
          {!finished && (
            <button
              type="button"
              className={smallButton}
              title="Không tự đăng clip này lên TikTok (vẫn giữ nguyên video đã render)"
              onClick={() => send({ path: path + "/skip" })}
            >
              Bỏ qua đăng
            </button>
          )}
          <button
            type="button"
            className={smallButton}
            title="Chỉ gỡ khỏi danh sách hàng đợi (không xóa video hay bài đã đăng trên TikTok)"
            onClick={() => {
              if (
                window.confirm(
                  "Gỡ clip #" +
                    number +
                    " khỏi hàng đợi? (Không xóa tác vụ render hay bài đã đăng trên TikTok)",
                )
              )
                send({ path, method: "DELETE" });
            }}
          >
            Gỡ khỏi hàng
          </button>
        </div>
      )}
      {blocked && (
        <div className="w-full space-y-2 rounded-xl bg-cream-soft p-3">
          <p className="break-words font-medium">{item.error}</p>
          {item.safety?.warnings.map((warning, i) => (
            <p key={i} className="break-words">
              {warning.message}
            </p>
          ))}
          {canManage && (
            <>
              <textarea
                className="input text-sm"
                aria-label={"Sửa mô tả clip " + number}
                maxLength={2200}
                placeholder="Để trống để AI viết lại"
                rows={3}
                value={caption}
                onChange={(e) => setDraft(e.target.value)}
              />
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" className="btn-primary text-xs" onClick={retry}>
                  {item.status === "blocked_safety" ? "Lưu caption & đăng tiếp" : "Thử đăng lại"}
                </button>
                <CaptionCopyButton
                  text={caption}
                  label="Chép caption"
                  title="Sao chép nội dung caption đang sửa"
                />
              </div>
            </>
          )}
        </div>
      )}
    </li>
  );
}

export default function AutoPublishQueueCard() {
  const query = useAutoQueue();
  const action = useQueueAction();
  const [expanded, setExpanded] = useState<boolean | null>(null);
  const queue = query.data;
  const items = queue?.items ?? [];
  const canManage = queue?.can_manage ?? true;
  const open = expanded ?? (items.length > 0 || window.location.hash === "#auto-publish");
  const movable = items.filter((i) => i.status === "pending").map((i) => i.item_id);
  const blocked = items.some((i) => ["failed", "blocked_safety", "uncertain"].includes(i.status));
  useEffect(() => {
    if (queue?.config && window.location.hash === "#auto-publish")
      document.getElementById("auto-publish")?.scrollIntoView();
  }, [Boolean(queue?.config)]);
  if (!queue?.config && !query.isError) return null;
  return (
    <section id="auto-publish" className="card mb-6 scroll-mt-20">
      <button
        type="button"
        className="flex w-full flex-wrap items-center gap-2 text-left"
        aria-expanded={open}
        title={open ? "Thu gọn bảng hàng đợi" : "Mở rộng bảng hàng đợi"}
        onClick={() => setExpanded(!open)}
      >
        <h2 className="mr-auto text-base font-bold">Hàng đợi tự động đăng TikTok</h2>
        {queue && !canManage && (
          <span className="rounded-full bg-sky-50 px-2.5 py-1 text-[11px] font-semibold text-sky-700 ring-1 ring-sky-200 dark:bg-sky-500/15 dark:text-sky-300 dark:ring-sky-500/30">
            Chỉ xem từ xa
          </span>
        )}
        {queue && (
          <span
            className={
              "rounded-full px-3 py-1 text-xs font-semibold " +
              (queue.paused ? "bg-amber-100 text-amber-900" : "bg-cream-soft text-ink-soft")
            }
          >
            {queue.paused ? "Đang tạm dừng" : "Đang hoạt động"} · {items.length} clip
          </span>
        )}
        <span className="text-xs text-ink-soft" aria-hidden="true">
          {open ? "Thu gọn ▴" : "Mở rộng ▾"}
        </span>
      </button>
      {query.error && (
        <p role="alert" className="mt-2 text-sm text-rose-600">
          {query.error.message}
        </p>
      )}
      {open && queue?.config && (
        <fieldset disabled={action.isPending} className="mt-4 min-w-0 space-y-3">
          <p className="text-xs text-ink-soft">
            {canManage
              ? "Hệ thống tự đăng lần lượt từ #1 trở đi qua Chrome riêng trên máy theo nhịp bên dưới."
              : "Đang theo dõi hàng đợi tự đăng theo thời gian thực. Để thay đổi thứ tự hoặc tạm dừng, thao tác trực tiếp trên máy chạy Studio."}
          </p>
          {canManage ? (
            <>
              <Settings
                key={JSON.stringify(queue.config)}
                config={queue.config}
                send={action.mutate}
              />
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={smallButton}
                  disabled={queue.paused && blocked}
                  title={
                    queue.paused
                      ? "Bật lại tự động đăng cho các clip còn chờ trong hàng đợi"
                      : "Ngừng tự đăng các clip tiếp theo (video đang render vẫn chạy bình thường)"
                  }
                  onClick={() => action.mutate({ path: queue.paused ? "resume" : "pause" })}
                >
                  {queue.paused ? "Tiếp tục tự đăng" : "Tạm dừng tự đăng"}
                </button>
                <button
                  type="button"
                  className={smallButton}
                  disabled={!items.some((i) => ["done", "skipped"].includes(i.status))}
                  title="Chỉ ẩn các mục Đã đăng hoặc Đã bỏ qua khỏi danh sách hàng đợi (không xóa video hay bài trên TikTok)"
                  onClick={() => action.mutate({ path: "clear-finished" })}
                >
                  Ẩn clip đã xong
                </button>
                {queue.paused && (
                  <span className="text-xs font-semibold">{queue.pause_reason}</span>
                )}
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-2 rounded-xl bg-cream-soft px-3 py-2 text-xs text-ink-soft">
              <span>
                Đệm:{" "}
                <strong className="text-ink">
                  {bufferLabels[queue.config.buffer_ahead] ?? queue.config.buffer_ahead}
                </strong>
              </span>
              <span>·</span>
              <span>
                Cách nhau:{" "}
                <strong className="text-ink">{queue.config.min_gap_minutes} phút</strong>
              </span>
              <span>·</span>
              <span>
                Chờ clip cuối:{" "}
                <strong className="text-ink">{queue.config.tail_delay_minutes} phút</strong>
              </span>
              {queue.paused && queue.pause_reason && (
                <>
                  <span>·</span>
                  <span className="font-semibold text-amber-700 dark:text-amber-300">
                    {queue.pause_reason}
                  </span>
                </>
              )}
            </div>
          )}
          {action.error && (
            <p role="alert" className="text-sm text-rose-600">
              {action.error.message}
            </p>
          )}
          {items.length ? (
            <ol>
              {items.map((item, i) => (
                <Clip
                  key={item.item_id + item.status}
                  item={item}
                  number={i + 1}
                  position={movable.indexOf(item.item_id)}
                  movable={movable}
                  canManage={canManage}
                  send={action.mutate}
                />
              ))}
            </ol>
          ) : (
            <p className="text-sm text-ink-soft">
              {canManage
                ? "Mở một tác vụ để thêm clip đang render hoặc đã hoàn tất."
                : "Hiện chưa có clip nào trong hàng đợi tự động đăng TikTok."}
            </p>
          )}
        </fieldset>
      )}
    </section>
  );
}
