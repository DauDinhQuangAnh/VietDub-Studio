import { useState } from "react";

import type { QualityCheckItem, QualityReportOut } from "../lib/api_models";

interface QualityScorecardProps {
  report: QualityReportOut;
}

const GRADE_STYLE: Record<
  string,
  { ring: string; badge: string; label: string }
> = {
  S: {
    ring: "#10B981",
    badge:
      "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
    label: "Hạng S · Xuất sắc",
  },
  A: {
    ring: "#10B981",
    badge:
      "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
    label: "Hạng A · Chuẩn Studio",
  },
  B: {
    ring: "#F59E0B",
    badge:
      "bg-amber-50 text-amber-800 ring-1 ring-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
    label: "Hạng B · Khá tốt",
  },
  C: {
    ring: "#EA580C",
    badge:
      "bg-orange-50 text-orange-800 ring-1 ring-orange-200 dark:bg-orange-500/15 dark:text-orange-300 dark:ring-orange-500/30",
    label: "Hạng C · Cần lưu ý",
  },
  D: {
    ring: "#E11D48",
    badge:
      "bg-rose-50 text-rose-700 ring-1 ring-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30",
    label: "Hạng D · Chưa đạt",
  },
};

const CHECK_LABELS: Record<string, string> = {
  overlap_pct: "Không chồng tiếng",
  avg_tempo: "Tốc độ đọc trung bình",
  fill_ratio_pct: "Độ đồng bộ nhịp gốc",
  max_start_lead_sec: "Không chạy sớm hơn gốc",
  overflow_count: "Số câu tràn khung",
  broken_endings: "Câu bị cắt cụt",
  pron_false_positives: "Lỗi phiên âm tên Việt",
  loudness: "Chuẩn âm lượng phát sóng",
};

function formatEngineLabel(engine?: string): string {
  if (!engine) return "Edge Neural";
  const low = engine.toLowerCase();
  if (low.includes("edge")) return "Edge Neural TTS";
  if (low.includes("azure")) return "Azure Speech";
  if (low.includes("vieneu") || low.includes("clone")) return "VieNeu Voice Clone";
  if (low.includes("gemini")) return "Gemini TTS";
  return engine;
}

function formatCheckValue(check: QualityCheckItem): string {
  if (typeof check.value === "string") return check.value;
  switch (check.name) {
    case "overlap_pct":
    case "fill_ratio_pct":
      return `${check.value.toFixed(1)}%`;
    case "avg_tempo":
      return `${check.value.toFixed(2)}x`;
    case "max_start_lead_sec":
      return `${check.value.toFixed(2)}s`;
    case "loudness":
      return `${check.value.toFixed(1)} dB`;
    default:
      return String(check.value);
  }
}

export default function QualityScorecard({ report }: QualityScorecardProps) {
  const [expanded, setExpanded] = useState(false);

  if (!report.available) return null;

  const score = Math.max(0, Math.min(100, Math.round(report.overall_score ?? 0)));
  const grade = report.grade ?? (score >= 95 ? "S" : score >= 85 ? "A" : score >= 75 ? "B" : score >= 60 ? "C" : "D");
  const passed = Boolean(report.passed);
  const metrics = report.metrics;
  const checks = report.checks ?? [];
  const passedCount = checks.filter((c) => c.passed).length;

  const theme = GRADE_STYLE[grade] ?? GRADE_STYLE.B;
  const radius = 34;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (score / 100) * circumference;

  const metricPills = metrics
    ? [
        {
          label: "Đồng bộ nhịp",
          value: `${metrics.fill_ratio_pct.toFixed(1)}%`,
          ok: metrics.fill_ratio_pct >= 75 && metrics.fill_ratio_pct <= 105,
        },
        {
          label: "Tốc độ TB",
          value: `${metrics.avg_tempo.toFixed(2)}x`,
          ok: metrics.avg_tempo >= 0.95 && metrics.avg_tempo <= 1.25,
        },
        {
          label: "Chồng chữ",
          value: `${metrics.overlap_pct.toFixed(0)}%`,
          ok: metrics.overlap_pct === 0,
        },
        {
          label: "Âm lượng",
          value:
            metrics.mean_volume_db !== null && metrics.mean_volume_db !== undefined
              ? `${metrics.mean_volume_db.toFixed(1)} dB`
              : "—",
          ok:
            metrics.mean_volume_db === null ||
            metrics.mean_volume_db === undefined ||
            (metrics.mean_volume_db >= -23 && metrics.mean_volume_db <= -11),
        },
        {
          label: "Phát âm",
          value: `${metrics.pron_false_positives} lỗi`,
          ok: metrics.pron_false_positives === 0,
        },
        {
          label: "Ngữ cảnh",
          value: `${metrics.broken_endings} câu đứt`,
          ok: metrics.broken_endings === 0,
        },
      ]
    : [];

  return (
    <section
      aria-label="Điểm chất lượng đầu ra"
      className="mt-5 overflow-hidden rounded-2xl border border-line bg-surface shadow-card"
    >
      <div className="flex flex-col gap-4 p-4 sm:flex-row sm:items-center sm:justify-between sm:gap-5 sm:p-5">
        {/* Left: Score Ring + Broadcast Status */}
        <div className="flex items-center gap-3.5 sm:gap-4">
          <div className="relative flex h-20 w-20 shrink-0 items-center justify-center">
            <svg className="h-20 w-20 -rotate-90" viewBox="0 0 80 80" aria-hidden="true">
              <circle
                cx="40"
                cy="40"
                r={radius}
                fill="none"
                stroke="rgb(var(--c-cream-dark))"
                strokeWidth="7"
              />
              <circle
                cx="40"
                cy="40"
                r={radius}
                fill="none"
                stroke={theme.ring}
                strokeWidth="7"
                strokeLinecap="round"
                strokeDasharray={circumference}
                strokeDashoffset={dashOffset}
                className="transition-all duration-700 ease-out"
              />
            </svg>
            <div className="absolute inset-0 flex flex-col items-center justify-center">
              <span className="text-xl font-extrabold leading-none text-ink">{score}</span>
              <span className="mt-0.5 text-[10px] font-bold uppercase tracking-wide text-ink-soft">
                / 100
              </span>
            </div>
          </div>

          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-extrabold tracking-tight text-ink">
                Điểm Chất Lượng Đầu Ra
              </h2>
              <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${theme.badge}`}>
                {theme.label}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span
                className={
                  "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold " +
                  (passed
                    ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                    : "bg-amber-50 text-amber-800 ring-1 ring-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30")
                }
              >
                <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                  {passed ? (
                    <path
                      fillRule="evenodd"
                      d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z"
                      clipRule="evenodd"
                    />
                  ) : (
                    <path
                      fillRule="evenodd"
                      d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 6a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 6Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
                      clipRule="evenodd"
                    />
                  )}
                </svg>
                {passed ? "Đạt chuẩn phát sóng" : "Cần kiểm tra thêm"}
              </span>

              {metrics?.tts_engine && (
                <span className="rounded-full bg-cream-soft px-2.5 py-0.5 text-[11px] font-medium text-ink-soft">
                  {formatEngineLabel(metrics.tts_engine)}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Right: Expand Checklist Toggle */}
        {checks.length > 0 && (
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
            className="btn-ghost w-full shrink-0 justify-center px-3 py-2 text-xs sm:w-auto sm:self-center sm:py-1.5"
          >
            <span>
              Kiểm định tự động ({passedCount}/{checks.length})
            </span>
            <svg
              className={`h-3.5 w-3.5 transition-transform duration-150 ${expanded ? "rotate-180" : ""}`}
              viewBox="0 0 20 20"
              fill="currentColor"
              aria-hidden="true"
            >
              <path
                fillRule="evenodd"
                d="M5.22 8.22a.75.75 0 0 1 1.06 0L10 11.94l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 9.28a.75.75 0 0 1 0-1.06Z"
                clipRule="evenodd"
              />
            </svg>
          </button>
        )}
      </div>

      {/* 6 Metric Pills */}
      {metricPills.length > 0 && (
        <div className="grid grid-cols-2 gap-2 border-t border-line bg-cream-soft/50 px-4 py-3 sm:grid-cols-3 sm:gap-2.5 sm:px-5 sm:py-3.5 lg:grid-cols-6">
          {metricPills.map((pill) => (
            <div
              key={pill.label}
              className="rounded-xl border border-line/80 bg-surface px-3 py-2 shadow-xs"
            >
              <p className="text-[11px] font-medium text-ink-soft">{pill.label}</p>
              <div className="mt-0.5 flex items-center gap-1.5">
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                    pill.ok ? "bg-emerald-500" : "bg-amber-500"
                  }`}
                />
                <span className="text-sm font-bold tracking-tight text-ink">{pill.value}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Expandable Automated Quality Gate Checklist */}
      {expanded && checks.length > 0 && (
        <div className="border-t border-line bg-surface px-4 py-3.5 sm:px-5 sm:py-4">
          <p className="mb-2.5 text-xs font-bold uppercase tracking-wide text-ink-soft">
            Chi tiết từng tiêu chí Quality Gate
          </p>
          <ul role="list" className="divide-y divide-line/70 rounded-xl border border-line">
            {checks.map((check) => (
              <li
                key={check.name}
                className="flex flex-col gap-1.5 px-3 py-2.5 text-xs sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:gap-2 sm:px-3.5"
              >
                <div className="flex items-center gap-2.5">
                  <span
                    className={
                      "inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold " +
                      (check.passed
                        ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                        : "bg-rose-50 text-rose-700 ring-1 ring-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30")
                    }
                    aria-label={check.passed ? "Đạt" : "Không đạt"}
                  >
                    {check.passed ? "✓" : "!"}
                  </span>
                  <span className="font-semibold text-ink">
                    {check.label || CHECK_LABELS[check.name] || check.name}
                  </span>
                </div>

                <div className="flex items-center gap-3 font-mono text-[11px]">
                  <span
                    className={
                      "rounded-md px-2 py-0.5 font-bold " +
                      (check.passed
                        ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                        : "bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300")
                    }
                  >
                    {formatCheckValue(check)}
                  </span>
                  <span className="text-ink-soft">Chuẩn: {check.target}</span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
