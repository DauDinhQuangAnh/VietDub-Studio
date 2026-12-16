import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import Spinner from "./Spinner";
import { hookOf, hookSummary, hookSummaryFromConfig } from "../features/creation/hook";
import { api, ApiError } from "../lib/api_client";
import type { JobConfigOut, JobOut } from "../lib/api_models";
import {
  animationDisplayName,
  languageName,
  PRONUNCIATION_DOMAIN_CHOICES,
  renderQualityLabel,
  STATUS_LABELS,
  voiceDisplayName,
} from "../lib/job_options";

interface Props {
  jobId: string;
  selectedVersion?: number | null;
  onSelectVersion?: (version: number) => void;
  isJobBusy?: boolean;
}

function parsePairLines(raw?: string): Array<{ left: string; right: string }> {
  if (!raw?.trim()) return [];
  return raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.includes("="))
    .map((line) => {
      const idx = line.indexOf("=");
      return { left: line.slice(0, idx).trim(), right: line.slice(idx + 1).trim() };
    })
    .filter((p) => p.left && p.right);
}

export default function JobConfigHistoryCard({
  jobId,
  selectedVersion = null,
  onSelectVersion,
  isJobBusy = false,
}: Props) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [showRawJson, setShowRawJson] = useState(false);
  const [showGlossary, setShowGlossary] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [rerunError, setRerunError] = useState<string | null>(null);

  const { data: config, isLoading } = useQuery({
    queryKey: ["job-config", jobId, selectedVersion ?? "latest"],
    queryFn: () =>
      api.get<JobConfigOut>(
        `/api/jobs/${jobId}/config${selectedVersion ? `?version=${selectedVersion}` : ""}`
      ),
    enabled: Boolean(jobId),
  });

  const rerunExact = useMutation({
    mutationFn: () => api.post<JobOut>(`/api/jobs/${jobId}/rerun`+(selectedVersion?"?version="+selectedVersion:""), {}),
    onMutate: () => setRerunError(null),
    onSuccess: (updatedJob) => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["job", jobId] });
      queryClient.invalidateQueries({ queryKey: ["job-config", jobId] });
      if (onSelectVersion && updatedJob.current_version) {
        onSelectVersion(updatedJob.current_version);
      } else {
        navigate(`/studio/jobs/${updatedJob.id}`);
      }
    },
    onError: (err) => {
      setRerunError(err instanceof ApiError ? err.message : "Không thể chạy lại tác vụ này.");
    },
  });

  const copyText = async (key: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  if (isLoading) {
    return (
      <section className="card animate-pulse">
        <div className="h-5 w-56 rounded bg-cream-dark" />
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="h-24 rounded-xl bg-cream-soft" />
          <div className="h-24 rounded-xl bg-cream-soft" />
        </div>
      </section>
    );
  }

  if (!config || !config.available || !config.options) {
    return (
      <section className="card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold text-ink">Lịch sử cấu hình video</h2>
            <p className="mt-0.5 text-xs text-ink-soft">
              Tác vụ này không có tệp lưu cấu hình <code>job_config.json</code> (được tạo từ phiên bản cũ).
            </p>
          </div>
          <Link to="/studio/new" className="btn-ghost px-3 py-1.5 text-xs">
            + Tạo tác vụ mới
          </Link>
        </div>
      </section>
    );
  }

  const opts = config.options;
  const style = opts.subtitle?.style;
  const domains = opts.translation?.pronunciation_domains ?? [];
  const domainMeta = domains.map((id) => {
    const found = PRONUNCIATION_DOMAIN_CHOICES.find((d) => d.id === id);
    return found ? `${found.icon} ${found.label}` : id;
  });
  const glossaryPairs = parsePairLines(opts.translation?.glossary);
  const pronPairs = parsePairLines(opts.translation?.pronunciation);
  const fontStyles: string[] = [];
  if (style?.font_weight === "bold") fontStyles.push("Đậm (B)");
  else if (style?.font_weight === "normal") fontStyles.push("Thường");
  else fontStyles.push("Tự động theo hiệu ứng");
  if (style?.italic) fontStyles.push("Nghiêng (I)");
  if (style?.uppercase) fontStyles.push("IN HOA (AA)");

  const curVer = config.current_version ?? 1;
  const activeVer = config.active_version ?? curVer;
  const nextVer = activeVer + 1;
  const editUrl = `/studio/new?fromJob=${encodeURIComponent(jobId)}&version=${curVer}`;

  return (
    <section className="card min-w-0 space-y-4 sm:space-y-5">
      {/* Header + Primary Actions */}
      <div className="flex flex-col gap-3 border-b border-line pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-extrabold text-ink">
              Cấu hình đã dùng — Phiên bản v{curVer}
            </h2>
            <span className="shrink-0 whitespace-nowrap rounded-full bg-indigo-50 px-2.5 py-0.5 font-mono text-[11px] font-bold text-indigo-700 ring-1 ring-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30">
              v{curVer} / {config.versions.length}
            </span>
          </div>
          <p className="mt-0.5 text-xs leading-relaxed text-ink-soft">
            Mọi thông số giọng đọc, dịch thuật, phông chữ, hiệu ứng phụ đề và âm thanh của v{curVer} được lưu riêng — bấm chỉnh sẽ tạo <strong>v{nextVer} ngay trong cùng tác vụ này</strong>.
          </p>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:flex sm:shrink-0 sm:flex-wrap sm:items-center">
          <Link
            to={editUrl}
            aria-disabled={isJobBusy}
            className={
              "btn-primary col-span-2 whitespace-nowrap px-3.5 py-2 text-xs sm:col-span-1 " +
              (isJobBusy ? "pointer-events-none opacity-50" : "")
            }
          >
            ✏️ Chỉnh cấu hình → Tạo v{nextVer}
          </Link>
          <button
            type="button"
            disabled={isJobBusy || rerunExact.isPending || !config.can_reuse_source}
            onClick={() => rerunExact.mutate()}
            title={
              config.can_reuse_source
                ? `Chạy lại đúng nguyên cấu hình hiện tại thành v${nextVer}`
                : "Không còn tệp nguồn gốc để chạy lại trực tiếp"
            }
            className="btn-ghost whitespace-nowrap px-3 py-2 text-xs"
          >
            {rerunExact.isPending && <Spinner className="h-3.5 w-3.5" />}
            ↻ Chạy lại (v{nextVer})
          </button>
          <button
            type="button"
            onClick={() => setShowRawJson((v) => !v)}
            className="btn-ghost whitespace-nowrap px-2.5 py-2 text-xs text-ink-soft"
          >
            {showRawJson ? "Ẩn JSON" : "{ } JSON"}
          </button>
        </div>
      </div>

      {rerunError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-200">
          {rerunError}
        </div>
      )}

      {!config.can_reuse_source && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
          Tệp nguồn tải lên ban đầu không còn lưu trên máy. Bạn vẫn có thể bấm{" "}
          <strong>Chỉnh cấu hình & Tạo lại</strong> để giữ nguyên toàn bộ cài đặt giọng đọc / phụ đề và chỉ cần chọn lại tệp video ở Bước 1.
        </div>
      )}

      {/* Structured 6-Section Config Breakdown Grid */}
      <div className="grid grid-cols-1 gap-3 sm:gap-3.5 md:grid-cols-2">
        {/* 1. Source & Engine */}
        <div className="min-w-0 rounded-xl border border-line bg-cream-soft/60 p-3 sm:p-4">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">
              1. Nguồn & Động cơ xử lý
            </span>
            <Link
              to={`${editUrl}&step=source`}
              className="shrink-0 whitespace-nowrap text-[11px] font-semibold text-primary hover:underline"
            >
              Chỉnh bước này →
            </Link>
          </div>
          <dl className="space-y-1.5 text-xs">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Động cơ AI:</dt>
              <dd className="min-w-0 break-words text-right font-semibold text-ink">
                {opts.execution_mode === "GPU_LOCAL"
                  ? "🖥️ GPU trên máy (Local)"
                  : "⚡ Cloud Free API (Groq + Gemini)"}
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Loại nguồn:</dt>
              <dd className="min-w-0 break-words text-right font-semibold text-ink">
                {config.source_mode === "download"
                  ? `Tải từ URL (${opts.source?.download?.quality || "best"})`
                  : config.source_file_exists
                    ? "Tệp tải lên (còn tệp gốc)"
                    : "Tệp tải lên (đã dọn tệp gốc)"}
              </dd>
            </div>
            {config.source_url && (
              <div className="pt-1">
                <dt className="mb-1 text-ink-soft">Đường dẫn gốc:</dt>
                <dd className="flex min-w-0 items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 py-1.5">
                  <a
                    href={config.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="min-w-0 flex-1 truncate font-mono text-[11px] text-primary hover:underline"
                    title={config.source_url}
                  >
                    {config.source_url}
                  </a>
                  <button
                    type="button"
                    onClick={() => copyText("url", config.source_url!)}
                    className="shrink-0 whitespace-nowrap rounded bg-cream-soft px-2 py-0.5 text-[10px] font-semibold text-ink hover:bg-cream-dark"
                  >
                    {copiedKey === "url" ? "Đã copy" : "Copy"}
                  </button>
                </dd>
              </div>
            )}
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Ngôn ngữ:</dt>
              <dd className="min-w-0 break-words text-right font-semibold text-ink">
                {opts.source?.source_language
                  ? languageName(opts.source.source_language)
                  : "Tự nhận diện"}{" "}
                →{" "}
                {opts.dubbing?.enabled
                  ? languageName(opts.dubbing.target_language || "vi")
                  : "Chỉ phụ đề"}
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Phạm vi cắt:</dt>
              <dd className="min-w-0 break-words text-right font-semibold text-ink">
                {opts.source?.trim_seconds
                  ? `Chạy thử ${opts.source.trim_seconds} giây đầu`
                  : "Toàn bộ video"}
                {opts.source?.trim_end_seconds
                  ? ` · bỏ ${opts.source.trim_end_seconds}s cuối`
                  : ""}
              </dd>
            </div>
          </dl>
        </div>

        {/* 2. Voice & Dubbing */}
        <div className="min-w-0 rounded-xl border border-line bg-cream-soft/60 p-3 sm:p-4">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">
              2. Giọng đọc & Lồng tiếng
            </span>
            <Link
              to={`${editUrl}&step=voice`}
              className="shrink-0 whitespace-nowrap text-[11px] font-semibold text-primary hover:underline"
            >
              Đổi giọng →
            </Link>
          </div>
          <dl className="space-y-1.5 text-xs">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Trạng thái lồng tiếng:</dt>
              <dd className="min-w-0 text-right font-semibold text-ink">
                {opts.dubbing?.enabled ? "Bật" : "Tắt (chỉ xuất phụ đề)"}
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Giọng đọc:</dt>
              <dd className="min-w-0 break-words text-right font-semibold text-ink">
                {voiceDisplayName(opts.dubbing?.voice, opts.dubbing?.custom_voice_id)}
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Tốc độ / Cao độ:</dt>
              <dd className="font-mono font-semibold text-ink">
                {(opts.dubbing?.rate_percent ?? 0) >= 0 ? "+" : ""}
                {opts.dubbing?.rate_percent ?? 0}% ·{" "}
                {(opts.dubbing?.pitch_hz ?? 0) >= 0 ? "+" : ""}
                {opts.dubbing?.pitch_hz ?? 0}Hz
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Mã giọng (ID):</dt>
              <dd className="min-w-0 break-all text-right font-mono text-[11px] text-ink-soft">
                {opts.dubbing?.custom_voice_id || opts.dubbing?.voice || "mặc định"}
              </dd>
            </div>
          </dl>
        </div>

        {/* 3. Translation & Pronunciation */}
        <div className="min-w-0 rounded-xl border border-line bg-cream-soft/60 p-3 sm:p-4">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">
              3. Dịch thuật & Thuật ngữ
            </span>
            <Link
              to={`${editUrl}&step=translate`}
              className="shrink-0 whitespace-nowrap text-[11px] font-semibold text-primary hover:underline"
            >
              Chỉnh dịch →
            </Link>
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Ngắt dòng phụ đề:</dt>
              <dd className="text-right font-semibold text-ink">
                Tối đa {opts.translation?.max_chars_per_line ?? 42} ký tự ·{" "}
                {opts.translation?.max_lines ?? 2} dòng
              </dd>
            </div>
            <div>
              <dt className="mb-1 text-ink-soft">Lĩnh vực phát âm ({domainMeta.length}):</dt>
              <dd className="flex flex-wrap gap-1">
                {domainMeta.length > 0 ? (
                  domainMeta.map((label) => (
                    <span
                      key={label}
                      className="rounded-full bg-surface px-2 py-0.5 text-[11px] font-medium text-ink ring-1 ring-line"
                    >
                      {label}
                    </span>
                  ))
                ) : (
                  <span className="text-ink-soft">Mặc định (Công nghệ thông tin)</span>
                )}
              </dd>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <dt className="shrink-0 text-ink-soft">Từ điển / Cách đọc riêng:</dt>
              <dd className="flex items-center gap-2 font-semibold text-ink">
                <span>
                  {glossaryPairs.length} thuật ngữ · {pronPairs.length} cách đọc
                </span>
                {(glossaryPairs.length > 0 || pronPairs.length > 0) && (
                  <button
                    type="button"
                    onClick={() => setShowGlossary((v) => !v)}
                    className="shrink-0 text-[11px] font-semibold text-primary hover:underline"
                  >
                    {showGlossary ? "Ẩn" : "Xem"}
                  </button>
                )}
              </dd>
            </div>
            {showGlossary && (glossaryPairs.length > 0 || pronPairs.length > 0) && (
              <div className="max-h-32 space-y-1 overflow-y-auto rounded-lg border border-line bg-surface p-2 font-mono text-[11px] text-ink">
                {glossaryPairs.map((p, idx) => (
                  <div key={`g-${idx}`} className="break-words">
                    <span className="text-slate-400">[Dịch]</span> {p.left} ={" "}
                    <strong>{p.right}</strong>
                  </div>
                ))}
                {pronPairs.map((p, idx) => (
                  <div key={`p-${idx}`} className="break-words">
                    <span className="text-slate-400">[Đọc]</span> {p.left} ={" "}
                    <strong>{p.right}</strong>
                  </div>
                ))}
              </div>
            )}
          </dl>
        </div>

        {/* 4. Subtitle & Animation */}
        <div className="min-w-0 rounded-xl border border-line bg-cream-soft/60 p-3 sm:p-4">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">
              4. Phụ đề & Hiệu ứng động
            </span>
            <Link
              to={`${editUrl}&step=subtitle`}
              className="shrink-0 whitespace-nowrap text-[11px] font-semibold text-primary hover:underline"
            >
              Chỉnh phụ đề →
            </Link>
          </div>
          <dl className="space-y-1.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <dt className="shrink-0 text-ink-soft">Gắn phụ đề cứng (Hardsub):</dt>
              <dd className="font-semibold text-ink">
                {opts.subtitle?.burn_in ? (
                  <span className="inline-block whitespace-nowrap rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
                    Bật · gắn vào video
                  </span>
                ) : (
                  <span className="inline-block whitespace-nowrap rounded-full bg-cream-dark px-2.5 py-0.5 text-[11px] text-ink-soft">
                    Tắt · phụ đề rời
                  </span>
                )}
              </dd>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <dt className="shrink-0 text-ink-soft">Hiệu ứng & Màu nhấn:</dt>
              <dd className="inline-flex flex-wrap items-center justify-end gap-1.5 font-semibold text-ink">
                <span>{animationDisplayName(style?.animation)}</span>
                <span
                  className="inline-block h-3.5 w-3.5 shrink-0 rounded-full border border-slate-300"
                  style={{ backgroundColor: style?.highlight_color || "#FACC15" }}
                  title={style?.highlight_color || "#FACC15"}
                />
                <span className="font-mono text-[11px] text-ink-soft">
                  {style?.highlight_color || "#FACC15"}
                </span>
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Phông chữ & Cỡ chữ:</dt>
              <dd className="text-right font-semibold text-ink">
                {style?.font || "Arial"} · {style?.font_size ?? 48}px
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Kiểu chữ:</dt>
              <dd className="text-right font-semibold text-ink">{fontStyles.join(" · ")}</dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <dt className="shrink-0 text-ink-soft">Chiều ngang & Vị trí:</dt>
              <dd className="text-right font-mono font-semibold text-ink">
                Ngang {Math.round(style?.box_width_pct ?? 84)}% · X{" "}
                {Math.round(style?.position_x ?? 50)}% · Y {Math.round(style?.position_y ?? 90)}%
              </dd>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <dt className="shrink-0 text-ink-soft">Màu chữ / Hộp nền:</dt>
              <dd className="inline-flex flex-wrap items-center justify-end gap-1.5 font-mono text-[11px] text-ink">
                <span className="inline-flex items-center gap-1">
                  <span
                    className="h-3 w-3 shrink-0 rounded border border-slate-300"
                    style={{ backgroundColor: style?.text_color || "#FFFFFF" }}
                  />
                  {style?.text_color || "#FFFFFF"}
                </span>
                <span>·</span>
                <span>{style?.opaque_box ? "Có hộp nền đặc" : "Không hộp nền"}</span>
              </dd>
            </div>
          </dl>
        </div>

        {/* 5. Audio, Output & TikTok (Full width) */}
        <div className="min-w-0 rounded-xl border border-line bg-cream-soft/60 p-3 sm:p-4 md:col-span-2">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">
              5. Phối âm, Chất lượng xuất & TikTok
            </span>
            <Link
              to={`${editUrl}&step=audio`}
              className="shrink-0 whitespace-nowrap text-[11px] font-semibold text-primary hover:underline"
            >
              Chỉnh âm thanh & xuất →
            </Link>
          </div>
          <div className="grid grid-cols-1 gap-2.5 text-xs sm:grid-cols-2 sm:gap-3 lg:grid-cols-4">
            <div className="min-w-0 rounded-lg bg-surface p-3 ring-1 ring-line/70">
              <p className="text-[11px] text-ink-soft">Phối âm lượng</p>
              <p className="mt-0.5 font-semibold text-ink">
                Âm gốc {Math.round((opts.audio?.original_volume ?? 0) * 100)}% · Giọng{" "}
                {Math.round((opts.audio?.dub_volume ?? 1) * 100)}%
              </p>
              <p className="mt-0.5 text-[11px] text-ink-soft">
                {opts.audio?.ducking ? "✓ Ducking giảm nền" : "Không ducking"} ·{" "}
                {(opts.audio?.broadcast_mastering ?? true) ? "✓ Broadcast -14 LUFS" : "Không master"}
              </p>
            </div>
            <div className="min-w-0 rounded-lg bg-surface p-3 ring-1 ring-line/70">
              <p className="text-[11px] text-ink-soft">Nhạc nền (BGM)</p>
              <p className="mt-0.5 truncate font-semibold text-ink">
                {opts.background_music?.enabled
                  ? `🎵 ${opts.background_music.filename || "Đã chèn"} (${Math.round((opts.background_music.volume ?? 0.22) * 100)}%)`
                  : opts.audio?.preserve_original_music
                    ? `🎼 Giữ nhạc nền gốc AI (${Math.round((opts.audio.original_music_volume ?? 0.95) * 100)}%)`
                    : "Tắt"}
              </p>
              <p className="mt-0.5 text-[11px] text-ink-soft">
                {opts.background_music?.enabled
                  ? `${opts.background_music.ducking ? `✓ Tự giảm khi nói (${opts.background_music.ducking_strength})` : "Không ducking"} · Cắt ${opts.background_music.trim_start_sec ?? 0}s→${opts.background_music.trim_end_sec != null ? `${opts.background_music.trim_end_sec}s` : "hết"}`
                  : opts.audio?.preserve_original_music
                    ? `✓ Tách lời gốc UVR MDX-Net · ${(opts.audio.original_music_ducking ?? true) ? "Auto-Ducking" : "Không ducking"}`
                    : "Có thể bật ở bước Âm thanh khi tạo v2"}
              </p>
            </div>
            <div className="rounded-lg bg-surface p-3 ring-1 ring-line/70">
              <p className="text-[11px] text-ink-soft">Định dạng & Dựng hình</p>
              <p className="mt-0.5 font-semibold text-ink">
                {(opts.output?.format || "mp4").toUpperCase()} · Chất lượng{" "}
                {renderQualityLabel(opts.output?.quality)}
              </p>
              <p className="mt-0.5 text-[11px] text-ink-soft">
                Tạo lúc {new Date(config.created_at).toLocaleString("vi-VN")}
              </p>
            </div>
            <div className="rounded-lg bg-surface p-3 ring-1 ring-line/70">
              <p className="text-[11px] text-ink-soft">Tự động đăng TikTok</p>
              <p className="mt-0.5 font-semibold text-ink">
                {opts.tiktok?.auto_publish
                  ? `Bật (${opts.tiktok.mode === "inbox" ? "Hộp thư / Nháp" : opts.tiktok.privacy_level})`
                  : "Tắt (đăng thủ công hoặc hẹn giờ)"}
              </p>
              <p className="mt-0.5 text-[11px] text-ink-soft">
                {opts.tiktok?.auto_publish
                  ? opts.tiktok.convert_vertical
                    ? "Tự chuyển khung dọc 9:16"
                    : "Giữ khung ngang gốc"
                  : "Có thể chia phần & hẹn giờ ở cột bên phải"}
              </p>
            </div>
          </div>
        </div>

        {/* 6. Hook 3 giay dau (Full width) */}
        <div className="min-w-0 rounded-xl border border-line bg-cream-soft/60 p-3 sm:p-4 md:col-span-2">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">
              6. Hook 3 giây đầu (Giữ chân TikTok)
            </span>
            <Link
              to={`${editUrl}&step=hook`}
              className="shrink-0 whitespace-nowrap text-[11px] font-semibold text-primary hover:underline"
            >
              Chỉnh hook →
            </Link>
          </div>
          <p className="break-words text-xs font-semibold text-ink">{hookSummary(hookOf(opts))}</p>
          <p className="mt-0.5 text-[11px] text-ink-soft">
            {hookSummary(hookOf(opts)) === "Tắt"
              ? "Giữ nguyên mở đầu gốc. Bật teaser thành phẩm và câu hook để giảm rời bỏ ở giây 0:01."
              : "Video nguồn được dựng lại cho lượt này (tệp gốc giữ nguyên); giọng, nhạc nền và phụ đề cùng timeline mới."}
          </p>
        </div>
      </div>

      {/* In-Place Versions Timeline with Config Diffs */}
      {config.versions.length > 1 && (
        <div className="rounded-xl border border-indigo-200/80 bg-indigo-50/40 p-4 dark:border-indigo-500/30 dark:bg-indigo-500/10">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-indigo-900 dark:text-indigo-200">
              Lịch sử phiên bản trong tác vụ này ({config.versions.length} phiên bản)
            </h3>
            <span className="text-[11px] text-indigo-700 dark:text-indigo-300">
              Bấm chọn từng phiên bản để xem lại video, điểm chất lượng và cấu hình tương ứng
            </span>
          </div>
          <div className="space-y-2">
            {config.versions.map((ver) => {
              const s = ver.config_summary;
              const isSelected = ver.version === curVer;
              return (
                <button
                  key={ver.version}
                  type="button"
                  onClick={() => {
                    if (onSelectVersion) {
                      onSelectVersion(ver.version);
                    } else {
                      navigate(`/studio/jobs/${jobId}?version=${ver.version}`);
                    }
                  }}
                  className={
                    "flex w-full flex-col gap-1.5 rounded-lg border px-3 py-2.5 text-left text-xs transition " +
                    (isSelected
                      ? "border-indigo-400 bg-surface font-semibold text-ink shadow-xs dark:border-indigo-400/70"
                      : "border-transparent bg-surface/75 text-ink-soft hover:border-indigo-200 hover:bg-surface hover:text-ink dark:hover:border-indigo-500/40")
                  }
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={
                          "rounded-md px-1.5 py-0.5 font-mono text-[11px] font-bold " +
                          (isSelected
                            ? "bg-indigo-600 text-white"
                            : "bg-cream-dark text-ink")
                        }
                      >
                        v{ver.version}
                      </span>
                      <span className="text-ink">
                        {new Date(ver.created_at).toLocaleString("vi-VN", {
                          hour: "2-digit",
                          minute: "2-digit",
                          day: "2-digit",
                          month: "2-digit",
                        })}
                      </span>
                      {s && (
                        <span className="text-[11px] text-ink-soft">
                          {voiceDisplayName(s.voice, s.custom_voice_id)} (
                          {s.pitch_hz >= 0 ? "+" : ""}
                          {s.pitch_hz}Hz) ·{" "}
                          {s.burn_in
                            ? `${animationDisplayName(s.subtitle_animation)} (${s.subtitle_font} ${s.subtitle_font_size}px)`
                            : "Phụ đề rời"}
                          {hookSummaryFromConfig(s) !== "Tắt"
                            ? ` · Hook: ${hookSummaryFromConfig(s)}`
                            : ""}
                        </span>
                      )}
                      {ver.is_latest && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
                          Mới nhất
                        </span>
                      )}
                      {isSelected && (
                        <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-800 dark:bg-indigo-500/25 dark:text-indigo-200">
                          Đang xem
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5">
                      {ver.quality_score != null && (
                        <span className="rounded-full bg-slate-900 px-2 py-0.5 font-mono text-[10px] font-bold text-white dark:bg-slate-700">
                          {ver.quality_score}/100 ({ver.quality_grade})
                        </span>
                      )}
                      <span className="rounded-full bg-cream-soft px-2 py-0.5 text-[10px] font-semibold text-ink">
                        {STATUS_LABELS[ver.status] ?? ver.status}
                      </span>
                    </div>
                  </div>
                  {ver.changes && ver.changes.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {ver.changes.map((chg, idx) => (
                        <span
                          key={idx}
                          className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-900 ring-1 ring-amber-200/80 dark:bg-amber-500/15 dark:text-amber-200 dark:ring-amber-500/30"
                        >
                          Δ {chg}
                        </span>
                      ))}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Collapsible Raw JSON Inspector */}
      {showRawJson && (
        <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-950 text-slate-100">
          <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-3.5 py-2 text-[11px]">
            <span className="font-mono text-slate-300">job_config.json</span>
            <button
              type="button"
              onClick={() => copyText("json", JSON.stringify(opts, null, 2))}
              className="rounded bg-slate-800 px-2 py-0.5 font-semibold text-slate-200 hover:bg-slate-700"
            >
              {copiedKey === "json" ? "✓ Đã sao chép JSON" : "Sao chép JSON"}
            </button>
          </div>
          <pre className="max-h-72 overflow-auto p-3.5 font-mono text-[11px] leading-relaxed text-emerald-300">
            {JSON.stringify(opts, null, 2)}
          </pre>
        </div>
      )}
    </section>
  );
}
