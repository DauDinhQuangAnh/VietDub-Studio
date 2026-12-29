import { Link } from "react-router-dom";

import AutoPublishQueueCard from "../components/AutoPublishQueueCard";
import NavBar from "../components/AppNavigation";
import PaginationBar from "../components/PaginationBar";

import JobCard from "../features/dashboard/JobCard";
import { useDashboard } from "../features/dashboard/useDashboard";

export default function Studio() {
  const state = useDashboard();
  const {
    counts,
    currentPage,
    filter,
    filters,
    goToPage,
    isFetching,
    isLoading,
    jobListRef,
    pageSize,
    search,
    setFilter,
    setSearch,
    total,
    totalPages,
    visible,
  } = state;
  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl px-3.5 py-5 sm:px-4 sm:py-8">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-xl font-extrabold tracking-tight text-ink sm:text-2xl">
            Quản lý tác vụ
          </h1>
          <Link to="/studio/new" className="btn-primary min-h-[40px] px-4 py-2 text-xs sm:text-sm">
            + Tạo tác vụ mới
          </Link>
        </div>

        <AutoPublishQueueCard />

        {/* KPI Cards */}
        <section className="mb-7 grid grid-cols-2 gap-3.5 sm:grid-cols-4">
          {[
            {
              label: "Tổng số tác vụ",
              value: counts.all,
              accent: "bg-cream-soft text-ink",
              icon: "M3.75 6A2.25 2.25 0 0 1 6 3.75h2.25A2.25 2.25 0 0 1 10.5 6v2.25a2.25 2.25 0 0 1-2.25 2.25H6a2.25 2.25 0 0 1-2.25-2.25V6ZM3.75 15.75A2.25 2.25 0 0 1 6 13.5h2.25a2.25 2.25 0 0 1 2.25 2.25V18a2.25 2.25 0 0 1-2.25 2.25H6A2.25 2.25 0 0 1 3.75 18v-2.25ZM13.5 6a2.25 2.25 0 0 1 2.25-2.25H18A2.25 2.25 0 0 1 20.25 6v2.25A2.25 2.25 0 0 1 18 10.5h-2.25a2.25 2.25 0 0 1-2.25-2.25V6ZM13.5 15.75a2.25 2.25 0 0 1 2.25-2.25H18a2.25 2.25 0 0 1 2.25 2.25V18A2.25 2.25 0 0 1 18 20.25h-2.25A2.25 2.25 0 0 1 13.5 18v-2.25Z",
            },
            {
              label: "Đang xử lý",
              value: counts.active,
              accent: "bg-blue-50 text-blue-600 dark:bg-blue-500/15 dark:text-blue-400",
              icon: "M12 6v6h4.5m4.5 0a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
            },
            {
              label: "Hoàn thành",
              value: counts.done,
              accent: "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-400",
              icon: "M9 12.75 11.25 15 15 9.75M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
            },
            {
              label: "Thất bại",
              value: counts.failed,
              accent: "bg-rose-50 text-rose-600 dark:bg-rose-500/15 dark:text-rose-400",
              icon: "M12 9v3.75m9-.75a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9 3.75h.008v.008H12v-.008Z",
            },
          ].map((stat) => (
            <div key={stat.label} className="card flex items-center gap-3.5 p-4">
              <span
                className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${stat.accent}`}
              >
                <svg
                  className="h-5 w-5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.9"
                >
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
        <div
          ref={jobListRef}
          className="mb-5 flex scroll-mt-20 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between"
        >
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
                      ? "bg-primary text-white shadow-xs"
                      : "border border-line bg-surface text-ink-soft hover:border-slate-300 hover:text-ink dark:hover:border-slate-600")
                  }
                >
                  <span>{f.label}</span>
                  <span
                    className={
                      "rounded-full px-1.5 py-0.5 text-[11px] font-bold " +
                      (active ? "bg-white/20 text-white" : "bg-cream-soft text-ink-soft")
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
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z"
              />
            </svg>
            <input
              type="text"
              aria-label="Tìm tên video"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên video..."
              className="input py-2 pl-9"
            />
          </div>
        </div>

        {/* Loading Skeleton (2 columns) */}
        {isLoading && (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="card h-44 animate-pulse bg-cream-soft/80" />
            ))}
          </div>
        )}

        {/* Empty State */}
        {!isLoading && visible.length === 0 && (
          <div className="card flex flex-col items-center justify-center py-14 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary-soft text-primary">
              <svg
                className="h-6 w-6"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="m15.75 10.5 4.72-4.72a.75.75 0 0 1 1.28.53v11.38a.75.75 0 0 1-1.28.53l-4.72-4.72M4.5 18.75h9a2.25 2.25 0 0 0 2.25-2.25v-9a2.25 2.25 0 0 0-2.25-2.25h-9A2.25 2.25 0 0 0 2.25 7.5v9a2.25 2.25 0 0 0 2.25 2.25Z"
                />
              </svg>
            </div>
            <h3 className="text-base font-bold text-ink">
              {search.trim() ? "Không tìm thấy video phù hợp" : "Chưa có tác vụ nào"}
            </h3>
            <p className="mt-1 max-w-sm text-sm text-ink-soft">
              {search.trim()
                ? "Thử xóa từ khóa tìm kiếm hoặc chuyển sang bộ lọc Tất cả."
                : "Tạo tác vụ mới từ đường dẫn YouTube hoặc tải tệp video lên để bắt đầu lồng tiếng."}
            </p>
            {!search.trim() && (
              <Link to="/studio/new" className="btn-primary mt-4">
                + Tạo tác vụ đầu tiên
              </Link>
            )}
          </div>
        )}

        {/* Job List: 2 projects per row on desktop, 10 latest per page */}
        {!isLoading && visible.length > 0 && (
          <>
            <div
              className={
                "grid grid-cols-1 gap-4 transition-opacity md:grid-cols-2 " +
                (isFetching ? "opacity-75" : "opacity-100")
              }
            >
              {visible.map((job) => (
                <JobCard key={job.id} job={job} state={state} />
              ))}
            </div>

            <PaginationBar
              page={currentPage}
              pageSize={pageSize}
              total={total}
              totalPages={totalPages}
              itemLabel="dự án"
              navLabel="Phân trang dự án"
              isFetching={isFetching}
              onPageChange={goToPage}
            />
          </>
        )}
      </main>
    </div>
  );
}
