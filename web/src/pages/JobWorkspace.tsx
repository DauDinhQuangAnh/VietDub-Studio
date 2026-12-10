import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import StageProgress from "../components/JobProgress";
import Spinner from "../components/Spinner";
import { api, ApiError, fileUrl } from "../lib/api_client";
import type { JobFilesOut, JobOut } from "../lib/api_models";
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
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [emailMessage, setEmailMessage] = useState<string | null>(null);

  const sendEmail = useMutation({
    mutationFn: () => api.post<{ sent_to: string }>(`/api/jobs/${id}/send-email`, {}),
    onSuccess: (result) => setEmailMessage(`Đã gửi đường dẫn tới ${result.sent_to}.`),
    onError: (err) =>
      setEmailMessage(err instanceof ApiError ? err.message : "Gửi thư điện tử thất bại."),
  });

  const { data: job } = useQuery({
    queryKey: ["job", id],
    queryFn: () => api.get<JobOut>(`/api/jobs/${id}`),
    refetchInterval: (query) =>
      query.state.data?.status === "queued" || query.state.data?.status === "running"
        ? 3000
        : false,
  });

  const { data: files } = useQuery({
    queryKey: ["job-files", id, job?.status],
    queryFn: () => api.get<JobFilesOut>(`/api/jobs/${id}/files`),
    enabled: job?.status === "done",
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
      const response = await fetch(fileUrl(id, name));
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
      <main className="mx-auto max-w-6xl px-4 py-7">
        <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <Link
              to="/studio"
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-soft transition hover:text-primary"
            >
              ← Quay lại bảng điều khiển
            </Link>
            <h1 className="mt-1.5 break-all text-2xl font-extrabold tracking-tight text-ink">
              {job.filename}
            </h1>
            <p className="mt-1 text-xs text-ink-soft">
              {STATUS_LABELS[job.status]} · Tạo lúc {new Date(job.created_at).toLocaleString("vi-VN")}
            </p>
          </div>
          {job.status === "done" && (
            <div className="flex shrink-0 gap-2">
              <Link to={`/studio/jobs/${id}/edit`} className="btn-ghost">
                Sửa phụ đề & Lồng tiếng lại
              </Link>
              {resultVideo && (
                <a href={fileUrl(id, resultVideo.name)} download className="btn-primary">
                  Tải video ({(resultVideo.size_bytes / 1024 / 1024).toFixed(1)} MB)
                </a>
              )}
            </div>
          )}
        </div>

        {(job.status === "queued" || job.status === "running") && (
          <StageProgress
            progress={job.progress}
            label={job.stage_label}
            stage={job.stage}
            status={job.status}
            variant="detail"
          />
        )}

        {job.error_message && (
          <div className="mb-6 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            {job.error_message}
          </div>
        )}

        {job.status === "done" && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left: Video Player */}
            <div className="lg:col-span-8">
              {resultVideo ? (
                <section className="overflow-hidden rounded-2xl border border-line bg-white shadow-card">
                  <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
                    <div>
                      <h2 className="text-sm font-bold text-ink">Video đã lồng tiếng</h2>
                      <p className="text-xs text-ink-soft">{resultVideo.name}</p>
                    </div>
                    <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200">
                      Sẵn sàng
                    </span>
                  </div>
                  <div className="bg-slate-950 p-2 sm:p-3">
                    <video
                      controls
                      className="aspect-video w-full rounded-xl bg-black"
                      src={fileUrl(id, resultVideo.name)}
                    />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-5 py-3.5">
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        className="btn-ghost px-3 py-1.5 text-xs"
                        disabled={isSaving}
                        onClick={() => saveVideoAs(resultVideo.name)}
                      >
                        {isSaving && <Spinner className="h-3 w-3" />}
                        {isSaving ? "Đang lưu..." : "Chọn vị trí lưu"}
                      </button>
                      <button
                        type="button"
                        className="btn-ghost px-3 py-1.5 text-xs"
                        disabled={sendEmail.isPending}
                        onClick={() => sendEmail.mutate()}
                      >
                        {sendEmail.isPending && <Spinner className="h-3 w-3" />}
                        {sendEmail.isPending ? "Đang gửi..." : "Gửi qua email"}
                      </button>
                    </div>
                    <a
                      href={fileUrl(id, resultVideo.name)}
                      download
                      className="btn-primary px-4 py-1.5 text-xs"
                    >
                      Tải MP4 ({(resultVideo.size_bytes / 1024 / 1024).toFixed(1)} MB)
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
            </div>

            {/* Right: Subtitle Groups & Quick Export */}
            <aside className="space-y-4 lg:col-span-4">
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
                              href={fileUrl(id, f.name)}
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
      </main>
    </div>
  );
}
