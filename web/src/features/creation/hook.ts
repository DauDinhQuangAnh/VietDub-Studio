// Hook 3 giay dau (giu chan TikTok) - helper thuan dung chung cho wizard, xem lai va lich su.
// Khop pipeline/application/video_hook.py (hook_word_budget, VI_WORDS_PER_SEC).

import { defaultOptions, type JobConfigSummaryOut, type JobOptions } from "../../lib/api_models";
import type { Hook } from "../../lib/options.generated";

export const VI_WORDS_PER_SEC = 4.2;
export const HOOK_MIN_WORDS = 6;
export const HOOK_MAX_WORDS = 16;
export const NO_TEASER_HOOK_WINDOW_SEC = 3.0;
export const TEASER_MIN_SEC = 1.5;
export const TEASER_MAX_SEC = 3.0;
export const BADGE_MAX_CHARS = 60;
export const VERBAL_MAX_CHARS = 160;
export const TRIM_END_CHOICES = [0, 20, 30, 40, 60];

export const TEASER_MODE_LABELS: Record<Hook["teaser_mode"], string> = {
  off: "Tắt",
  auto: "Tự động",
  manual: "Chọn mốc",
};

export const VERBAL_MODE_LABELS: Record<Hook["verbal_hook_mode"], string> = {
  off: "Tắt",
  auto_viral: "AI viết câu hook",
  custom: "Tự nhập",
};

export function hookOf(options: Pick<JobOptions, "hook">): Hook {
  return { ...defaultOptions().hook!, ...(options.hook ?? {}) };
}

export function countWords(text?: string | null): number {
  return String(text ?? "")
    .trim()
    .split(/\s+/)
    .filter(Boolean).length;
}

export function hookWordBudget(windowSec: number, ratePercent = 8): number {
  const rate = Math.max(-30, Math.min(50, Math.trunc(ratePercent)));
  const words = Math.round(Math.max(0, windowSec) * VI_WORDS_PER_SEC * (1 + rate / 100));
  return Math.max(HOOK_MIN_WORDS, Math.min(HOOK_MAX_WORDS, words));
}

export function estimateSpeechSeconds(words: number, ratePercent = 8): number {
  const perSec = VI_WORDS_PER_SEC * (1 + Math.max(-30, Math.min(50, ratePercent)) / 100);
  return words / perSec;
}

/** Khung thoi gian ma cau hook phai doc tron (teaser hoac ~3 giay dau). */
export function hookWindowSec(hook: Hook): number {
  return hook.teaser_mode === "off" ? NO_TEASER_HOOK_WINDOW_SEC : hook.teaser_duration_sec;
}

export function hookValidationError(options: Pick<JobOptions, "hook">): string | null {
  const hook = hookOf(options);
  if (hook.teaser_mode === "manual" && (hook.teaser_start_sec ?? null) === null)
    return "Nhập mốc giây bắt đầu đoạn teaser (chế độ Chọn mốc).";
  if (hook.verbal_hook_mode === "custom" && !String(hook.verbal_hook_text ?? "").trim())
    return "Nhập câu hook mở đầu (chế độ Tự nhập).";
  return null;
}

export function isHookEnabled(options: Pick<JobOptions, "hook" | "source">): boolean {
  const hook = hookOf(options);
  return (
    hook.trim_leading_silence ||
    hook.teaser_mode !== "off" ||
    hook.verbal_hook_mode !== "off" ||
    Boolean(options.source?.trim_end_seconds)
  );
}

export function clockLabel(seconds: number): string {
  const safe = Math.max(0, seconds);
  const mins = Math.floor(safe / 60);
  const secs = safe - mins * 60;
  const whole = Math.abs(secs - Math.round(secs)) < 0.05;
  return `${mins}:${whole ? String(Math.round(secs)).padStart(2, "0") : secs.toFixed(1).padStart(4, "0")}`;
}

/** "1:35" | "95" | "95.5" -> giay; chuoi rong/sai -> null. */
export function parseClock(value: string): number | null {
  const text = value.trim().replace(",", ".");
  if (!text) return null;
  const parts = text.split(":");
  if (parts.length > 2) return null;
  const nums = parts.map(Number);
  if (nums.some((n) => !Number.isFinite(n) || n < 0)) return null;
  return parts.length === 2 ? nums[0] * 60 + nums[1] : nums[0];
}

function secondsText(value: number): string {
  return `${Number(value.toFixed(1))}s`;
}

/** Tom tat 1 dong tieng Viet - khop pipeline/application/job_helpers.hook_summary_label. */
export function hookSummary(hook: Partial<Hook> | null | undefined): string {
  const h = { ...defaultOptions().hook!, ...(hook ?? {}) };
  const parts: string[] = [];
  if (h.trim_leading_silence) parts.push("Cắt đầu tĩnh");
  if (h.teaser_mode === "auto") parts.push(`Teaser tự động ${secondsText(h.teaser_duration_sec)}`);
  if (h.teaser_mode === "manual")
    parts.push(
      `Teaser từ ${clockLabel(h.teaser_start_sec ?? 0)} (${secondsText(h.teaser_duration_sec)})`,
    );
  if (h.teaser_mode !== "off" && h.teaser_badge_text) parts.push(`Chữ nổi “${h.teaser_badge_text}”`);
  if (h.verbal_hook_mode === "auto_viral") parts.push("Câu hook AI");
  if (h.verbal_hook_mode === "custom") parts.push(`Câu hook “${h.verbal_hook_text ?? ""}”`);
  return parts.length ? parts.join(" · ") : "Tắt";
}

/** Doi `config_summary` (API, ten phang hook_*) sang tom tat 1 dong. */
export function hookSummaryFromConfig(summary?: JobConfigSummaryOut | null): string {
  if (!summary) return "Tắt";
  return hookSummary({
    trim_leading_silence: Boolean(summary.hook_trim_leading_silence),
    teaser_mode: summary.hook_teaser_mode ?? "off",
    teaser_duration_sec: summary.hook_teaser_duration_sec ?? 2.2,
    teaser_start_sec: summary.hook_teaser_start_sec ?? null,
    teaser_badge_text: summary.hook_teaser_badge_text ?? null,
    verbal_hook_mode: summary.hook_verbal_mode ?? "off",
    verbal_hook_text: summary.hook_verbal_text ?? null,
  });
}

/** Bat nhanh combo giu chan khuyen dung: cat dau tinh + teaser tu dong + cau hook AI. */
export function recommendedHook(current: Hook): Hook {
  return {
    ...current,
    trim_leading_silence: true,
    teaser_mode: "auto",
    teaser_duration_sec: 2.2,
    verbal_hook_mode: current.verbal_hook_mode === "custom" ? "custom" : "auto_viral",
  };
}
