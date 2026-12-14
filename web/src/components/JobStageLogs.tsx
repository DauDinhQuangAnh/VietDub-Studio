import { useEffect, useMemo, useRef, useState } from "react";

export interface JobLogEntry {
  ts: string;
  stage: string;
  stage_label: string;
  level: "info" | "success" | "warn" | "error" | string;
  message: string;
}

export interface JobStageSummary {
  stage: string;
  label: string;
  started_at: string | null;
  ended_at: string | null;
  duration_sec: number | null;
  count: number;
  has_error: boolean;
}

export interface JobLogsResponse {
  entries: JobLogEntry[];
  stages: JobStageSummary[];
}

interface Props {
  data?: JobLogsResponse;
  isRunning: boolean;
  currentStage?: string | null;
  defaultExpanded?: boolean;
}

function formatDuration(sec: number | null): string {
  if (sec === null || Number.isNaN(sec)) return "";
  if (sec < 60) return `${sec.toFixed(sec < 10 ? 1 : 0)}s`;
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}p${String(s).padStart(2, "0")}s`;
}

function formatTime(ts: string): string {
  try {
    return new Date(ts).toLocaleTimeString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return ts;
  }
}

export default function JobStageLogs({
  data,
  isRunning,
  currentStage,
  defaultExpanded = true,
}: Props) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [selectedStage, setSelectedStage] = useState<string>("all");
  const [autoScroll, setAutoScroll] = useState(true);
  const logBoxRef = useRef<HTMLDivElement>(null);

  const entries = data?.entries ?? [];
  const stages = data?.stages ?? [];

  const filteredEntries = useMemo(() => {
    if (selectedStage === "all") return entries;
    return entries.filter((e) => e.stage === selectedStage);
  }, [entries, selectedStage]);

  useEffect(() => {
    if (!expanded || !autoScroll) return;
    const el = logBoxRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [filteredEntries.length, expanded, autoScroll]);

  return (
    <section className="mb-6 overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 text-slate-100 shadow-card">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/90 px-3.5 py-2.5 sm:px-4 sm:py-3">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={
              "inline-flex h-2.5 w-2.5 shrink-0 rounded-full " +
              (isRunning ? "animate-pulse bg-emerald-400" : "bg-slate-500")
            }
          />
          <h2 className="text-xs font-bold uppercase tracking-wider text-white">
            Nhật ký công đoạn
          </h2>
          <span className="shrink-0 whitespace-nowrap rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
            {entries.length} dòng
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {expanded && (
            <label className="flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-[11px] text-slate-300">
              <input
                type="checkbox"
                checked={autoScroll}
                onChange={(e) => setAutoScroll(e.target.checked)}
                className="h-3.5 w-3.5 accent-primary"
              />
              Tự cuộn
            </label>
          )}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="whitespace-nowrap rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 transition hover:bg-slate-700"
          >
            {expanded ? "Thu gọn" : "Xem nhật ký"}
          </button>
        </div>
      </div>

      {expanded && (
        <>
          {/* Per-stage filter pills with live durations */}
          {stages.length > 0 && (
            <div className="no-scrollbar flex flex-nowrap items-center gap-1.5 overflow-x-auto border-b border-slate-800/90 bg-slate-900/50 px-3.5 py-2.5 sm:flex-wrap sm:overflow-visible sm:px-4">
              <button
                type="button"
                onClick={() => setSelectedStage("all")}
                className={
                  "shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold transition " +
                  (selectedStage === "all"
                    ? "bg-primary text-white"
                    : "bg-slate-800 text-slate-300 hover:bg-slate-700")
                }
              >
                Tất cả ({entries.length})
              </button>
              {stages.map((st) => {
                const isActiveStage = isRunning && currentStage === st.stage;
                const isSelected = selectedStage === st.stage;
                return (
                  <button
                    key={st.stage}
                    type="button"
                    onClick={() => setSelectedStage(st.stage)}
                    className={
                      "inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold transition " +
                      (isSelected
                        ? "bg-primary text-white"
                        : st.has_error
                          ? "bg-red-950/80 text-red-300 ring-1 ring-red-800"
                          : isActiveStage
                            ? "bg-amber-500/20 text-amber-300 ring-1 ring-amber-400/50"
                            : "bg-slate-800/90 text-slate-300 hover:bg-slate-700")
                    }
                  >
                    {isActiveStage && (
                      <span className="h-1.5 w-1.5 animate-ping rounded-full bg-amber-300" />
                    )}
                    <span>{st.label}</span>
                    {st.duration_sec !== null && (
                      <span className="font-mono text-[10px] opacity-80">
                        · {formatDuration(st.duration_sec)}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {/* Scrollable Log Console */}
          <div
            ref={logBoxRef}
            className="max-h-72 overflow-y-auto px-3 py-2.5 font-mono text-[11px] leading-relaxed sm:px-4 sm:py-3 sm:text-[12px]"
          >
            {filteredEntries.length === 0 ? (
              <p className="py-4 text-center text-xs text-slate-400">
                {isRunning
                  ? "Đang khởi tạo tiến trình và chờ dòng log đầu tiên từ worker..."
                  : "Chưa có dữ liệu nhật ký chi tiết cho tác vụ này."}
              </p>
            ) : (
              <div className="space-y-2 sm:space-y-1.5">
                {filteredEntries.map((item, idx) => {
                  const msgCls =
                    item.level === "error"
                      ? "text-red-400"
                      : item.level === "warn"
                        ? "text-amber-300"
                        : item.level === "success"
                          ? "text-emerald-300"
                          : "text-slate-200";
                  return (
                    <div
                      key={`${item.ts}-${idx}`}
                      className="flex flex-col gap-0.5 rounded px-1.5 py-1 hover:bg-slate-900/70 sm:flex-row sm:items-start sm:gap-2.5 sm:py-0.5"
                    >
                      <div className="flex shrink-0 items-center gap-1.5">
                        <span className="shrink-0 text-[10px] text-slate-500 sm:text-[11px]">
                          {formatTime(item.ts)}
                        </span>
                        <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                          {item.stage_label}
                        </span>
                      </div>
                      <span className={`min-w-0 break-words ${msgCls}`}>{item.message}</span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
