import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import TikTokWebSession from "../components/TikTokWebSession";
import NavBar from "../components/AppNavigation";
import PaginationBar from "../components/PaginationBar";
import Spinner from "../components/Spinner";
import {
  JOBS_PAGE_SIZE,
  STATUS_STYLE,
  normalizeJobPage,
  pollJobs,
} from "../features/dashboard/options";
import { api, ApiError } from "../lib/api_client";
import type { JobOut, JobPageOut } from "../lib/api_models";
import { STATUS_LABELS } from "../lib/job_options";
import { useTheme, type ThemeMode } from "../lib/theme";

type TikTokStatus = {
  configured: boolean;
  connected: boolean;
  display_name: string | null;
  avatar_url: string | null;
  scope?: string | null;
  redirect_uri: string;
};

type StageCacheStats = {
  job_count: number;
  file_count: number;
  reclaimable_bytes: number;
};

type CleanupCacheResult = {
  cleaned_jobs: number;
  removed_files: number;
  freed_bytes: number;
};

function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 MB";
  const gb = bytes / (1024 ** 3);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  const mb = bytes / (1024 ** 2);
  return `${mb.toFixed(1)} MB`;
}

export default function Admin() {
  const { mode: themeMode, resolvedTheme, setMode: setThemeMode } = useTheme();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [refreshMessage, setRefreshMessage] = useState<string | null>(null);
  const [cacheMessage, setCacheMessage] = useState<string | null>(null);
  const [tiktokError, setTiktokError] = useState<string | null>(
    searchParams.get("tiktok_error")
  );
  const tiktokConnectedBanner = searchParams.get("tiktok") === "connected";

  const { data: tiktok } = useQuery({
    queryKey: ["tiktok-status"],
    queryFn: () => api.get<TikTokStatus>("/api/tiktok/status"),
  });

  const connectTikTok = useMutation({
    mutationFn: () => api.get<{ url: string }>("/api/tiktok/auth-url"),
    onSuccess: (res) => {
      window.location.href = res.url;
    },
    onError: (err) =>
      setTiktokError(err instanceof ApiError ? err.message : "Không tạo được đường dẫn kết nối TikTok."),
  });

  const disconnectTikTok = useMutation({
    mutationFn: () => api.post("/api/tiktok/disconnect", {}),
    onSuccess: () => {
      setTiktokError(null);
      queryClient.invalidateQueries({ queryKey: ["tiktok-status"] });
    },
  });

  const refreshCookies = useMutation({
    mutationFn: () =>
      api.post<{ cookie_count: number; path: string }>("/api/admin/refresh-cookies", {}),
    onSuccess: (result) =>
      setRefreshMessage(
        `Đã lấy ${result.cookie_count} cookie và lưu vào ${result.path}.`
      ),
    onError: (err) =>
      setRefreshMessage(err instanceof ApiError ? err.message : "Làm mới cookie thất bại."),
  });

  const { data: stageCache, isLoading: cacheLoading } = useQuery({
    queryKey: ["admin-stage-cache"],
    queryFn: () => api.get<StageCacheStats>("/api/admin/stage-cache"),
  });

  const cleanupCache = useMutation({
    mutationFn: () => api.post<CleanupCacheResult>("/api/admin/cleanup-cache", {}),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["admin-stage-cache"] });
      if (res.freed_bytes > 0) {
        setCacheMessage(
          `Đã giải phóng ${formatBytes(res.freed_bytes)} (${res.removed_files} tệp trung gian từ ${res.cleaned_jobs} tác vụ đã xong). Toàn bộ video thành phẩm và bản dịch được giữ nguyên.`
        );
      } else {
        setCacheMessage("Không có tệp cache trung gian nào cần dọn.");
      }
    },
    onError: (err) =>
      setCacheMessage(
        err instanceof ApiError ? err.message : "Dọn bộ nhớ đệm trung gian thất bại."
      ),
  });

  const [jobsPageNum, setJobsPageNum] = useState(1);
  const allJobsRef = useRef<HTMLElement>(null);

  const {
    data: jobsPageRaw,
    isLoading: jobsLoading,
    isFetching: jobsFetching,
    isPlaceholderData: jobsIsPlaceholder,
  } = useQuery({
    queryKey: ["admin-jobs", "page", jobsPageNum, JOBS_PAGE_SIZE],
    queryFn: async () => {
      const res = await api.get<JobPageOut | JobOut[]>(
        `/api/jobs/page?page=${jobsPageNum}&page_size=${JOBS_PAGE_SIZE}`,
      );
      return normalizeJobPage(res, jobsPageNum, JOBS_PAGE_SIZE);
    },
    placeholderData: keepPreviousData,
    refetchInterval: (q) => pollJobs(q.state.data),
  });

  const jobsPage = useMemo(
    () => normalizeJobPage(jobsPageRaw, jobsPageNum, JOBS_PAGE_SIZE),
    [jobsPageRaw, jobsPageNum],
  );
  const jobs = jobsPage.items;
  const totalJobs = jobsPage.total;
  const totalJobPages = jobsPage.total_pages;

  useEffect(() => {
    if (!jobsIsPlaceholder && jobsPageRaw && jobsPage.page !== jobsPageNum) {
      setJobsPageNum(jobsPage.page);
    }
  }, [jobsIsPlaceholder, jobsPageRaw, jobsPage.page, jobsPageNum]);

  const goToJobsPage = (nextPage: number) => {
    const clamped = Math.max(1, Math.min(nextPage, totalJobPages));
    if (clamped === jobsPageNum) return;
    setJobsPageNum(clamped);
    allJobsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl px-3.5 py-5 sm:px-4 sm:py-8">
        <h1 className="mb-5 text-xl font-extrabold tracking-tight text-ink sm:mb-6 sm:text-2xl">
          Cài đặt & Kết nối
        </h1>

        {/* Theme Appearance (Light / Dark / System) */}
        <section className="card mb-5 sm:mb-6">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-base font-bold text-ink sm:text-lg">Giao diện hiển thị</h2>
              <p className="mt-0.5 text-xs text-ink-soft sm:text-sm">
                Chọn chế độ Sáng, Tối (dịu mắt khi dựng video ban đêm) hoặc tự động theo thiết bị.
                Hiện đang hiển thị:{" "}
                <span className="font-semibold text-ink">
                  {resolvedTheme === "dark" ? "Chế độ Tối" : "Chế độ Sáng"}
                </span>
                .
              </p>
            </div>
            <div
              role="radiogroup"
              aria-label="Chế độ giao diện"
              className="grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-cream-soft p-1 sm:inline-grid sm:shrink-0"
            >
              {(
                [
                  { id: "light", label: "Sáng", icon: "☀️" },
                  { id: "dark", label: "Tối", icon: "🌙" },
                  { id: "system", label: "Hệ thống", icon: "🖥️" },
                ] as { id: ThemeMode; label: string; icon: string }[]
              ).map((opt) => {
                const active = themeMode === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setThemeMode(opt.id)}
                    className={
                      "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition-all " +
                      (active
                        ? "bg-surface text-primary shadow-xs ring-1 ring-primary/30"
                        : "text-ink-soft hover:text-ink")
                    }
                  >
                    <span>{opt.icon}</span>
                    <span>{opt.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        <TikTokWebSession />
        <section className="card mb-5 sm:mb-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold text-ink sm:text-lg">
                  Gửi vào hộp thư TikTok (OAuth)
                </h2>
                <span
                  className={
                    "shrink-0 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold " +
                    (tiktok?.connected
                      ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                      : "bg-cream-soft text-ink-soft")
                  }
                >
                  {tiktok?.connected ? "Đã kết nối" : "Chưa kết nối"}
                </span>
              </div>
              <p className="mt-1 text-sm text-ink-soft">
                Chuyển bản nháp về điện thoại qua TikTok Content Posting API để chỉnh sửa hoặc gắn sản phẩm trước khi đăng.
              </p>
              {tiktok?.connected && tiktok.display_name && (
                <p className="mt-2 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                  Tài khoản đang liên kết: {tiktok.display_name}
                </p>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-2">
              {tiktok?.connected ? (
                <>
                  <button
                    className="btn-ghost text-xs"
                    disabled={connectTikTok.isPending}
                    onClick={() => connectTikTok.mutate()}
                  >
                    Kết nối lại
                  </button>
                  <button
                    className="btn-ghost text-xs text-rose-600 hover:border-rose-300 hover:bg-rose-50 dark:text-rose-400 dark:hover:border-rose-500/40 dark:hover:bg-rose-500/10"
                    disabled={disconnectTikTok.isPending}
                    onClick={() => disconnectTikTok.mutate()}
                  >
                    Ngắt kết nối
                  </button>
                </>
              ) : (
                <button
                  className="btn-primary"
                  disabled={!tiktok?.configured || connectTikTok.isPending}
                  onClick={() => connectTikTok.mutate()}
                >
                  {connectTikTok.isPending && <Spinner className="h-4 w-4" />}
                  {connectTikTok.isPending ? "Đang chuyển tới TikTok..." : "Kết nối tài khoản TikTok"}
                </button>
              )}
            </div>
          </div>

          {tiktokConnectedBanner && (
            <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm font-medium text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200">
              Đã kết nối OAuth. Bạn có thể gửi bản nháp từ trang kết quả.
            </div>
          )}
          {tiktokError && (
            <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-200">
              Lỗi kết nối TikTok: {tiktokError}
            </div>
          )}
          {tiktok && !tiktok.configured && (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
              Chưa có <code>TIKTOK_CLIENT_KEY</code> / <code>TIKTOK_CLIENT_SECRET</code> trong <code>.env</code>.
            </div>
          )}
        </section>

        {/* YouTube Cookies */}
        <section className="card mb-5 sm:mb-6">
          <h2 className="mb-2 text-base font-bold text-ink sm:text-lg">
            Tệp cookie tải video (YouTube)
          </h2>
          <p className="mb-3 text-xs leading-relaxed text-ink-soft sm:text-sm">
            Làm mới dữ liệu xác thực (cookie) từ trình duyệt đã đăng nhập (cần chạy{" "}
            <code className="break-all rounded bg-cream-soft px-1.5 py-0.5 text-[11px] text-ink sm:text-xs">
              python -m pipeline.infrastructure.browser_cookie_manager --setup
            </code>{" "}
            một lần trên máy tính trước). Dùng khi YouTube báo lỗi yêu cầu xác thực.
          </p>
          <button
            className="btn-ghost"
            disabled={refreshCookies.isPending}
            onClick={() => refreshCookies.mutate()}
          >
            {refreshCookies.isPending && <Spinner />}
            {refreshCookies.isPending
              ? "Đang làm mới dữ liệu xác thực..."
              : "Làm mới dữ liệu xác thực"}
          </button>
          {refreshMessage && <p className="mt-3 text-sm text-ink-soft">{refreshMessage}</p>}
        </section>

        {/* Stage Cache Cleanup */}
        <section className="card mb-5 sm:mb-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold text-ink sm:text-lg">
                  Bộ nhớ đệm trung gian (stage_cache)
                </h2>
                <span className="shrink-0 whitespace-nowrap rounded-full bg-cream-soft px-2.5 py-0.5 text-xs font-semibold text-ink">
                  {cacheLoading
                    ? "Đang tính..."
                    : `${formatBytes(stageCache?.reclaimable_bytes ?? 0)} có thể dọn`}
                </span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-ink-soft sm:text-sm">
                Xóa các tệp âm thanh/video trung gian (nhạc tách UVR, video khung 9:16 tạm, câu TTS
                đệm) của các tác vụ <strong>đã hoàn thành / lỗi</strong> để tiết kiệm ổ cứng. Giữ
                nguyên 100% video thành phẩm, lịch sử, bản dịch (AI viết caption) và các tác vụ đang
                chạy.
              </p>
              {stageCache && stageCache.job_count > 0 && (
                <p className="mt-1.5 text-xs text-ink-soft">
                  Hiện có <strong>{stageCache.file_count}</strong> tệp media đệm thuộc{" "}
                  <strong>{stageCache.job_count}</strong> tác vụ đã xong.
                </p>
              )}
            </div>

            <div className="shrink-0">
              <button
                type="button"
                className="btn-ghost"
                disabled={
                  cleanupCache.isPending ||
                  cacheLoading ||
                  (stageCache?.reclaimable_bytes ?? 0) === 0
                }
                onClick={() => {
                  if (
                    window.confirm(
                      `Giải phóng ${formatBytes(stageCache?.reclaimable_bytes ?? 0)} tệp media trung gian của các tác vụ đã xong? (Video thành phẩm và bản dịch vẫn giữ nguyên)`
                    )
                  ) {
                    cleanupCache.mutate();
                  }
                }}
              >
                {cleanupCache.isPending && <Spinner className="h-4 w-4" />}
                {cleanupCache.isPending ? "Đang dọn cache..." : "Dọn cache trung gian"}
              </button>
            </div>
          </div>
          {cacheMessage && (
            <p className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-medium text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200 sm:text-sm">
              {cacheMessage}
            </p>
          )}
        </section>

        {/* All Jobs: 10 latest per page, 2 per row */}
        <section ref={allJobsRef} className="card scroll-mt-20">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 sm:mb-4">
            <h2 className="text-base font-bold text-ink sm:text-lg">
              Toàn bộ tác vụ ({totalJobs})
            </h2>
            {totalJobs > 0 && (
              <span className="text-xs font-medium text-ink-soft">
                Trang {jobsPage.page}/{totalJobPages} · {JOBS_PAGE_SIZE} tác vụ / trang
              </span>
            )}
          </div>

          {jobsLoading && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {[0, 1, 2, 3].map((i) => (
                <div
                  key={i}
                  className="h-24 animate-pulse rounded-xl border border-line bg-cream-soft/80"
                />
              ))}
            </div>
          )}

          {!jobsLoading && jobs.length === 0 && (
            <p className="py-6 text-center text-sm text-ink-soft">Chưa có tác vụ nào.</p>
          )}

          {!jobsLoading && jobs.length > 0 && (
            <>
              <div
                className={
                  "grid grid-cols-1 gap-3 transition-opacity md:grid-cols-2 " +
                  (jobsFetching ? "opacity-75" : "opacity-100")
                }
              >
                {jobs.map((j) => {
                  const st = STATUS_STYLE[j.status] ?? STATUS_STYLE.queued;
                  return (
                    <Link
                      key={j.id}
                      to={`/studio/jobs/${j.id}`}
                      className="flex min-w-0 flex-col justify-between rounded-xl border border-line bg-cream-soft/60 p-3.5 transition hover:border-primary/50 hover:bg-surface hover:shadow-xs"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p
                          className="line-clamp-2 min-w-0 flex-1 break-words text-sm font-semibold text-ink"
                          title={j.filename}
                        >
                          {j.filename}
                        </p>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 ring-1 ring-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30">
                            v{j.current_version ?? 1}
                          </span>
                          <span
                            className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${st.badge}`}
                          >
                            <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
                            {STATUS_LABELS[j.status] ?? j.status}
                          </span>
                        </div>
                      </div>
                      <div className="mt-2.5 flex items-center justify-between gap-2 text-xs text-ink-soft">
                        <span className="truncate">{j.stage_label}</span>
                        <span className="shrink-0">
                          {new Date(j.created_at).toLocaleString("vi-VN")}
                        </span>
                      </div>
                    </Link>
                  );
                })}
              </div>

              <PaginationBar
                page={jobsPage.page}
                pageSize={JOBS_PAGE_SIZE}
                total={totalJobs}
                totalPages={totalJobPages}
                itemLabel="tác vụ"
                navLabel="Phân trang toàn bộ tác vụ"
                isFetching={jobsFetching}
                onPageChange={goToJobsPage}
              />
            </>
          )}
        </section>
      </main>
    </div>
  );
}
