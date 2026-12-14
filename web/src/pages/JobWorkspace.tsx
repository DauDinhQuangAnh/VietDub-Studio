import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import JobConfigHistoryCard from "../components/JobConfigHistoryCard";
import StageProgress from "../components/JobProgress";
import JobStageLogs, { type JobLogsResponse } from "../components/JobStageLogs";
import QualityScorecard from "../components/QualityScorecard";
import Spinner from "../components/Spinner";
import { api, ApiError, fileUrl } from "../lib/api_client";
import type { JobConfigOut, JobFilesOut, JobOut, QualityReportOut } from "../lib/api_models";
import { STATUS_LABELS } from "../lib/job_options";

type SaveFileHandle = {
  createWritable: () => Promise<{
    write: (data: Blob) => Promise<void>;
    close: () => Promise<void>;
  }>;
};

declare global {
  interface Window {
    showSaveFilePicker?: (options?: {
      suggestedName?: string;
      types?: Array<{ description: string; accept: Record<string, string[]> }>;
    }) => Promise<SaveFileHandle>;
  }
}

export default function JobDetail() {
  const { id = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const rawVerParam = searchParams.get("version");
  const selectedVersion =
    rawVerParam && Number.isInteger(Number(rawVerParam)) && Number(rawVerParam) > 0
      ? Number(rawVerParam)
      : null;

  const setSelectedVersion = (v: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("version", String(v));
    setSearchParams(next, { replace: true });
  };
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [emailMessage, setEmailMessage] = useState<string | null>(null);
  const [tiktokCaption, setTiktokCaption] = useState("");
  const [tiktokMode, setTiktokMode] = useState<"inbox" | "direct">("inbox");
  const [tiktokPrivacy, setTiktokPrivacy] = useState<"SELF_ONLY" | "PUBLIC_TO_EVERYONE">("SELF_ONLY");
  const [tiktokVertical, setTiktokVertical] = useState(true);
  const [tiktokResult, setTiktokResult] = useState<string | null>(null);
  const [tiktokTaskId, setTiktokTaskId] = useState<string | null>(null);
  const [schedParts, setSchedParts] = useState<number>(3);
  const [schedInterval, setSchedInterval] = useState<number>(5);
  const [schedStyle, setSchedStyle] = useState<string>("tech");
  const [schedAt, setSchedAt] = useState<string>(() => {
    const d = new Date(Date.now() + 10 * 60_000);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  });
  const [schedMsg, setSchedMsg] = useState<string | null>(null);

  const { data: schedules = [], refetch: refetchSchedules } = useQuery({
    queryKey: ["schedules", id],
    queryFn: () =>
      api.get<
        Array<{
          id: string;
          part_label: string;
          scheduled_at: string;
          status: string;
          publish_id?: string | null;
          tiktok_status?: string | null;
        }>
      >(`/api/schedules?job_id=${id}`),
    refetchInterval: 10000,
  });

  const createSchedule = useMutation({
    mutationFn: () =>
      api.post<{ count: number }>(`/api/schedules/job/${id}`, {
        first_publish_at: new Date(schedAt).toISOString(),
        num_parts: schedParts,
        interval_minutes: schedInterval,
        mode: tiktokMode,
        privacy_level: tiktokPrivacy,
        convert_vertical: tiktokVertical,
        content_style: schedStyle,
      }),
    onSuccess: (res) => {
      setSchedMsg(`Đã chia & lên lịch tự động ${res.count} phần thành công!`);
      refetchSchedules();
    },
    onError: (err) =>
      setSchedMsg(err instanceof ApiError ? err.message : "Không tạo được lịch đăng."),
  });

  const { data: tiktokTask } = useQuery({
    queryKey: ["tiktok-task", tiktokTaskId],
    queryFn: () =>
      api.get<{
        task_id: string;
        status: "running" | "done" | "failed";
        progress: number;
        message: string;
        publish_id?: string | null;
        mode?: string;
        privacy_level?: string;
        error?: string | null;
      }>(`/api/tiktok/tasks/${tiktokTaskId}`),
    enabled: Boolean(tiktokTaskId),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1200 : false),
  });

  const { data: tiktokStatus } = useQuery({
    queryKey: ["tiktok-status"],
    queryFn: () =>
      api.get<{ configured: boolean; connected: boolean; display_name: string | null }>(
        "/api/tiktok/status"
      ),
  });

  const generateCaption = useMutation({
    mutationFn: () => api.post<{ caption: string }>(`/api/tiktok/jobs/${id}/caption`, {}),
    onSuccess: (res) => setTiktokCaption(res.caption),
    onError: (err) =>
      setTiktokResult(err instanceof ApiError ? err.message : "Không tạo được caption AI."),
  });

  const publishTikTok = useMutation({
    mutationFn: () =>
      api.post<{ task_id?: string; publish_id?: string; mode: string; privacy_level: string }>(
        `/api/tiktok/jobs/${id}/publish`,
        {
          title: tiktokCaption,
          mode: tiktokMode,
          privacy_level: tiktokPrivacy,
          convert_vertical: tiktokVertical,
        }
      ),
    onSuccess: (res) => {
      if (res.task_id) {
        setTiktokResult(null);
        setTiktokTaskId(res.task_id);
      } else {
        setTiktokResult(
          `Đã đẩy lên TikTok thành công! (Chế độ: ${res.mode === "inbox" ? "Hộp thư / Nháp" : res.privacy_level}, ID: ${res.publish_id})`
        );
      }
    },
    onError: (err) =>
      setTiktokResult(err instanceof ApiError ? err.message : "Đăng lên TikTok thất bại."),
  });

  const isPublishingTikTok =
    publishTikTok.isPending ||
    (Boolean(tiktokTaskId) && tiktokTask?.status !== "done" && tiktokTask?.status !== "failed");

  const sendEmail = useMutation({
    mutationFn: () => api.post<{ sent_to: string }>(`/api/jobs/${id}/send-email`, {}),
    onSuccess: (result) => setEmailMessage(`Đã gửi đường dẫn tới ${result.sent_to}.`),
    onError: (err) =>
      setEmailMessage(err instanceof ApiError ? err.message : "Gửi thư điện tử thất bại."),
  });

  const { data: job, refetch: refetchJob } = useQuery({
    queryKey: ["job", id],
    queryFn: () => api.get<JobOut>(`/api/jobs/${id}`),
    refetchInterval: (query) =>
      query.state.data?.status === "queued" || query.state.data?.status === "running"
        ? 3000
        : false,
  });

  const cancelJobMutation = useMutation({
    mutationFn: () => api.post<JobOut>(`/api/jobs/${id}/cancel`, {}),
    onSuccess: () => {
      void refetchJob();
    },
  });

  const activeVersion = job?.current_version ?? 1;
  const viewingVersion = selectedVersion ?? activeVersion;
  const isViewingLatest = viewingVersion === activeVersion;
  const isJobBusy = job?.status === "queued" || job?.status === "running";
  const versionQs = `?version=${viewingVersion}`;

  const { data: versionConfig } = useQuery({
    queryKey: ["job-config", id, viewingVersion],
    queryFn: () => api.get<JobConfigOut>(`/api/jobs/${id}/config${versionQs}`),
    enabled: Boolean(id),
    refetchInterval: isJobBusy ? 4000 : false,
  });

  const viewingVersionMeta = versionConfig?.versions?.find((v) => v.version === viewingVersion);
  const viewingStatus = isViewingLatest
    ? (job?.status ?? "queued")
    : (viewingVersionMeta?.status ?? "done");

  const { data: jobLogs } = useQuery({
    queryKey: ["job-logs", id, viewingVersion],
    queryFn: () => api.get<JobLogsResponse>(`/api/jobs/${id}/logs${versionQs}`),
    refetchInterval: () => (isViewingLatest && isJobBusy ? 2000 : false),
    enabled: Boolean(id),
  });

  const { data: files } = useQuery({
    queryKey: ["job-files", id, viewingVersion, viewingStatus],
    queryFn: () => api.get<JobFilesOut>(`/api/jobs/${id}/files${versionQs}`),
    enabled: viewingStatus === "done" || Boolean(viewingVersionMeta?.has_video),
  });

  const { data: qualityReport } = useQuery({
    queryKey: ["job-quality", id, viewingVersion, viewingStatus],
    queryFn: () => api.get<QualityReportOut>(`/api/jobs/${id}/quality${versionQs}`),
    enabled: viewingStatus === "done" || Boolean(viewingVersionMeta?.has_video),
    retry: false,
  });

  if (!job) {
    return (
      <div className="min-h-screen bg-cream">
        <NavBar />
        <main className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-10 text-ink-soft">
          <Spinner /> Đang tải dữ liệu tác vụ...
        </main>
      </div>
    );
  }

  const resultVideo = files?.videos.length
    ? [...files.videos].sort((a, b) => b.size_bytes - a.size_bytes)[0]
    : null;

  async function saveVideoAs(name: string) {
    if (!window.showSaveFilePicker) {
      setSaveMessage("Trình duyệt này không hỗ trợ chọn nơi lưu. Hãy dùng nút Tải video.");
      return;
    }

    setIsSaving(true);
    setSaveMessage(null);
    try {
      const handle = await window.showSaveFilePicker({
        suggestedName: name,
        types: [
          {
            description: "Tệp video",
            accept: { "video/mp4": [".mp4"], "video/x-matroska": [".mkv"] },
          },
        ],
      });
      const response = await fetch(fileUrl(id, name, viewingVersion), {
        headers: { "ngrok-skip-browser-warning": "true" },
      });
      if (!response.ok) throw new Error("Không tải được tệp kết quả.");
      const writable = await handle.createWritable();
      await writable.write(await response.blob());
      await writable.close();
      setSaveMessage("Đã lưu video vào vị trí bạn chọn.");
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setSaveMessage(err instanceof Error ? err.message : "Không lưu được video.");
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="min-h-screen bg-cream">
      <NavBar />
      <main className="mx-auto max-w-6xl px-3.5 py-5 sm:px-4 sm:py-7">
        <div className="mb-5 flex flex-col gap-3 sm:mb-6 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <Link
              to="/studio"
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-soft transition hover:text-primary"
            >
              ← Quay lại bảng điều khiển
            </Link>
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              <h1 className="break-words text-lg font-extrabold tracking-tight text-ink sm:text-2xl">
                {job.filename}
              </h1>
              <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-mono text-xs font-bold text-indigo-800 ring-1 ring-indigo-200">
                v{viewingVersion}
                {(job.version_count ?? 1) > 1 ? ` / ${job.version_count}` : ""}
              </span>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-soft">
              <span>
                {STATUS_LABELS[viewingStatus] ?? viewingStatus} · Tạo lúc{" "}
                {new Date(job.created_at).toLocaleString("vi-VN")}
              </span>
              {!isViewingLatest && (
                <button
                  type="button"
                  onClick={() => setSelectedVersion(activeVersion)}
                  className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-200"
                >
                  Đang xem bản cũ v{viewingVersion} · Quay lại mới nhất (v{activeVersion})
                </button>
              )}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:flex sm:shrink-0 sm:flex-wrap">
            {isJobBusy && (
              <button
                type="button"
                disabled={cancelJobMutation.isPending}
                onClick={() => cancelJobMutation.mutate()}
                className="col-span-2 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50 sm:col-span-1 sm:py-2"
              >
                {cancelJobMutation.isPending ? "Đang hủy..." : "🛑 Hủy tác vụ"}
              </button>
            )}
            <Link
              to={`/studio/new?fromJob=${encodeURIComponent(id)}&version=${viewingVersion}`}
              aria-disabled={isJobBusy}
              className={
                "btn-ghost whitespace-nowrap px-3 text-xs sm:px-3.5 sm:text-sm " +
                (viewingStatus !== "done" || !isViewingLatest ? "col-span-2 sm:col-span-1 " : "") +
                (isJobBusy ? "pointer-events-none opacity-50" : "")
              }
            >
              ✏️ Chỉnh → Tạo v{activeVersion + 1}
            </Link>
            {viewingStatus === "done" && (
              <>
                {isViewingLatest && (
                  <Link
                    to={`/studio/jobs/${id}/edit`}
                    className="btn-ghost whitespace-nowrap px-3 text-xs sm:px-3.5 sm:text-sm"
                  >
                    Sửa phụ đề
                  </Link>
                )}
                {resultVideo && (
                  <a
                    href={fileUrl(id, resultVideo.name, viewingVersion)}
                    download
                    className="btn-primary col-span-2 whitespace-nowrap text-xs sm:col-span-1 sm:text-sm"
                  >
                    Tải v{viewingVersion} ({(resultVideo.size_bytes / 1024 / 1024).toFixed(1)} MB)
                  </a>
                )}
              </>
            )}
          </div>
        </div>

        {/* Version Switcher Bar (when job has v1, v2, v3...) */}
        {(versionConfig?.versions?.length ?? 0) > 1 && (
          <div className="mb-5 flex flex-col gap-2 rounded-2xl border border-indigo-200/80 bg-white px-3.5 py-2.5 shadow-xs sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:px-4">
            <div className="no-scrollbar flex items-center gap-2 overflow-x-auto pb-0.5 sm:flex-wrap sm:overflow-visible sm:pb-0">
              <span className="shrink-0 text-xs font-bold text-ink-soft">Phiên bản:</span>
              {versionConfig!.versions.map((ver) => {
                const active = ver.version === viewingVersion;
                return (
                  <button
                    key={ver.version}
                    type="button"
                    onClick={() => setSelectedVersion(ver.version)}
                    className={
                      "inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition " +
                      (active
                        ? "bg-indigo-600 text-white shadow-xs"
                        : "bg-slate-100 text-ink hover:bg-indigo-50 hover:text-indigo-800")
                    }
                  >
                    <span className="font-mono">v{ver.version}</span>
                    {ver.is_latest && (
                      <span
                        className={
                          "rounded px-1 text-[10px] " +
                          (active ? "bg-white/20 text-white" : "bg-emerald-100 text-emerald-800")
                        }
                      >
                        Mới nhất
                      </span>
                    )}
                    {ver.quality_score != null && (
                      <span
                        className={
                          "font-mono text-[10px] " +
                          (active ? "text-indigo-100" : "text-ink-soft")
                        }
                      >
                        {ver.quality_score}đ
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
            <span className="text-[11px] text-ink-soft">
              Tất cả phiên bản nằm gọn trong cùng 1 tác vụ
            </span>
          </div>
        )}

        {isViewingLatest && isJobBusy && (
          <StageProgress
            progress={job.progress}
            label={job.stage_label}
            stage={job.stage}
            status={job.status}
            variant="detail"
          />
        )}

        <JobStageLogs
          data={jobLogs}
          isRunning={isViewingLatest && isJobBusy}
          currentStage={job.stage}
          defaultExpanded={viewingStatus !== "done"}
        />

        {isViewingLatest && job.error_message && (
          <div className="mb-6 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            {job.error_message}
          </div>
        )}

        {(viewingStatus === "done" || Boolean(viewingVersionMeta?.has_video)) && (
          <div className="grid grid-cols-1 gap-5 sm:gap-6 lg:grid-cols-12">
            {/* Left: Video Player */}
            <div className="min-w-0 lg:col-span-8">
              {resultVideo ? (
                <section className="overflow-hidden rounded-2xl border border-line bg-white shadow-card">
                  <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3.5 sm:px-5">
                    <div className="min-w-0">
                      <h2 className="text-sm font-bold text-ink">
                        Video đã lồng tiếng — Phiên bản v{viewingVersion}
                      </h2>
                      <p className="truncate text-xs text-ink-soft">{resultVideo.name}</p>
                    </div>
                    <span className="shrink-0 whitespace-nowrap rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200">
                      Sẵn sàng
                    </span>
                  </div>
                  <div className="bg-slate-950 p-2 sm:p-3">
                    <video
                      key={`${id}-v${viewingVersion}-${resultVideo.name}`}
                      controls
                      playsInline
                      preload="metadata"
                      className="aspect-video w-full rounded-xl bg-black"
                      src={fileUrl(id, resultVideo.name, viewingVersion)}
                    />
                  </div>
                  <div className="flex flex-col gap-2.5 border-t border-line px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5 sm:py-3.5">
                    <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
                      <button
                        type="button"
                        className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs"
                        disabled={isSaving}
                        onClick={() => saveVideoAs(resultVideo.name)}
                      >
                        {isSaving && <Spinner className="h-3 w-3" />}
                        {isSaving ? "Đang lưu..." : "Chọn vị trí lưu"}
                      </button>
                      <button
                        type="button"
                        className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs"
                        disabled={sendEmail.isPending}
                        onClick={() => sendEmail.mutate()}
                      >
                        {sendEmail.isPending && <Spinner className="h-3 w-3" />}
                        {sendEmail.isPending ? "Đang gửi..." : "Gửi qua email"}
                      </button>
                    </div>
                    <a
                      href={fileUrl(id, resultVideo.name, viewingVersion)}
                      download
                      className="btn-primary w-full whitespace-nowrap px-4 py-2 text-xs sm:w-auto sm:py-1.5"
                    >
                      Tải MP4 v{viewingVersion} ({(resultVideo.size_bytes / 1024 / 1024).toFixed(1)} MB)
                    </a>
                  </div>
                  {(saveMessage || emailMessage) && (
                    <div className="border-t border-line bg-slate-50 px-5 py-2.5 text-xs text-ink-soft">
                      {saveMessage && <p>{saveMessage}</p>}
                      {emailMessage && <p>{emailMessage}</p>}
                    </div>
                  )}
                </section>
              ) : (
                <div className="card flex items-center justify-between gap-3 text-sm text-ink-soft">
                  Chưa tìm thấy video kết quả.
                  <Link to={`/studio/jobs/${id}/edit`} className="btn-ghost shrink-0">
                    Mở trình chỉnh sửa
                  </Link>
                </div>
              )}

              {qualityReport?.available && <QualityScorecard report={qualityReport} />}

              <div className="mt-6">
                <JobConfigHistoryCard
                  jobId={id}
                  selectedVersion={viewingVersion}
                  onSelectVersion={setSelectedVersion}
                  isJobBusy={isJobBusy}
                />
              </div>
            </div>

            {/* Right: TikTok Publish + Subtitle Groups */}
            <aside className="min-w-0 space-y-4 lg:col-span-4">
              <div className="card min-w-0">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="shrink-0 text-sm font-bold text-ink">Đăng lên TikTok</h2>
                  <span
                    className={
                      "max-w-[60%] truncate rounded-full px-2.5 py-0.5 text-[11px] font-semibold " +
                      (tiktokStatus?.connected
                        ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                        : "bg-slate-100 text-slate-600")
                    }
                  >
                    {tiktokStatus?.connected ? tiktokStatus.display_name || "Đã kết nối" : "Chưa kết nối"}
                  </span>
                </div>

                {!tiktokStatus?.connected ? (
                  <div className="mt-3 rounded-xl border border-line bg-slate-50 p-3 text-xs text-ink-soft">
                    <p>Kết nối tài khoản TikTok để đẩy video tự động vào Nháp hoặc Đăng trực tiếp.</p>
                    <Link to="/admin" className="btn-primary mt-2.5 w-full py-2 text-xs">
                      Đi tới Cài đặt kết nối TikTok
                    </Link>
                  </div>
                ) : (
                  <div className="mt-3 space-y-3">
                    <div>
                      <div className="mb-1 flex items-center justify-between">
                        <label className="text-xs font-semibold text-ink-soft">Caption & Hashtag</label>
                        <button
                          type="button"
                          disabled={generateCaption.isPending}
                          onClick={() => generateCaption.mutate()}
                          className="text-xs font-semibold text-primary hover:underline disabled:opacity-50"
                        >
                          {generateCaption.isPending ? "Đang viết..." : "✨ AI tự viết"}
                        </button>
                      </div>
                      <textarea
                        rows={3}
                        value={tiktokCaption}
                        onChange={(e) => setTiktokCaption(e.target.value)}
                        placeholder="Để trống AI sẽ tự tạo caption + hashtag từ phụ đề tiếng Việt..."
                        className="input text-base sm:text-xs"
                      />
                    </div>

                    <div
                      className={
                        "grid gap-2 " +
                        (tiktokMode === "direct" ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1")
                      }
                    >
                      <select
                        value={tiktokMode}
                        onChange={(e) => setTiktokMode(e.target.value as "inbox" | "direct")}
                        className="input py-2 text-base sm:text-xs"
                      >
                        <option value="inbox">Gửi vào Nháp (Inbox)</option>
                        <option value="direct">Đăng trực tiếp</option>
                      </select>
                      {tiktokMode === "direct" && (
                        <select
                          value={tiktokPrivacy}
                          onChange={(e) =>
                            setTiktokPrivacy(e.target.value as "SELF_ONLY" | "PUBLIC_TO_EVERYONE")
                          }
                          className="input py-2 text-base sm:text-xs"
                        >
                          <option value="SELF_ONLY">Riêng tư (Sandbox)</option>
                          <option value="PUBLIC_TO_EVERYONE">Công khai</option>
                        </select>
                      )}
                    </div>

                    <label className="flex cursor-pointer items-center gap-2 text-xs text-ink">
                      <input
                        type="checkbox"
                        checked={tiktokVertical}
                        onChange={(e) => setTiktokVertical(e.target.checked)}
                        className="h-4 w-4 rounded border-line text-primary focus:ring-primary"
                      />
                      <span>Chuyển sang khung dọc 9:16 (nền mờ cho TikTok)</span>
                    </label>

                    <button
                      type="button"
                      disabled={isPublishingTikTok || !resultVideo}
                      onClick={() => publishTikTok.mutate()}
                      className="btn-primary w-full py-2.5 text-xs"
                    >
                      {isPublishingTikTok && <Spinner className="h-3.5 w-3.5" />}
                      {isPublishingTikTok
                        ? `${tiktokTask?.progress ?? 5}% · Đang xử lý đăng TikTok...`
                        : "Đăng lên TikTok ngay"}
                    </button>

                    {tiktokTask && (
                      <div
                        className={
                          "rounded-xl border p-2.5 text-xs leading-relaxed " +
                          (tiktokTask.status === "done"
                            ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                            : tiktokTask.status === "failed"
                              ? "border-red-200 bg-red-50 text-red-900"
                              : "border-orange-200 bg-orange-50/70 text-ink")
                        }
                      >
                        <div className="flex items-center justify-between gap-2 font-semibold">
                          <span>{tiktokTask.message}</span>
                          <span className="shrink-0 font-mono text-[11px]">
                            {tiktokTask.progress}%
                          </span>
                        </div>
                        {tiktokTask.status === "running" && (
                          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-orange-200/70">
                            <div
                              className="h-full rounded-full bg-primary transition-all duration-300"
                              style={{ width: `${Math.max(8, tiktokTask.progress)}%` }}
                            />
                          </div>
                        )}
                      </div>
                    )}

                    {tiktokResult && !tiktokTask && (
                      <p className="rounded-xl bg-slate-50 p-2.5 text-xs leading-relaxed text-ink">
                        {tiktokResult}
                      </p>
                    )}

                    <div className="mt-3 border-t border-line pt-3">
                      <h3 className="text-xs font-bold text-ink">
                        Chia phần & Hẹn giờ đăng tự động
                      </h3>
                      <p className="mt-0.5 text-[11px] text-ink-soft">
                        Tự cắt theo đúng ranh giới câu (vd. 10p → 2 phần × 5p) và tự đăng đúng giờ.
                      </p>
                      <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <select
                          value={schedParts}
                          onChange={(e) => setSchedParts(Number(e.target.value))}
                          className="input py-2 text-base sm:py-1.5 sm:text-xs"
                        >
                          <option value={1}>Giữ nguyên 1 phần</option>
                          <option value={2}>Chia 2 phần (Phần 1/2, 2/2)</option>
                          <option value={3}>Chia 3 phần</option>
                        </select>
                        <select
                          value={schedInterval}
                          onChange={(e) => setSchedInterval(Number(e.target.value))}
                          className="input py-2 text-base sm:py-1.5 sm:text-xs"
                        >
                          <option value={5}>Cách nhau 5 phút (Test nhanh)</option>
                          <option value={15}>Cách nhau 15 phút</option>
                          <option value={30}>Cách nhau 30 phút</option>
                          <option value={120}>Cách nhau 2 giờ</option>
                          <option value={360}>Cách nhau 6 giờ</option>
                          <option value={1440}>Cách nhau 1 ngày</option>
                        </select>
                      </div>
                      <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <input
                          type="datetime-local"
                          value={schedAt}
                          onChange={(e) => setSchedAt(e.target.value)}
                          className="input py-2 text-base sm:py-1.5 sm:text-xs"
                        />
                        <select
                          value={schedStyle}
                          onChange={(e) => setSchedStyle(e.target.value)}
                          className="input py-2 text-base sm:py-1.5 sm:text-xs"
                        >
                          <option value="lifestyle">Chủ đề Đời sống</option>
                          <option value="info">Thông tin / Kiến thức</option>
                          <option value="tech">Công nghệ / AI</option>
                          <option value="general">Đa chủ đề</option>
                        </select>
                      </div>
                      <button
                        type="button"
                        disabled={createSchedule.isPending || !resultVideo}
                        onClick={() => createSchedule.mutate()}
                        className="btn-ghost mt-2 w-full py-2 text-xs font-semibold"
                      >
                        {createSchedule.isPending
                          ? "Đang chia video & tạo lịch..."
                          : `Hẹn giờ đăng (${schedParts} phần)`}
                      </button>
                      {schedMsg && (
                        <p className="mt-2 rounded-lg bg-emerald-50 px-2.5 py-1.5 text-[11px] font-medium text-emerald-800">
                          {schedMsg}
                        </p>
                      )}
                      {schedules.length > 0 && (
                        <div className="mt-2 space-y-1.5">
                          {schedules.map((sc) => (
                            <div
                              key={sc.id}
                              className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px]"
                            >
                              <span className="min-w-0 truncate font-semibold text-ink">
                                {sc.part_label || "1 phần"} ·{" "}
                                {new Date(sc.scheduled_at).toLocaleString("vi-VN", {
                                  hour: "2-digit",
                                  minute: "2-digit",
                                  day: "2-digit",
                                  month: "2-digit",
                                })}
                              </span>
                              <span className="shrink-0 whitespace-nowrap rounded-full bg-white px-2 py-0.5 font-semibold text-slate-700 ring-1 ring-line">
                                {sc.status === "done"
                                  ? "✓ Đã đăng"
                                  : sc.status === "running"
                                    ? "Đang đăng"
                                    : sc.status === "failed"
                                      ? "Lỗi"
                                      : "Chờ đến giờ"}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              <div className="card">
                <h2 className="text-sm font-bold text-ink">Phụ đề & Tệp xuất</h2>
                <p className="mt-0.5 text-xs text-ink-soft">
                  Tải nhanh các định dạng phụ đề đã đồng bộ thời gian.
                </p>

                {files?.subtitles?.length ? (
                  <div className="mt-4 space-y-4">
                    {files.subtitles.map((group) => (
                      <div
                        key={group.language}
                        className="rounded-xl border border-line bg-slate-50/70 p-3.5"
                      >
                        <div className="mb-2 flex items-center justify-between">
                          <span className="text-xs font-bold text-ink">{group.label}</span>
                          <span className="rounded-md bg-white px-2 py-0.5 text-[11px] font-semibold uppercase text-ink-soft ring-1 ring-line">
                            {group.language}
                          </span>
                        </div>
                        {group.preview_text && (
                          <p className="mb-3 line-clamp-4 whitespace-pre-line rounded-lg bg-white p-2.5 text-xs leading-relaxed text-slate-600 ring-1 ring-line/70">
                            {group.preview_text}
                          </p>
                        )}
                        <div className="flex flex-wrap gap-1.5">
                          {group.files.map((f) => (
                            <a
                              key={f.name}
                              href={fileUrl(id, f.name, viewingVersion)}
                              download
                              className="rounded-lg border border-line bg-white px-2.5 py-1 text-[11px] font-semibold uppercase text-ink transition hover:border-primary hover:text-primary"
                            >
                              {f.format}
                            </a>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-4 text-xs text-ink-soft">Chưa có tệp phụ đề.</p>
                )}
              </div>
            </aside>
          </div>
        )}
        {viewingStatus !== "done" && !viewingVersionMeta?.has_video && (
          <div className="mt-6">
            <JobConfigHistoryCard
              jobId={id}
              selectedVersion={viewingVersion}
              onSelectVersion={setSelectedVersion}
              isJobBusy={isJobBusy}
            />
          </div>
        )}
      </main>
    </div>
  );
}
