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
  skipped: "Đã bỏ qua",
  uncertain: "Chưa xác định",
  failed: "Đăng thất bại",
  blocked_safety: "Cần duyệt chính sách",
};
const smallButton = "btn-ghost px-2 py-1.5 text-xs";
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
      Còn {digits(Math.floor(seconds / 60))}:{digits(seconds % 60)}
    </span>
  ) : (
    <>Đợi lượt kiểm tra</>
  );
}

function Settings({ config, send }: { config: QueueConfig; send: Send }) {
  const [draft, setDraft] = useState(config);
  return (
    <form
      className="flex flex-wrap items-end gap-3 rounded-xl bg-cream-soft p-3 text-xs"
      onSubmit={(e) => {
        e.preventDefault();
        send({ path: "config", method: "PATCH", body: draft });
      }}
    >
      <label>
        Đệm sau (clip)
        <select
          className="input mt-1 block text-sm"
          value={draft.buffer_ahead}
          onChange={(e) => setDraft({ ...draft, buffer_ahead: Number(e.target.value) })}
        >
          {[0, 1, 2].map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </label>
      {(["min_gap_minutes", "tail_delay_minutes"] as const).map((key) => (
        <label key={key}>
          {key === "min_gap_minutes" ? "Giãn cách (phút)" : "Chờ clip cuối (phút)"}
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
      <label className="flex items-center gap-2 py-2">
        <input
          type="checkbox"
          className="accent-primary"
          checked={draft.pause_on_high_risk}
          onChange={(e) => setDraft({ ...draft, pause_on_high_risk: e.target.checked })}
        />
        Dừng khi có rủi ro cao
      </label>
      <button className={smallButton} disabled={JSON.stringify(config) === JSON.stringify(draft)}>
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
  send,
}: {
  item: QueueItem;
  number: number;
  position: number;
  movable: string[];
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
          (blocked ? "text-rose-600" : finished ? "text-ink-soft" : "text-primary")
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
      {item.caption?.trim() && <CaptionCopyButton text={item.caption} />}
      {!publishing && (
        <div className="flex flex-wrap items-center gap-1">
          {position >= 0 && (
            <>
              <button
                className={smallButton}
                aria-label={"Đưa clip " + number + " lên"}
                disabled={!position}
                onClick={() => move(-1)}
              >
                ↑
              </button>
              <button
                className={smallButton}
                aria-label={"Đưa clip " + number + " xuống"}
                disabled={position === movable.length - 1}
                onClick={() => move(1)}
              >
                ↓
              </button>
            </>
          )}
          {item.status === "uncertain" && (
            <button className={smallButton} onClick={() => send({ path: path + "/mark-done" })}>
              Đánh dấu đã xong
            </button>
          )}
          {!finished && (
            <button className={smallButton} onClick={() => send({ path: path + "/skip" })}>
              Bỏ qua
            </button>
          )}
          <button
            className={smallButton}
            onClick={() => {
              if (window.confirm("Xóa clip #" + number + " khỏi hàng đợi?"))
                send({ path, method: "DELETE" });
            }}
          >
            Xóa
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
            <button className="btn-primary text-xs" onClick={retry}>
              {item.status === "blocked_safety" ? "Lưu và tiếp tục" : "Thử lại"}
            </button>
            <CaptionCopyButton text={caption} />
          </div>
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
        onClick={() => setExpanded(!open)}
      >
        <h2 className="mr-auto text-base font-bold">Hàng đợi tự động đăng TikTok</h2>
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
        <span aria-hidden="true">{open ? "▴" : "▾"}</span>
      </button>
      {query.error && (
        <p role="alert" className="mt-2 text-sm text-rose-600">
          {query.error.message}
        </p>
      )}
      {open && queue?.config && (
        <fieldset disabled={action.isPending} className="mt-4 min-w-0 space-y-3">
          <Settings key={JSON.stringify(queue.config)} config={queue.config} send={action.mutate} />
          <div className="flex flex-wrap items-center gap-2">
            <button
              className={smallButton}
              disabled={queue.paused && blocked}
              onClick={() => action.mutate({ path: queue.paused ? "resume" : "pause" })}
            >
              {queue.paused ? "Tiếp tục" : "Tạm dừng"}
            </button>
            <button
              className={smallButton}
              disabled={!items.some((i) => ["done", "skipped"].includes(i.status))}
              onClick={() => action.mutate({ path: "clear-finished" })}
            >
              Dọn mục đã xong
            </button>
            {queue.paused && <span className="text-xs font-semibold">{queue.pause_reason}</span>}
          </div>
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
                  send={action.mutate}
                />
              ))}
            </ol>
          ) : (
            <p className="text-sm text-ink-soft">
              Mở một tác vụ để thêm clip đang render hoặc đã hoàn tất.
            </p>
          )}
        </fieldset>
      )}
    </section>
  );
}
