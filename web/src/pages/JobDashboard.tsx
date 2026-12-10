import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import StageProgress from "../components/JobProgress";
import Spinner from "../components/Spinner";
import { api } from "../lib/api_client";
import type { JobOut } from "../lib/api_models";
import { STATUS_LABELS } from "../lib/job_options";

const STATUS_STYLE: Record<string, { badge: string; dot: string }> = {
  queued: { badge: "bg-amber-50 text-amber-700 ring-1 ring-amber-200", dot: "bg-amber-500" },
  running: {
    badge: "bg-blue-50 text-blue-700 ring-1 ring-blue-200",
    dot: "bg-blue-500 animate-pulse",
  },
  done: { badge: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200", dot: "bg-emerald-500" },
  failed: { badge: "bg-rose-50 text-rose-700 ring-1 ring-rose-200", dot: "bg-rose-500" },
};

export default function Studio() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [quickUrl, setQuickUrl] = useState("");

  const { data: jobs = [], isLoading } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.get<JobOut[]>("/api/jobs"),
    refetchInterval: 3000,
  });

  const deleteJob = useMutation({
    mutationFn: (id: string) => api.del(`/api/jobs/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const rerunJob = useMutation({
    mutationFn: (id: string) => api.post(`/api/jobs/${id}/rerun`, {}),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const counts = {
    all: jobs.length,
    active: jobs.filter((j) => j.status === "queued" || j.status === "running").length,
    done: jobs.filter((j) => j.status === "done").length,
    failed: jobs.filter((j) => j.status === "failed").length,
  };

  const visible = jobs.filter((j) => {
    const matchesSearch =
      !search.trim() || j.filename.toLowerCase().includes(search.trim().toLowerCase());
    if (!matchesSearch) return false;
    if (filter === "active") return j.status === "queued" || j.status === "running";
    if (filter === "done") return j.status === "done";
    if (filter === "failed") return j.status === "failed";
    return true;
  });

  const handleQuickStart = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = quickUrl.trim();
    if (!cleaned) {
      navigate("/studio/new?preset=zh_tech");
      return;
    }
    navigate(`/studio/new?url=${encodeURIComponent(cleaned)}&preset=zh_tech`);
  };

  const filters = [
    { key: "all", label: "Tất cả", count: counts.all },
    { key: "active", label: "Đang xử lý", count: counts.active },
    { key: "done", label: "Hoàn thành", count: counts.done },
    { key: "failed", label: "Thất bại", count: counts.failed },
  ];

  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl px-4 py-7 sm:py-9">
        {/* Quick-Start Hero Banner */}
        <section className="relative mb-8 overflow-hidden rounded-3xl border border-slate-200/80 bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 p-6 text-white shadow-lg sm:p-8">
          <div className="pointer-events-none absolute -right-20 -top-20 h-64 w-64 rounded-full bg-orange-500/20 blur-3xl" />
          <div className="relative z-10 max-w-3xl">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1 text-xs font-semibold text-orange-300 ring-1 ring-white/15">
              <span className="h-1.5 w-1.5 rounded-full bg-orange-400" />
              Studio Lồng Tiếng AI · Giọng Nam Đồng Nhất
            </span>
            <h1 className="mt-3 text-2xl font-extrabold tracking-tight sm:text-3xl">
              Dịch & lồng tiếng video chỉ trong 1 bước
            </h1>
            <p className="mt-2 text-sm leading-relaxed text-slate-300">
              Dán đường dẫn YouTube, TikTok hoặc Bilibili để tự động áp dụng Preset Công nghệ Trung → Việt (giọng nam, chuẩn thuật ngữ AI/bán dẫn, tự động hạ nhạc nền).
            </p>

            <form
              onSubmit={handleQuickStart}
              className="mt-5 flex flex-col gap-2.5 sm:flex-row sm:items-center"
            >
              <div className="relative flex-1">
                <input
                  type="url"
                  value={quickUrl}
                  onChange={(e) => setQuickUrl(e.target.value)}
                  placeholder="Dán link YouTube (vd. https://www.youtube.com/watch?v=...)"
                  className="w-full rounded-xl border border-white/15 bg-white/10 px-4 py-3 text-sm text-white placeholder:text-slate-400 outline-none backdrop-blur transition focus:border-orange-400 focus:bg-white/15 focus:ring-4 focus:ring-orange-500/20"
                />
              </div>
              <button
                type="submit"
                className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-primary px-5 py-3 text-sm font-semibold text-white shadow-md transition hover:bg-primary-hover active:scale-[0.98]"
              >
                <svg className="h-4 w-4" viewBox="0 0 24 24" fill="currentColor">
                  <path d="M8 5v14l11-7z" />
                </svg>
                Lồng tiếng ngay
              </button>
              <Link
                to="/studio/new"
                className="inline-flex shrink-0 items-center justify-center rounded-xl border border-white/20 bg-white/5 px-4 py-3 text-sm font-medium text-white transition hover:bg-white/10"
              >
                Tải tệp lên
              </Link>
            </form>
          </div>
        </section>

        {/* KPI Cards */}
        <section className="mb-7 grid grid-cols-2 gap-3.5 sm:grid-cols-4">
          {[
            {
              label: "Tổng số tác vụ",
              value: counts.all,
              accent: "bg-slate-100 text-slate-700",
              icon: "M3.75 6A2.25 2.25 0 0 1 6 3.75h2.25A2.25 2.25 0 0 1 10.5 6v2.25a2.25 2.25 0 0 1-2.25 2.25H6a2.25 2.25 0 0 1-2.25-2.25V6ZM3.75 15.75A2.25 2.25 0 0 1 6 13.5h2.25a2.25 2.25 0 0 1 2.25 2.25V18a2.25 2.25 0 0 1-2.25 2.25H6A2.25 2.25 0 0 1 3.75 18v-2.25ZM13.5 6a2.25 2.25 0 0 1 2.25-2.25H18A2.25 2.25 0 0 1 20.25 6v2.25A2.25 2.25 0 0 1 18 10.5h-2.25a2.25 2.25 0 0 1-2.25-2.25V6ZM13.5 15.75a2.25 2.25 0 0 1 2.25-2.25H18a2.25 2.25 0 0 1 2.25 2.25V18A2.25 2.25 0 0 1 18 20.25h-2.25A2.25 2.25 0 0 1 13.5 18v-2.25Z",
            },
            {
              label: "Đang xử lý",
              value: counts.active,
              accent: "bg-blue-50 text-blue-600",
              icon: "M12 6v6h4.5m4.5 0a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
            },
            {
              label: "Hoàn thành",
              value: counts.done,
              accent: "bg-emerald-50 text-emerald-600",
              icon: "M9 12.75 11.25 15 15 9.75M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
            },
            {
              label: "Thất bại",
              value: counts.failed,
              accent: "bg-rose-50 text-rose-600",
              icon: "M12 9v3.75m9-.75a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9 3.75h.008v.008H12v-.008Z",
            },
          ].map((stat) => (
            <div key={stat.label} className="card flex items-center gap-3.5 p-4">
              <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${stat.accent}`}>
                <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
                  <path strokeLinecap="round" strokeLinejoin="round" d={stat.icon} />
                </svg>
              </span>
              <div>
                <div className="text-2xl font-extrabold tracking-tight text-ink">{stat.value}</div>
                <div className="text-xs font-medium text-ink-soft">{stat.label}</div>
              </div>
            </div>
          ))}
        </section>

        {/* Toolbar: Filter Pills + Search */}
        <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap gap-1.5">
            {filters.map((f) => {
              const active = filter === f.key;
              return (
                <button
                  key={f.key}
                  onClick={() => setFilter(f.key)}
                  className={
                    "inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition " +
                    (active
                      ? "bg-ink text-white shadow-xs"
                      : "border border-line bg-white text-ink-soft hover:border-slate-300 hover:text-ink")
                  }
                >
                  <span>{f.label}</span>
                  <span
                    className={
                      "rounded-full px-1.5 py-0.5 text-[11px] font-bold " +
                      (active ? "bg-white/20 text-white" : "bg-slate-100 text-ink-soft")
                    }
                  >
                    {f.count}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="relative w-full sm:w-64">
            <svg
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
            </svg>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên video..."
              className="input pl-9 py-2"
            />
          </div>
        </div>

        {/* Loading Skeleton */}
        {isLoading && (
          <div className="space-y-3.5">
            {[0, 1, 2].map((i) => (
              <div key={i} className="card h-28 animate-pulse bg-slate-100/80" />
            ))}
          </div>
        )}

        {/* Empty State */}
        {!isLoading && visible.length === 0 && (
          <div className="card flex flex-col items-center justify-center py-14 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary-soft text-primary">
              <svg className="h-6 w-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path strokeLinecap="round" strokeLinejoin="round" d="m15.75 10.5 4.72-4.72a.75.75 0 0 1 1.28.53v11.38a.75.75 0 0 1-1.28.53l-4.72-4.72M4.5 18.75h9a2.25 2.25 0 0 0 2.25-2.25v-9a2.25 2.25 0 0 0-2.25-2.25h-9A2.25 2.25 0 0 0 2.25 7.5v9a2.25 2.25 0 0 0 2.25 2.25Z" />
              </svg>
            </div>
            <h3 className="text-base font-bold text-ink">
              {search.trim() ? "Không tìm thấy video phù hợp" : "Chưa có tác vụ nào"}
            </h3>
            <p className="mt-1 max-w-sm text-sm text-ink-soft">
              {search.trim()
                ? "Thử xóa từ khóa tìm kiếm hoặc chuyển sang bộ lọc Tất cả."
                : "Dán link YouTube ở khung phía trên hoặc tải tệp video lên để bắt đầu lồng tiếng."}
            </p>
            {!search.trim() && (
              <Link to="/studio/new" className="btn-primary mt-4">
                + Tạo tác vụ đầu tiên
              </Link>
            )}
          </div>
        )}

        {/* Job List */}
        <div className="space-y-3.5">
          {visible.map((job) => {
            const st = STATUS_STYLE[job.status] ?? STATUS_STYLE.queued;
            return (
              <div key={job.id} className="card hover:shadow-card-hover">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <Link
                        to={`/studio/jobs/${job.id}`}
                        className="truncate text-base font-bold text-ink transition hover:text-primary"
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
                    </div>
                    <p className="mt-1 text-xs text-ink-soft">
                      Tạo lúc {new Date(job.created_at).toLocaleString("vi-VN")}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {job.status === "done" && (
                      <Link
                        to={`/studio/jobs/${job.id}`}
                        className="btn-primary px-3.5 py-1.5 text-xs"
                      >
                        Xem & Tải
                      </Link>
                    )}
                    {job.status !== "done" && (
                      <Link
                        to={`/studio/jobs/${job.id}`}
                        className="btn-ghost px-3 py-1.5 text-xs"
                      >
                        Chi tiết
                      </Link>
                    )}
                    {job.status === "done" && (
                      <Link
                        to={`/studio/jobs/${job.id}/edit`}
                        className="btn-ghost px-3 py-1.5 text-xs"
                      >
                        Sửa phụ đề
                      </Link>
                    )}
                    <button
                      className="btn-ghost px-3 py-1.5 text-xs"
                      disabled={rerunJob.isPending && rerunJob.variables === job.id}
                      onClick={() => rerunJob.mutate(job.id)}
                    >
                      {rerunJob.isPending && rerunJob.variables === job.id && (
                        <Spinner className="h-3 w-3" />
                      )}
                      Chạy lại
                    </button>
                    <button
                      className="btn-ghost px-3 py-1.5 text-xs text-rose-600 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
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

                {(job.status === "queued" || job.status === "running") && (
                  <div className="mt-4 border-t border-line/70 pt-3.5">
                    <StageProgress progress={job.progress} label={job.stage_label} />
                  </div>
                )}

                {job.error_message && (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-900">
                    {job.error_message}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </main>
    </div>
  );
}
