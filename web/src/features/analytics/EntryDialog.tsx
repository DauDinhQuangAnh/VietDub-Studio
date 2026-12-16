import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../lib/api_client";
import type { JobConfigOut, JobOut } from "../../lib/api_models";
import {
  dateLabel,
  productId,
  scope,
  today,
  type Entry,
  type Product,
  type Selection,
} from "./metrics";

type Props = {
  rows: Entry[];
  jobs: JobOut[];
  initial: Selection;
  close: () => void;
  saved: (entry: Entry) => void;
};

function Counter({
  name,
  label,
  value,
}: {
  name: string;
  label: string;
  value?: number;
}) {
  return (
    <label className="block min-w-0 text-xs font-medium">
      {label}
      <input
        className="input mt-1 px-2.5"
        type="number"
        inputMode="numeric"
        min="0"
        max="1000000000000"
        step="1"
        required
        name={name}
        placeholder="0"
        defaultValue={value}
      />
    </label>
  );
}

export default function EntryDialog({
  rows,
  jobs,
  initial,
  close,
  saved,
}: Props) {
  const modal = useRef<HTMLDialogElement>(null);
  const dirty = useRef(false);
  const editing = initial.edit;
  const savedVideo = editing?.data.kind === "video" ? editing.data : undefined;
  const [job, setJob] = useState(
    savedVideo?.job_id ?? initial.job ?? "channel",
  );
  const [version, setVersion] = useState(
    savedVideo?.version ?? initial.version ?? 1,
  );
  const [day, setDay] = useState(editing?.day ?? initial.day ?? today());
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const isChannel = job === "channel";
  const config = useQuery({
    queryKey: ["analytics-versions", job],
    queryFn: () =>
      api.get<JobConfigOut>("/api/jobs/" + encodeURIComponent(job) + "/config"),
    enabled: !!job && !isChannel && !editing,
  });
  const versions = config.data?.versions.filter((v) => v.has_video) ?? [];
  const selected =
    editing || isChannel || versions.some((v) => v.version === version)
      ? version
      : undefined;
  const key = isChannel ? "channel" : job + ":" + selected;
  const previous =
    editing ??
    rows
      .filter((r) => scope(r.data) === key && r.day <= day)
      .sort((a, b) => b.day.localeCompare(a.day))[0];
  const same = previous?.day === day ? previous : undefined;
  const video = previous?.data.kind === "video" ? previous.data : undefined;
  const canSave = !!day && (isChannel || !!editing || !!selected);

  useEffect(() => {
    modal.current?.showModal();
    const node = modal.current;
    return () => node?.close();
  }, []);
  function discard() {
    if (
      pending ||
      (dirty.current && !window.confirm("Bỏ phần vừa nhập chưa lưu?"))
    )
      return false;
    dirty.current = false;
    setError("");
    return true;
  }
  function cancel() {
    if (discard()) close();
  }

  async function submit(form: HTMLFormElement) {
    if (!canSave || pending) return;
    const values = new FormData(form);
    const number = (name: string) => Number(values.get(name));
    const products = values.getAll("product").map((n, i) => ({
      name: String(n).trim(),
      clicks: Number(values.getAll("clicks")[i]),
      orders: Number(values.getAll("orders")[i]),
      commission: Number(values.getAll("commission")[i]),
    }));
    if (
      products.some((p) => !p.name) ||
      new Set(products.map((p) => productId(p.name))).size !== products.length
    ) {
      setError("Điền tên riêng cho từng sản phẩm và gộp các dòng trùng nhau.");
      return;
    }
    const data = isChannel
      ? { kind: "channel", followers: number("followers") }
      : {
          kind: "video",
          job_id: job,
          version: selected,
          views: number("views"),
          follows: number("follows"),
          products,
        };
    setPending(true);
    setError("");
    try {
      const result = await api.put<Entry>("/api/analytics", {
        day,
        data,
        revision: same?.revision ?? null,
      });
      saved(result);
    } catch (e) {
      setError((e as Error).message);
      setPending(false);
    }
  }

  return (
    <dialog
      ref={modal}
      aria-labelledby="entry-title"
      onCancel={(e) => {
        e.preventDefault();
        cancel();
      }}
      className="m-auto max-h-[90dvh] w-[min(95vw,38rem)] rounded-2xl border border-line bg-surface text-ink shadow-xl backdrop:bg-slate-950/55"
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit(e.currentTarget);
        }}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-4">
          <h2 id="entry-title" className="text-lg font-bold">
            {editing ? "Sửa số liệu" : "Nhập số liệu"}
          </h2>
          <button
            type="button"
            className="btn-ghost h-9 px-3"
            aria-label="Đóng"
            onClick={cancel}
          >
            ✕
          </button>
        </div>
        <fieldset disabled={pending} className="min-w-0 space-y-4 p-5">
          {editing ? (
            <p className="break-words text-sm font-semibold">
              {editing.title}
              {savedVideo && " · v" + savedVideo.version}
            </p>
          ) : (
            <label className="block text-sm font-semibold">
              Kênh hoặc video
              <select
                aria-label="Kênh hoặc video"
                value={job}
                className="input mt-1 truncate font-normal"
                onChange={(e) => {
                  if (!discard()) return;
                  const id = e.target.value;
                  setJob(id);
                  setVersion(
                    jobs.find((j) => j.id === id)?.current_version ?? 1,
                  );
                }}
              >
                <option value="channel">Tổng follower của kênh</option>
                <option value="" disabled>
                  Chọn video trong Studio
                </option>
                {jobs
                  .filter(
                    (j) => j.status === "done" || (j.current_version ?? 1) > 1,
                  )
                  .map((j) => (
                    <option key={j.id} value={j.id}>
                      {j.filename} · {j.id.slice(0, 6)}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <div className="flex flex-wrap gap-3">
            <label className="min-w-0 flex-1 text-sm font-semibold">
              Ngày ghi nhận
              <input
                type="date"
                required
                disabled={!!editing}
                max={today()}
                value={day}
                className="input mt-1 min-w-[145px] font-normal"
                onChange={(e) => {
                  if (discard()) setDay(e.target.value);
                }}
              />
            </label>
            {!!job && !isChannel && !editing && (
              <label className="min-w-[105px] text-sm font-semibold">
                Phiên bản
                <select
                  value={selected ?? ""}
                  className="input mt-1 font-normal"
                  onChange={(e) => {
                    if (discard()) setVersion(+e.target.value);
                  }}
                >
                  {!selected && (
                    <option value="" disabled>
                      Chọn bản
                    </option>
                  )}
                  {versions.map((v) => (
                    <option key={v.version} value={v.version}>
                      v{v.version}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {!canSave && day && !!job && (
            <p className="text-sm text-ink-soft">
              {config.isLoading
                ? "Đang kiểm tra phiên bản…"
                : config.isError
                  ? "Không tải được thông tin video."
                  : versions.length
                    ? "Chọn phiên bản đã xuất mà bạn muốn theo dõi."
                    : "Chưa có phiên bản đã xuất."}
            </p>
          )}
          {canSave && (
            <div
              key={key + day}
              onChange={() => {
                dirty.current = true;
              }}
              className="space-y-4"
            >
              <p className="rounded-xl bg-cream-soft p-3 text-xs leading-relaxed text-ink-soft">
                {same
                  ? "Đã có số liệu ngày này. Lưu sẽ cập nhật bản ghi hiện tại."
                  : previous
                    ? "Đã điền theo số liệu ngày " +
                      dateLabel(previous.day) +
                      ". Hãy cập nhật các số đã thay đổi."
                    : "Nhập tổng lũy kế đến hết ngày đã chọn. Những lần cập nhật sau sẽ không cộng trùng."}
              </p>
              {isChannel ? (
                <Counter
                  name="followers"
                  label="Tổng follower trên kênh"
                  value={
                    previous?.data.kind === "channel"
                      ? previous.data.followers
                      : undefined
                  }
                />
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-3">
                    <Counter
                      name="views"
                      label="Lượt xem"
                      value={video?.views}
                    />
                    <Counter
                      name="follows"
                      label="Follow từ video"
                      value={video?.follows}
                    />
                  </div>
                  <Products
                    items={video?.products ?? []}
                    onEdit={() => {
                      dirty.current = true;
                    }}
                  />
                </>
              )}
            </div>
          )}
          {error && (
            <p role="alert" className="text-sm text-rose-600">
              {error}
            </p>
          )}
        </fieldset>
        <div className="sticky bottom-0 flex justify-end gap-2 border-t border-line bg-surface px-5 py-3">
          <button
            type="button"
            className="btn-ghost"
            disabled={pending}
            onClick={cancel}
          >
            Hủy
          </button>
          <button className="btn-primary" disabled={!canSave || pending}>
            {pending ? "Đang lưu…" : same ? "Cập nhật" : "Lưu số liệu"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function Products({ items, onEdit }: { items: Product[]; onEdit: () => void }) {
  const next = useRef(items.length);
  const [list, setList] = useState(items.map((p, id) => ({ p, id })));
  return (
    <section className="space-y-3 border-t border-line pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-bold">Sản phẩm Affiliate</h3>
        <button
          type="button"
          className="btn-ghost px-2 text-xs text-primary"
          disabled={list.length >= 50}
          onClick={() => {
            onEdit();
            setList([
              ...list,
              {
                id: next.current++,
                p: { name: "", clicks: 0, orders: 0, commission: 0 },
              },
            ]);
          }}
        >
          + Thêm sản phẩm
        </button>
      </div>
      <p className="text-xs leading-relaxed text-ink-soft">
        Giữ tên sản phẩm nhất quán giữa các video. Nhập đủ các sản phẩm lũy kế
        của phiên bản này.
      </p>
      {list.map(({ p, id }) => (
        <div key={id} className="space-y-3 rounded-xl bg-cream p-3">
          <div className="flex items-center gap-2">
            <input
              name="product"
              maxLength={120}
              required
              aria-label="Tên sản phẩm"
              placeholder="Tên sản phẩm"
              className="input min-w-0"
              defaultValue={p.name}
            />
            <button
              type="button"
              className="btn-ghost text-xs text-rose-600"
              onClick={() => {
                onEdit();
                setList(list.filter((x) => x.id !== id));
              }}
            >
              Bỏ
            </button>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            <Counter name="clicks" label="Lượt nhấp" value={p.clicks} />
            <Counter name="orders" label="Số đơn" value={p.orders} />
            <div className="col-span-2 sm:col-span-1">
              <Counter
                name="commission"
                label="Hoa hồng (₫)"
                value={p.commission}
              />
            </div>
          </div>
        </div>
      ))}
    </section>
  );
}
