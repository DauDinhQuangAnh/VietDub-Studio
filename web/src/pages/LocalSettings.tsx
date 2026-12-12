import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import Spinner from "../components/Spinner";
import { api, ApiError } from "../lib/api_client";
import type { JobOut } from "../lib/api_models";
import { STATUS_LABELS } from "../lib/job_options";

type TikTokStatus = {
  configured: boolean;
  connected: boolean;
  display_name: string | null;
  avatar_url: string | null;
  scope?: string | null;
  redirect_uri: string;
};

export default function Admin() {
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [refreshMessage, setRefreshMessage] = useState<string | null>(null);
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

  const { data: jobs = [], isLoading: jobsLoading } = useQuery({
    queryKey: ["admin-jobs"],
    queryFn: () => api.get<JobOut[]>("/api/admin/jobs"),
    refetchInterval: 5000,
  });

  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl px-4 py-8">
        <h1 className="mb-6 text-2xl font-extrabold tracking-tight text-ink">Cài đặt & Kết nối</h1>

        {/* TikTok Auto-Publish Connection */}
        <section className="card mb-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <div className="flex items-center gap-2.5">
                <h2 className="text-lg font-bold text-ink">Kết nối TikTok (Đăng bài tự động)</h2>
                <span
                  className={
                    "rounded-full px-2.5 py-0.5 text-xs font-semibold " +
                    (tiktok?.connected
                      ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                      : "bg-slate-100 text-slate-600")
                  }
                >
                  {tiktok?.connected ? "Đã kết nối" : "Chưa kết nối"}
                </span>
              </div>
              <p className="mt-1 text-sm text-ink-soft">
                Ủy quyền qua TikTok Content Posting API (OAuth 2.0) để tự động đẩy video đã lồng tiếng vào Nháp hoặc Đăng trực tiếp lên kênh.
              </p>
              {tiktok?.connected && tiktok.display_name && (
                <p className="mt-2 text-xs font-semibold text-emerald-700">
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
                    className="btn-ghost text-xs text-rose-600 hover:border-rose-300 hover:bg-rose-50"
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
            <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm font-medium text-emerald-800">
              Kết nối tài khoản TikTok thành công! Bạn đã có thể bật tự động đăng hoặc bấm Đăng lên TikTok ở trang Xem kết quả.
            </div>
          )}
          {tiktokError && (
            <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800">
              Lỗi kết nối TikTok: {tiktokError}
            </div>
          )}
          {tiktok && !tiktok.configured && (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
              Chưa có <code>TIKTOK_CLIENT_KEY</code> / <code>TIKTOK_CLIENT_SECRET</code> trong <code>.env</code>.
            </div>
          )}
        </section>

        {/* YouTube Cookies */}
        <section className="card mb-6">
          <h2 className="mb-2 text-lg font-bold text-ink">Tệp cookie tải video (YouTube)</h2>
          <p className="mb-3 text-sm text-ink-soft">
            Làm mới dữ liệu xác thực (cookie) từ trình duyệt đã đăng nhập (cần chạy{" "}
            <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">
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

        {/* All Jobs */}
        <section className="card">
          <h2 className="mb-4 text-lg font-bold text-ink">Toàn bộ tác vụ ({jobs.length})</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-line text-xs uppercase text-ink-soft">
                  <th className="py-2.5 pr-4">Tệp</th>
                  <th className="py-2.5 pr-4">Trạng thái</th>
                  <th className="py-2.5 pr-4">Bước xử lý</th>
                  <th className="py-2.5">Tạo lúc</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id} className="border-b border-line/60">
                    <td className="max-w-xs truncate py-2.5 pr-4 font-medium" title={j.filename}>
                      <Link to={`/studio/jobs/${j.id}`} className="hover:text-primary">
                        {j.filename}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-4">{STATUS_LABELS[j.status] ?? j.status}</td>
                    <td className="py-2.5 pr-4 text-ink-soft">{j.stage_label}</td>
                    <td className="py-2.5 text-ink-soft">
                      {new Date(j.created_at).toLocaleString("vi-VN")}
                    </td>
                  </tr>
                ))}
                {jobsLoading && (
                  <tr>
                    <td colSpan={4} className="py-4 text-center text-ink-soft">
                      <span className="inline-flex items-center gap-2">
                        <Spinner /> Đang tải...
                      </span>
                    </td>
                  </tr>
                )}
                {!jobsLoading && jobs.length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-4 text-center text-ink-soft">
                      Chưa có tác vụ nào.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
