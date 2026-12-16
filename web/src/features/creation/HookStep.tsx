import { useEffect, useState, type ReactNode } from "react";

import type { Hook } from "../../lib/options.generated";

import {
  BADGE_MAX_CHARS,
  TEASER_MAX_SEC,
  TEASER_MIN_SEC,
  TEASER_MODE_LABELS,
  VERBAL_MAX_CHARS,
  VERBAL_MODE_LABELS,
  clockLabel,
  countWords,
  estimateSpeechSeconds,
  hookOf,
  hookValidationError,
  hookWindowSec,
  hookWordBudget,
  parseClock,
  recommendedHook,
} from "./hook";
import type { CreationState } from "./useCreation";

function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: Record<T, string>;
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-2">
      {(Object.keys(options) as T[]).map((key) => (
        <button
          key={key}
          type="button"
          role="radio"
          aria-checked={value === key}
          onClick={() => onChange(key)}
          className={
            "min-h-[40px] flex-1 whitespace-nowrap rounded-xl border px-3 py-2 text-sm font-semibold transition sm:flex-none " +
            (value === key
              ? "border-primary bg-primary-soft text-primary"
              : "border-line bg-surface text-ink-soft hover:border-primary/40 hover:text-ink")
          }
        >
          {options[key]}
        </button>
      ))}
    </div>
  );
}

function Section({
  index,
  title,
  desc,
  children,
}: {
  index: number;
  title: string;
  desc: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3 rounded-2xl border border-line bg-surface p-3.5 sm:p-4">
      <div className="flex items-start gap-3">
        <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">
          {index}
        </span>
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-ink">{title}</h3>
          <p className="text-xs text-ink-soft">{desc}</p>
        </div>
      </div>
      <div className="space-y-3 sm:pl-9">{children}</div>
    </section>
  );
}

function TimelinePreview({ hook, trimEnd }: { hook: Hook; trimEnd: number }) {
  const hasTeaser = hook.teaser_mode !== "off";
  return (
    <div className="space-y-1.5" aria-label="Xem trước bố cục video sau khi dựng hook">
      <div className="flex h-9 w-full overflow-hidden rounded-xl border border-line text-[11px] font-semibold">
        {hasTeaser && (
          <div
            className="flex shrink-0 items-center justify-center bg-primary px-2 text-white"
            style={{ width: "26%" }}
          >
            Teaser {hook.teaser_duration_sec.toFixed(1)}s
          </div>
        )}
        <div className="flex min-w-0 flex-1 items-center gap-1.5 truncate bg-primary-soft px-2 text-primary">
          {hook.trim_leading_silence && (
            <span className="shrink-0 rounded bg-surface px-1 py-0.5 text-[10px] text-ink-soft">
              ✂ đầu tĩnh
            </span>
          )}
          <span className="truncate">Nội dung chính</span>
        </div>
        {trimEnd > 0 && (
          <div
            className="flex shrink-0 items-center justify-center bg-surface-2 px-2 text-ink-soft line-through"
            style={{ width: "22%" }}
          >
            −{trimEnd}s cuối
          </div>
        )}
      </div>
      <p className="text-[11px] text-ink-soft">
        {hook.verbal_hook_mode !== "off"
          ? hasTeaser
            ? "Câu hook được đọc ngay từ 0:00 trên đoạn teaser, câu 1 phía sau giữ nguyên mốc."
            : "Câu hook thay cho câu thoại đầu tiên, giữ nguyên mốc thời gian."
          : hasTeaser
            ? "Teaser giữ âm thanh gốc (đã giảm theo mức âm gốc), không có lời lồng tiếng."
            : "Bật teaser hoặc câu hook để mở đầu đánh thẳng vào nỗi đau người xem."}
      </p>
    </div>
  );
}

export default function HookStep({
  state,
}: {
  state: Pick<CreationState, "options" | "patch">;
}) {
  const { options, patch } = state;
  const hook = hookOf(options);
  const setHook = (updates: Partial<Hook>) => patch({ hook: { ...hook, ...updates } });
  const [startText, setStartText] = useState(
    hook.teaser_start_sec != null ? clockLabel(hook.teaser_start_sec) : "",
  );
  useEffect(() => {
    const parsed = parseClock(startText);
    if (hook.teaser_start_sec != null && parsed !== hook.teaser_start_sec)
      setStartText(clockLabel(hook.teaser_start_sec));
    // Chi dong bo khi nap cau hinh cu / preset, khong ghi de tung phim nguoi dung dang go.
  }, [hook.teaser_start_sec]);

  const rate = options.dubbing.rate_percent;
  const windowSec = hookWindowSec(hook);
  const budget = hookWordBudget(windowSec, rate);
  const words = countWords(hook.verbal_hook_text);
  const readSec = estimateSpeechSeconds(words, rate);
  const tooLong = hook.verbal_hook_mode === "custom" && words > budget;
  const error = hookValidationError(options);
  const trimEnd = Number(options.source.trim_end_seconds ?? 0);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 rounded-2xl border border-line bg-surface-2 p-3.5 sm:flex-row sm:items-center sm:justify-between sm:p-4">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold text-ink">Hook 3 giây đầu (Giữ chân TikTok)</h2>
          <p className="text-xs text-ink-soft">
            Phần lớn người xem rời đi ở giây 0:01. Mở đầu bằng thành phẩm đang chạy kèm một câu
            đánh thẳng nỗi đau giúp giữ chân mạnh nhất. Mặc định tắt, video cũ không bị ảnh hưởng.
          </p>
        </div>
        <button
          type="button"
          className="btn-ghost shrink-0 text-xs"
          onClick={() => patch({ hook: recommendedHook(hook) })}
        >
          ⚡ Bật combo khuyên dùng
        </button>
      </div>

      <TimelinePreview hook={hook} trimEnd={trimEnd} />

      <Section
        index={1}
        title="Cắt đoạn mở đầu tĩnh / im lặng"
        desc="Tự bỏ khoảng im lặng dài hơn 0,8 giây ở đầu video, giữ 0,15 giây trước câu nói đầu tiên để không cụt chữ."
      >
        <label className="flex cursor-pointer items-center gap-3 text-sm text-ink">
          <input
            type="checkbox"
            className="h-5 w-5 accent-primary"
            checked={hook.trim_leading_silence}
            onChange={(e) => setHook({ trim_leading_silence: e.target.checked })}
          />
          Tự động cắt đầu tĩnh
        </label>
      </Section>

      <Section
        index={2}
        title="Ghép teaser thành phẩm lên đầu video"
        desc="Chiếu trước 1,5–3 giây khoảnh khắc ấn tượng nhất (giữ nguyên độ phân giải, FPS và âm thanh gốc), rồi mới vào nội dung chính."
      >
        <Segmented
          label="Chế độ teaser"
          value={hook.teaser_mode}
          options={TEASER_MODE_LABELS}
          onChange={(teaser_mode) => setHook({ teaser_mode })}
        />
        {hook.teaser_mode !== "off" && (
          <div className="space-y-3">
            <div>
              <label className="label" htmlFor="hook-teaser-duration">
                Độ dài teaser: {hook.teaser_duration_sec.toFixed(1)} giây
              </label>
              <input
                id="hook-teaser-duration"
                type="range"
                min={TEASER_MIN_SEC}
                max={TEASER_MAX_SEC}
                step={0.1}
                value={hook.teaser_duration_sec}
                className="w-full accent-primary"
                onChange={(e) => setHook({ teaser_duration_sec: Number(e.target.value) })}
              />
            </div>
            {hook.teaser_mode === "auto" ? (
              <p className="rounded-xl bg-surface-2 px-3 py-2 text-xs text-ink-soft">
                Tự chọn khoảnh khắc chuyển động và âm thanh mạnh nhất trong khoảng 55–85% thời
                lượng (tránh 15% cuối thường là quảng cáo), bắt đầu đúng điểm chuyển cảnh.
              </p>
            ) : (
              <div>
                <label className="label" htmlFor="hook-teaser-start">
                  Mốc bắt đầu teaser trong video gốc
                </label>
                <input
                  id="hook-teaser-start"
                  className="input"
                  inputMode="decimal"
                  placeholder="Ví dụ 1:35 hoặc 95"
                  value={startText}
                  onChange={(e) => {
                    setStartText(e.target.value);
                    setHook({ teaser_start_sec: parseClock(e.target.value) });
                  }}
                />
                <p className="mt-1 text-xs text-ink-soft">
                  Nhập phút:giây hoặc số giây. Nếu mốc nằm ngoài đoạn giữ lại, hệ thống tự căn
                  vào trong.
                </p>
              </div>
            )}
            <div>
              <label className="label" htmlFor="hook-badge">
                Chữ nổi trên teaser (không bắt buộc)
              </label>
              <input
                id="hook-badge"
                className="input"
                maxLength={BADGE_MAX_CHARS}
                placeholder="Ví dụ: Kết quả sau 3 ngày..."
                value={hook.teaser_badge_text ?? ""}
                onChange={(e) => setHook({ teaser_badge_text: e.target.value || null })}
              />
              <p className="mt-1 text-right text-[11px] text-ink-soft">
                {(hook.teaser_badge_text ?? "").length}/{BADGE_MAX_CHARS}
              </p>
            </div>
          </div>
        )}
      </Section>

      <Section
        index={3}
        title="Câu hook mở đầu"
        desc={
          hook.teaser_mode !== "off"
            ? `Đọc ngay từ 0:00 trên đoạn teaser ${hook.teaser_duration_sec.toFixed(1)} giây, kết thúc trước câu 1 phía sau.`
            : "Thay câu thoại đầu tiên (0:00–0:03) bằng câu đánh thẳng nỗi đau / tò mò."
        }
      >
        <Segmented
          label="Chế độ câu hook"
          value={hook.verbal_hook_mode}
          options={VERBAL_MODE_LABELS}
          onChange={(verbal_hook_mode) => setHook({ verbal_hook_mode })}
        />
        {hook.verbal_hook_mode === "auto_viral" && (
          <p className="rounded-xl bg-surface-2 px-3 py-2 text-xs text-ink-soft">
            AI viết 1 câu tối đa <strong className="text-ink">{budget} từ</strong> theo tinh thần
            “Vì quá lười…”, “Đừng … kiểu này nữa…”, “Tưởng … ai ngờ…” nhưng trung thực 100% với
            nội dung video, không bịa số liệu. Không có khóa Gemini thì giữ nguyên câu gốc.
          </p>
        )}
        {hook.verbal_hook_mode === "custom" && (
          <div>
            <label className="label" htmlFor="hook-verbal-text">
              Câu hook của bạn
            </label>
            <textarea
              id="hook-verbal-text"
              className="input min-h-[76px]"
              maxLength={VERBAL_MAX_CHARS}
              placeholder="Ví dụ: Đừng sạc iPhone kiểu này nữa..."
              value={hook.verbal_hook_text ?? ""}
              onChange={(e) => setHook({ verbal_hook_text: e.target.value || null })}
            />
            <p
              className={
                "mt-1 text-xs " +
                (tooLong ? "font-semibold text-amber-700 dark:text-amber-300" : "text-ink-soft")
              }
            >
              {words} từ · đọc ≈ {readSec.toFixed(1)} giây ở tốc độ {rate >= 0 ? "+" : ""}
              {rate}% ·{" "}
              {tooLong
                ? `dài hơn gợi ý ${budget} từ cho khung ${windowSec.toFixed(1)} giây — hệ thống sẽ tăng tốc nhẹ, nên rút gọn.`
                : `vừa khung ${windowSec.toFixed(1)} giây (tối đa ${budget} từ).`}
            </p>
          </div>
        )}
      </Section>

      {error && (
        <p
          role="alert"
          className="rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200"
        >
          {error}
        </p>
      )}
    </div>
  );
}
