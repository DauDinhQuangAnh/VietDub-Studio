import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, useRef } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import JobConfigHistoryCard from "../components/JobConfigHistoryCard";
import StageProgress from "../components/JobProgress";
import JobStageLogs, { type JobLogsResponse } from "../components/JobStageLogs";

import Spinner from "../components/Spinner";
import { api, ApiError, fileUrl } from "../lib/api_client";
import type { JobConfigOut, JobFilesOut, JobOut, QualityReportOut } from "../lib/api_models";
import { STATUS_LABELS } from "../lib/job_options";

import VersionSwitcher from "../features/workspace/VersionSwitcher";
import Player from "../features/workspace/Player";
import Publishing from "../features/workspace/Publishing";
import Downloads from "../features/workspace/Downloads";

function useWorkspace() {
  const { id = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const rawVerParam = searchParams.get("version");
  const selectedVersion =
    rawVerParam && Number.isInteger(Number(rawVerParam)) && Number(rawVerParam) > 0
      ? Number(rawVerParam)
      : null;

  const setSelectedVersion = (v: number) => {
    selectFile("");
    const next = new URLSearchParams(searchParams);
    next.set("version", String(v));
    setSearchParams(next, { replace: true });
  };
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [tiktokCaption, setTiktokCaption] = useState("");
  const [captionSafety, setCaptionSafety] = useState<{
    level: "safe" | "caution" | "high_risk";
    warnings: { code: string; severity: string; label: string; message: string }[];
  } | null>(null);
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
          version?: number;
          mode?: string;
          part_label: string;
          scheduled_at: string;
          status: string;
          publish_id?: string | null;
          tiktok_status?: string | null;
        }>
      >(`/api/schedules?job_id=${id}`),
    refetchInterval: (q) =>
      q.state.data?.some((x) => ["pending", "processing", "running"].includes(x.status))
        ? 10000
        : 30000,
  });

  const cancelSchedule = useMutation({
    mutationFn: (sid: string) => api.del("/api/schedules/" + sid),
    onSuccess: () => refetchSchedules(),
  });
  const createSchedule = useMutation({
    mutationFn: () =>
      api.post<{ count: number }>(`/api/schedules/job/${id}`, {
        first_publish_at: new Date(schedAt).toISOString(),
        num_parts: schedParts,
        interval_minutes: schedInterval,
        version: viewingVersion,
        filename: resultVideo?.name,
        mode: "inbox",
        privacy_level: "SELF_ONLY",
        convert_vertical: true,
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
        status: "pending" | "running" | "processing" | "unknown" | "done" | "failed";
        progress: number;
        message: string;
        publish_id?: string | null;
        mode?: string;
        privacy_level?: string;
        error?: string | null;
      }>(`/api/tiktok/tasks/${tiktokTaskId}`),
    enabled: Boolean(tiktokTaskId),
    refetchInterval: (query) =>
      ["pending", "running", "processing", "unknown"].includes(query.state.data?.status ?? "")
        ? 3000
        : false,
  });

  const { data: tiktokStatus } = useQuery({
    queryKey: ["tiktok-status"],
    queryFn: () =>
      api.get<{ configured: boolean; connected: boolean; display_name: string | null }>(
        "/api/tiktok/status",
      ),
  });

  const currentVideo = useRef("");
  const generateCaption = useMutation({
    mutationFn: (_selection: string) =>
      api.post<{
        caption: string;
        safety?: {
          level: "safe" | "caution" | "high_risk";
          warnings: { code: string; severity: string; label: string; message: string }[];
        };
      }>(`/api/tiktok/jobs/${id}/caption`, {
        version: viewingVersion,
        filename: resultVideo?.name,
      }),
    onSuccess: (res, selection) => {
      if (currentVideo.current !== selection) return;
      setTiktokCaption(res.caption);
      setCaptionSafety(res.safety ?? null);
    },
    onError: (err) =>
      setTiktokResult(err instanceof ApiError ? err.message : "Không tạo được caption AI."),
  });

  const publishTikTok = useMutation({
    mutationFn: () =>
      api.post<{ task_id?: string; publish_id?: string; mode: string; privacy_level: string }>(
        `/api/tiktok/jobs/${id}/publish`,
        {
          title: tiktokCaption,
          version: viewingVersion,
          filename: resultVideo?.name,
          mode: "inbox",
          privacy_level: "SELF_ONLY",
          convert_vertical: true,
        },
      ),
    onSuccess: (res) => {
      void refetchSchedules();
      if (res.task_id) {
        setTiktokResult(null);
        setTiktokTaskId(res.task_id);
      } else {
        setTiktokResult(
          `Đã đẩy lên TikTok thành công! (Chế độ: ${res.mode === "inbox" ? "Hộp thư / Nháp" : res.privacy_level}, ID: ${res.publish_id})`,
        );
      }
    },
    onError: (err) =>
      setTiktokResult(err instanceof ApiError ? err.message : "Đăng lên TikTok thất bại."),
  });

  const isPublishingTikTok =
    publishTikTok.isPending ||
    (Boolean(tiktokTaskId) && tiktokTask?.status !== "done" && tiktokTask?.status !== "failed");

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
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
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
    enabled:
      viewingStatus === "done" ||
      viewingStatus === "failed" ||
      Boolean(viewingVersionMeta?.has_video),
  });

  const { data: qualityReport } = useQuery({
    queryKey: ["job-quality", id, viewingVersion, viewingStatus],
    queryFn: () => api.get<QualityReportOut>(`/api/jobs/${id}/quality${versionQs}`),
    enabled: viewingStatus === "done" || Boolean(viewingVersionMeta?.has_video),
    retry: false,
  });

  const [choice, setChoice] = useState("");
  const resultVideo = files?.videos.find((v) => v.name === choice) ?? files?.videos[0] ?? null;
  const videoKey = JSON.stringify([id, viewingVersion, resultVideo?.name]);
  useEffect(() => {
    currentVideo.current = videoKey;
    setTiktokCaption("");
    setCaptionSafety(null);
    setTiktokResult(null);
  }, [videoKey]);

  function selectFile(name: string) {
    setChoice(name);
    setTiktokCaption("");
    setCaptionSafety(null);
    setTiktokResult(null);
    setTiktokTaskId(null);
    setSchedMsg(null);
  }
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

  return {
    selectFile,
    videoKey,
    cancelSchedule,
    activeVersion,
    cancelJobMutation,
    createSchedule,
    files,
    captionSafety,
    generateCaption,
    id,
    isJobBusy,
    isPublishingTikTok,
    isSaving,
    isViewingLatest,
    job,
    jobLogs,
    publishTikTok,
    qualityReport,
    resultVideo,
    saveMessage,
    saveVideoAs,
    schedAt,
    schedInterval,
    schedMsg,
    schedParts,
    schedStyle,
    schedules,
    selectedVersion,
    setSchedAt,
    setSchedInterval,
    setSchedParts,
    setSchedStyle,
    setSelectedVersion,
    setTiktokCaption,
    tiktokCaption,
    tiktokResult,
    tiktokStatus,
    tiktokTask,
    versionConfig,
    viewingStatus,
    viewingVersion,
    viewingVersionMeta,
  };
}
export type WorkspaceState = ReturnType<typeof useWorkspace>;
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
  const state = useWorkspace();
  const {
    activeVersion,
    cancelJobMutation,
    id,
    isJobBusy,
    isViewingLatest,
    job,
    jobLogs,
    resultVideo,
    setSelectedVersion,
    viewingStatus,
    viewingVersion,
    viewingVersionMeta,
  } = state;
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
              <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-mono text-xs font-bold text-indigo-800 ring-1 ring-indigo-200 dark:bg-indigo-500/20 dark:text-indigo-300 dark:ring-indigo-500/35">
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
                  className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-200 dark:bg-amber-500/20 dark:text-amber-200 dark:hover:bg-amber-500/30"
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
                className="col-span-2 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300 dark:hover:bg-rose-500/25 sm:col-span-1 sm:py-2"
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
                {!isJobBusy && (
                  <Link
                    to={"/studio/jobs/" + id + "/edit?version=" + viewingVersion}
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
        <VersionSwitcher state={state} />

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
          <div className="mb-6 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
            {job.error_message}
          </div>
        )}

        {(viewingStatus === "done" || Boolean(viewingVersionMeta?.has_video)) && (
          <div className="grid grid-cols-1 gap-5 sm:gap-6 lg:grid-cols-12">
            {/* Left: Video Player */}
            <Player state={state} />

            {/* Right: TikTok Publish + Subtitle Groups */}
            <aside className="min-w-0 space-y-4 lg:col-span-4">
              <Publishing state={state} />

              <Downloads state={state} />
            </aside>
          </div>
        )}
        {viewingStatus === "failed" && state.files?.subtitles.length ? (
          <Downloads state={state} />
        ) : null}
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
