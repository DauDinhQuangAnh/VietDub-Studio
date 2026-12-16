import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import NavBar from "../components/AppNavigation";
import EntryDialog from "../features/analytics/EntryDialog";
import Growth from "../features/analytics/Growth";
import {
  currency,
  dateLabel,
  downloadHistory,
  fmt,
  scope,
  sum,
  summary,
  type Entry,
  type Selection,
} from "../features/analytics/metrics";
import { api } from "../lib/api_client";
import type { JobOut } from "../lib/api_models";

const tabs = ["Video", "Sản phẩm", "Lịch sử"] as const;
type Tab = (typeof tabs)[number];
const numberOrDash = (n: number | null) => (n === null ? "—" : fmt(n));

export default function Analytics() {
  const [params, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<Selection | null>(() =>
    params.get("job")
      ? { job: params.get("job")!, version: Number(params.get("version")) }
      : null,
  );
  const [tab, setTab] = useState<Tab>("Video");
  const [sort, setSort] = useState("follows");
  const [filter, setFilter] = useState("");
  const [message, setMessage] = useState("");
  const [deleting, setDeleting] = useState(false);
  const client = useQueryClient();
  const history = useQuery({
    queryKey: ["analytics"],
    queryFn: () => api.get<Entry[]>("/api/analytics"),
    refetchOnWindowFocus: !dialog,
  });
  const jobQuery = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.get<JobOut[]>("/api/jobs"),
  });
  const rows = history.data ?? [];
  const jobs = jobQuery.data ?? [];
  const result = summary(rows);
  const match = (title: string) =>
    title.toLowerCase().includes(filter.trim().toLowerCase());
  const videos = result.videos
    .filter((r) => match(r.title))
    .sort((a, b) => {
      if (sort === "rate") return (b.rate ?? -1) - (a.rate ?? -1);
      if (sort === "views") return b.data.views - a.data.views;
      if (sort === "commission") return b.commission - a.commission;
      return b.data.follows - a.data.follows;
    });
  const products = result.products.filter((p) => match(p.name));
  const records = rows.filter((r) => match(r.title));
  function close() {
    setDialog(null);
    if (params.has("job")) setParams({}, { replace: true });
  }
  function saved(entry: Entry) {
    client.setQueryData<Entry[]>(["analytics"], (prev = []) =>
      [
        entry,
        ...prev.filter(
          (r) => !(r.day === entry.day && scope(r.data) === scope(entry.data)),
        ),
      ].sort((a, b) => b.day.localeCompare(a.day)),
    );
    close();
    setMessage("Đã lưu số liệu ngày " + dateLabel(entry.day) + ".");
    setFilter("");
    void client.invalidateQueries({ queryKey: ["analytics"] });
  }
  async function remove(entry: Entry) {
    if (
      !window.confirm(
        "Xóa số liệu ngày " +
          dateLabel(entry.day) +
          " của " +
          entry.title +
          "? Video gốc vẫn được giữ.",
      )
    )
      return;
    setDeleting(true);
    try {
      await api.del("/api/analytics/" + entry.revision);
      setMessage("Đã xóa bản ghi.");
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      await client.invalidateQueries({ queryKey: ["analytics"] });
      setDeleting(false);
    }
  }
  const total = result.videos.length;
  const sales = result.products.length;
  const cards = [
    ["Lượt xem", total ? fmt(result.views) : "—", total + " phiên bản video"],
    [
      "Follow từ video",
      total ? fmt(result.follows) : "—",
      result.rate === null
        ? "Chưa có lượt xem"
        : fmt(result.rate) + " / 1.000 lượt xem",
    ],
    [
      "Đơn Affiliate",
      sales ? fmt(result.orders) : "—",
      fmt(result.clicks) + " lượt nhấp",
    ],
    [
      "Hoa hồng",
      sales ? currency(result.commission) : "—",
      sales + " sản phẩm",
    ],
  ];
  const hasRows =
    tab === "Video"
      ? videos.length
      : tab === "Sản phẩm"
        ? products.length
        : records.length;
  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl space-y-5 px-3.5 py-6 sm:px-4 sm:py-9">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs font-bold uppercase tracking-wider text-primary">
              TikTok Studio · Nhập thủ công
            </p>
            <h1 className="mt-1 text-2xl font-extrabold tracking-tight sm:text-3xl">
              Phân tích & Affiliate
            </h1>
          </div>
          <div className="flex gap-2">
            <button
              className="btn-ghost"
              disabled={!rows.length}
              onClick={() => downloadHistory(rows)}
            >
              Xuất CSV
            </button>
            <button
              className="btn-primary"
              disabled={!history.data || !jobQuery.data}
              onClick={() => setDialog({ job: "" })}
            >
              + Nhập video
            </button>
          </div>
        </header>
        {message && (
          <p
            role="status"
            className="rounded-xl bg-primary-soft px-4 py-3 text-sm"
          >
            {message}
          </p>
        )}
        {history.isError || jobQuery.isError ? (
          <div className="card" role="alert">
            Không tải được số liệu.{" "}
            <button
              className="btn-ghost"
              onClick={() => {
                void history.refetch();
                void jobQuery.refetch();
              }}
            >
              Thử lại
            </button>
          </div>
        ) : !history.data || !jobQuery.data ? (
          <p>Đang tải…</p>
        ) : (
          <>
            <Growth series={result.channel} add={() => setDialog({})} />
            <div>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {cards.map(([label, value, caption]) => (
                  <div key={label} className="card min-w-0 p-3.5">
                    <h2 className="text-xs font-semibold text-ink-soft sm:text-sm">
                      {label}
                    </h2>
                    <p className="my-1.5 break-words text-xl font-bold tracking-tight tabular-nums sm:text-2xl">
                      {value}
                    </p>
                    <p className="text-xs text-ink-soft">{caption}</p>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-xs leading-relaxed text-ink-soft">
                Tổng lũy kế theo lần nhập mới nhất của mỗi phiên bản. Follow do
                video mang lại có thể khác mức tăng ròng của kênh.
              </p>
            </div>
            <section className="card min-w-0">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex gap-1 rounded-xl bg-cream-soft p-1">
                  {tabs.map((t) => (
                    <button
                      key={t}
                      aria-pressed={t === tab}
                      className={
                        "rounded-lg px-3 py-2 text-xs font-semibold sm:text-sm " +
                        (tab === t
                          ? "bg-surface text-primary shadow-xs"
                          : "text-ink-soft")
                      }
                      onClick={() => {
                        setTab(t);
                        setFilter("");
                      }}
                    >
                      {t}
                    </button>
                  ))}
                </div>
                <div className="flex w-full min-w-0 flex-wrap gap-2 sm:w-auto">
                  <input
                    type="search"
                    value={filter}
                    placeholder={
                      tab === "Sản phẩm" ? "Tìm sản phẩm" : "Tìm bản ghi"
                    }
                    aria-label="Tìm bản ghi"
                    className="input min-w-0 flex-1 sm:max-w-52"
                    onChange={(e) => setFilter(e.target.value)}
                  />
                  {tab === "Video" && (
                    <select
                      className="input w-auto max-w-full sm:max-w-52"
                      aria-label="Xếp hạng video theo"
                      value={sort}
                      onChange={(e) => setSort(e.target.value)}
                    >
                      <option value="follows">Nhiều follow</option>
                      <option value="rate">Follow / 1.000</option>
                      <option value="views">Lượt xem</option>
                      <option value="commission">Hoa hồng</option>
                    </select>
                  )}
                </div>
              </div>
              {!hasRows ? (
                <div className="mx-auto max-w-md px-2 py-10 text-center">
                  <h3 className="text-base font-bold">
                    {filter
                      ? "Không tìm thấy kết quả"
                      : tab === "Video"
                        ? "Video nào kéo được nhiều follow nhất?"
                        : tab === "Sản phẩm"
                          ? "Chưa có sản phẩm Affiliate"
                          : "Chưa có bản ghi"}
                  </h3>
                  {!filter && (
                    <p className="mt-2 text-sm leading-relaxed text-ink-soft">
                      {tab === "Sản phẩm"
                        ? "Khi nhập video, thêm tên sản phẩm, lượt nhấp, đơn và hoa hồng."
                        : "Nhập số liệu từ TikTok Studio để bắt đầu theo dõi. Bạn có thể bổ sung dữ liệu của các ngày trước."}
                    </p>
                  )}
                  {!filter && tab !== "Lịch sử" && (
                    <button
                      className="btn-ghost mt-5 text-primary"
                      onClick={() => setDialog({ job: "" })}
                    >
                      Chọn video từ Studio
                    </button>
                  )}
                </div>
              ) : (
                <div className="mt-4 divide-y divide-line text-sm">
                  {tab === "Video" &&
                    videos.map((r) => {
                      const exists = jobs.some((j) => j.id === r.data.job_id);
                      return (
                        <article
                          key={r.revision}
                          className="flex flex-wrap items-center gap-4 py-4"
                        >
                          <div className="min-w-0 basis-full md:flex-1">
                            {exists ? (
                              <Link
                                className="break-words font-semibold hover:text-primary"
                                to={
                                  "/studio/jobs/" +
                                  r.data.job_id +
                                  "?version=" +
                                  r.data.version
                                }
                              >
                                {r.title}
                              </Link>
                            ) : (
                              <span className="break-words">
                                {r.title} · Đã xóa video
                              </span>
                            )}
                            <p className="mt-1 text-xs text-ink-soft">
                              v{r.data.version} · {dateLabel(r.day)} ·{" "}
                              {r.data.products.length} sản phẩm
                            </p>
                          </div>
                          <dl className="grid min-w-0 flex-1 grid-cols-2 gap-3 sm:grid-cols-4 md:min-w-[440px]">
                            <Metric
                              label="Lượt xem"
                              value={fmt(r.data.views)}
                            />
                            <Metric
                              label="Follow"
                              value={fmt(r.data.follows)}
                            />
                            <Metric
                              label="FL / 1.000 view"
                              value={numberOrDash(r.rate)}
                            />
                            <Metric
                              label="Hoa hồng"
                              value={currency(r.commission)}
                            />
                          </dl>
                          <button
                            className="btn-ghost text-xs"
                            onClick={() =>
                              setDialog(
                                exists
                                  ? {
                                      job: r.data.job_id,
                                      version: r.data.version,
                                    }
                                  : { edit: r },
                              )
                            }
                          >
                            {exists ? "Cập nhật" : "Sửa số liệu"}
                          </button>
                        </article>
                      );
                    })}
                  {tab === "Sản phẩm" &&
                    products.map((p) => (
                      <article
                        key={p.name}
                        className="flex flex-wrap items-center gap-4 py-4"
                      >
                        <div className="min-w-0 basis-full md:flex-1">
                          <h3 className="break-words font-semibold">
                            {p.name}
                          </h3>
                          <p className="text-xs text-ink-soft">
                            {p.videos} video
                          </p>
                        </div>
                        <dl className="grid flex-1 grid-cols-2 gap-3 sm:grid-cols-4">
                          <Metric label="Lượt nhấp" value={fmt(p.clicks)} />
                          <Metric label="Đơn" value={fmt(p.orders)} />
                          <Metric
                            label="Đơn / nhấp"
                            value={
                              p.clicks
                                ? fmt((p.orders / p.clicks) * 100) + "%"
                                : "—"
                            }
                          />
                          <Metric
                            label="Hoa hồng"
                            value={currency(p.commission)}
                          />
                        </dl>
                      </article>
                    ))}
                  {tab === "Lịch sử" &&
                    records.map((r) => (
                      <article
                        key={r.revision}
                        className="flex flex-wrap items-center gap-3 py-4"
                      >
                        <div className="min-w-0 basis-full md:flex-1">
                          <p className="text-xs font-semibold text-ink-soft">
                            {dateLabel(r.day)}
                            {r.data.kind === "video"
                              ? " · v" + r.data.version
                              : ""}
                          </p>
                          <h3 className="my-1 break-words font-semibold">
                            {r.title}
                          </h3>
                          <p className="text-xs text-ink-soft">
                            {r.data.kind === "channel"
                              ? fmt(r.data.followers) + " follower"
                              : fmt(r.data.views) +
                                " lượt xem · " +
                                fmt(r.data.follows) +
                                " follow · " +
                                fmt(sum(r.data.products).orders) +
                                " đơn · " +
                                currency(sum(r.data.products).commission)}
                          </p>
                        </div>
                        <button
                          className="btn-ghost text-xs"
                          onClick={() => setDialog({ edit: r })}
                        >
                          Sửa
                        </button>
                        <button
                          className="btn-ghost text-xs text-rose-600"
                          disabled={deleting}
                          onClick={() => void remove(r)}
                        >
                          Xóa
                        </button>
                      </article>
                    ))}
                </div>
              )}
            </section>
            {dialog && (
              <EntryDialog
                rows={rows}
                jobs={jobs}
                initial={dialog}
                close={close}
                saved={saved}
              />
            )}
          </>
        )}
      </main>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-soft">{label}</dt>
      <dd className="mt-1 break-words font-semibold tabular-nums">{value}</dd>
    </div>
  );
}
