import { useEffect, useId, useRef, useState } from "react";

export interface CaptionSafetyInfo {
  level: "safe" | "caution" | "high_risk";
  warnings: { code: string; severity: string; label: string; message: string }[];
}

let lastCopyAnnouncement = "";

function legacyCopy(text: string): boolean {
  const previousFocus = document.activeElement as HTMLElement | null;
  const field = Object.assign(document.createElement("textarea"), { value: text });
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;inset-block-start:0;opacity:0;pointer-events:none";
  document.body.append(field);
  field.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    field.remove();
    previousFocus?.focus?.({ preventScroll: true });
  }
}

export function CaptionCopyButton({
  text,
  label = "Sao chép",
  title = "Sao chép toàn bộ caption, nguồn (Cre:) và hashtag",
}: {
  text: string;
  label?: string;
  title?: string;
}) {
  const [status, setStatus] = useState<"idle" | "copied" | "failed">("idle");
  const [liveText, setLiveText] = useState("");
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  async function handleCopy() {
    const value = text;
    if (!value.trim()) return;
    let ok = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
        ok = true;
      } else {
        ok = legacyCopy(value);
      }
    } catch {
      ok = legacyCopy(value);
    }

    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    setStatus(ok ? "copied" : "failed");
    let msg = ok ? "Đã sao chép caption" : "Sao chép thất bại";
    if (msg === lastCopyAnnouncement) msg += "\u00A0";
    lastCopyAnnouncement = msg;
    setLiveText("");
    requestAnimationFrame(() => setLiveText(msg));
    timerRef.current = window.setTimeout(() => {
      setStatus("idle");
      setLiveText("");
    }, 2000);
  }

  const hasText = Boolean(text.trim());
  return (
    <span className="inline-flex items-center">
      <button
        type="button"
        disabled={!hasText}
        title={title}
        onClick={() => void handleCopy()}
        data-copied={status === "copied" ? "" : undefined}
        data-failed={status === "failed" ? "" : undefined}
        className={
          "inline-flex min-h-9 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40 " +
          (status === "copied"
            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
            : status === "failed"
              ? "bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300"
              : "bg-primary/10 text-ink ring-1 ring-inset ring-primary/40 hover:bg-primary/20")
        }
      >
        {status === "copied" ? (
          <svg
            viewBox="0 0 20 20"
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            className="h-3.5 w-3.5 shrink-0"
            aria-hidden="true"
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 10.5l3.5 3.5 7.5-8" />
          </svg>
        ) : (
          <svg
            viewBox="0 0 20 20"
            fill="none"
            stroke="currentColor"
            strokeWidth={1.75}
            className="h-3.5 w-3.5 shrink-0"
            aria-hidden="true"
          >
            <rect x="7" y="7" width="9" height="9" rx="1.75" />
            <path d="M5 13H4.75A1.75 1.75 0 0 1 3 11.25v-6.5A1.75 1.75 0 0 1 4.75 3h6.5A1.75 1.75 0 0 1 13 4.75V5" />
          </svg>
        )}
        <span>
          {status === "copied" ? "Đã chép" : status === "failed" ? "Lỗi chép" : label}
        </span>
      </button>
      <span className="sr-only" role="status">
        {liveText}
      </span>
    </span>
  );
}

export function CaptionSafetyToast({
  safety,
  open,
  onClose,
  durationMs = 3000,
}: {
  safety: CaptionSafetyInfo | null;
  open: boolean;
  onClose: () => void;
  durationMs?: number;
}) {
  const toastId = useId();
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const pausedRef = useRef(false);
  const timerRef = useRef<number | null>(null);
  const [liveNotice, setLiveNotice] = useState("");
  const supportsPopover =
    typeof HTMLElement !== "undefined" && Object.hasOwn(HTMLElement.prototype, "popover");

  const hasWarnings = Boolean(safety && safety.warnings.length > 0);
  const visible = open && hasWarnings;

  const scheduleClose = () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => {
      if (!pausedRef.current) onClose();
    }, durationMs);
  };

  useEffect(() => {
    const el = popoverRef.current as (HTMLDivElement & {
      showPopover?: () => void;
      hidePopover?: () => void;
    }) | null;
    if (visible && safety) {
      pausedRef.current = false;
      if (supportsPopover && el?.showPopover) {
        try {
          if (!el.matches(":popover-open")) el.showPopover();
        } catch {
          /* bỏ qua nếu trình duyệt không hỗ trợ top-layer trong ngữ cảnh hiện tại */
        }
      }
      const title =
        safety.level === "high_risk"
          ? "Cảnh báo chính sách TikTok (rủi ro cao):"
          : "Lưu ý an toàn TikTok:";
      const summary = `${title} ${safety.warnings.map((w) => w.message).join(" ")}`;
      const docWithAria = document as Document & { ariaNotify?: (msg: string) => void };
      if (typeof docWithAria.ariaNotify === "function") {
        docWithAria.ariaNotify(summary);
      } else {
        setLiveNotice(summary);
      }
      scheduleClose();
    } else {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      if (supportsPopover && el?.hidePopover) {
        try {
          if (el.matches(":popover-open")) el.hidePopover();
        } catch {
          /* bỏ qua */
        }
      }
      setLiveNotice("");
    }
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, [visible, safety, durationMs, supportsPopover]);

  const highRisk = safety?.level === "high_risk";

  return (
    <div role="region" aria-label="Thông báo chính sách TikTok">
      <div className="sr-only" aria-live="polite">
        {liveNotice}
      </div>
      {hasWarnings && safety && (
        <div
          id={toastId}
          ref={popoverRef}
          {...(supportsPopover ? ({ popover: "manual" } as Record<string, string>) : {})}
          onMouseEnter={() => {
            pausedRef.current = true;
            if (timerRef.current !== null) window.clearTimeout(timerRef.current);
          }}
          onMouseLeave={() => {
            pausedRef.current = false;
            if (visible) scheduleClose();
          }}
          onFocus={() => {
            pausedRef.current = true;
            if (timerRef.current !== null) window.clearTimeout(timerRef.current);
          }}
          onBlur={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
              pausedRef.current = false;
              if (visible) scheduleClose();
            }
          }}
          className={
            "safety-toast fixed inset-auto right-4 top-4 z-50 m-0 w-[min(24rem,calc(100vw-2rem))] overflow-hidden rounded-xl border p-3 text-xs leading-relaxed shadow-xl backdrop-blur-md " +
            (highRisk
              ? "border-rose-300 bg-rose-50/95 text-rose-950 dark:border-rose-500/50 dark:bg-[#2a1219]/95 dark:text-rose-100"
              : "border-amber-300 bg-amber-50/95 text-amber-950 dark:border-amber-500/50 dark:bg-[#2a2110]/95 dark:text-amber-100") +
            (!supportsPopover && !visible ? " hidden" : "")
          }
        >
          <div className="flex items-start justify-between gap-2">
            <p className="font-semibold">
              {highRisk
                ? "⚠️ Cảnh báo chính sách TikTok (rủi ro cao):"
                : "⚠️ Lưu ý an toàn TikTok:"}
            </p>
            <button
              type="button"
              onClick={onClose}
              aria-label="Đóng thông báo"
              className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-current/70 transition hover:bg-black/10 hover:text-current dark:hover:bg-white/10"
            >
              ✕
            </button>
          </div>
          <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[11px]">
            {safety.warnings.map((w) => (
              <li key={w.code}>{w.message}</li>
            ))}
          </ul>
          {visible && (
            <div
              key={`${safety.level}-${safety.warnings.map((w) => w.code).join(",")}`}
              className={
                "safety-toast-bar mt-2.5 h-0.5 w-full origin-left rounded-full " +
                (highRisk ? "bg-rose-500/70" : "bg-amber-500/70")
              }
              style={{ animationDuration: `${durationMs}ms` }}
            />
          )}
        </div>
      )}
    </div>
  );
}
