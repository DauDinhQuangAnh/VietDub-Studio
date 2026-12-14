import { Link } from "react-router-dom";

import type { DashboardState } from "./useDashboard";

export default function QuickStart({
  state,
}: {
  state: Pick<
    DashboardState,
    | "activeQuickPreset"
    | "handleQuickStart"
    | "quickPresetId"
    | "quickUrl"
    | "savedPresets"
    | "setQuickPresetId"
    | "setQuickUrl"
  >;
}) {
  const {
    activeQuickPreset,
    handleQuickStart,
    quickPresetId,
    quickUrl,
    savedPresets,
    setQuickPresetId,
    setQuickUrl,
  } = state;
  return (
    <div className="max-w-3xl">
      <h1 className="mt-3 text-2xl font-extrabold tracking-tight sm:text-3xl">
        Dịch & lồng tiếng video chỉ trong 1 bước
      </h1>
      <p className="mt-2 text-sm leading-relaxed text-slate-300">
        {activeQuickPreset?.description ||
          "Dán đường dẫn YouTube, TikTok hoặc Bilibili để tự động áp dụng Bộ lưu Review Công nghệ HTX (GPU RTX, giọng nam +10Hz/+8%, giữ nhạc nền gốc AI 95%, phụ đề Karaoke Pop, chuẩn -14 LUFS)."}
      </p>

      {savedPresets.length > 0 && (
        <div className="no-scrollbar mt-3 flex items-center gap-2 overflow-x-auto pb-0.5 sm:flex-wrap sm:overflow-visible">
          <span className="shrink-0 text-[11px] font-semibold text-slate-400">Bộ lưu:</span>
          {savedPresets.map((preset) => {
            const active = (activeQuickPreset?.id ?? quickPresetId) === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                onClick={() => setQuickPresetId(preset.id)}
                className={
                  "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1 text-xs font-semibold transition " +
                  (active
                    ? "bg-emerald-500 text-white shadow-sm ring-1 ring-emerald-300/60"
                    : "bg-white/10 text-slate-200 ring-1 ring-white/15 hover:bg-white/15")
                }
              >
                <span>{preset.id === "htx_tech_review" ? "⭐" : "📦"}</span>
                <span>{preset.name}</span>
              </button>
            );
          })}
        </div>
      )}

      <form
        onSubmit={handleQuickStart}
        className="mt-5 flex flex-col gap-2.5 sm:flex-row sm:items-center"
      >
        <div className="relative flex-1">
          <input
            type="url"
            value={quickUrl}
            onChange={(e) => setQuickUrl(e.target.value)}
            placeholder="Dán link YouTube (vd. https://www.youtube.com/watch?v=...)"
            className="w-full rounded-xl border border-white/15 bg-white/10 px-4 py-3 text-base text-white placeholder:text-slate-400 outline-none backdrop-blur transition focus:border-orange-400 focus:bg-white/15 focus:ring-4 focus:ring-orange-500/20 sm:text-sm"
          />
        </div>
        <div className="grid grid-cols-2 gap-2 sm:flex sm:items-center">
          <button
            type="submit"
            className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl bg-primary px-3 py-3 text-xs font-semibold text-white shadow-md transition hover:bg-primary-hover active:scale-[0.98] sm:gap-2 sm:px-5 sm:text-sm"
          >
            <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="currentColor">
              <path d="M8 5v14l11-7z" />
            </svg>
            Lồng tiếng ngay
          </button>
          <Link
            to="/studio/new"
            className="inline-flex min-h-[44px] shrink-0 items-center justify-center whitespace-nowrap rounded-xl border border-white/20 bg-white/5 px-3 py-3 text-xs font-medium text-white transition hover:bg-white/10 sm:px-4 sm:text-sm"
          >
            Tải tệp lên
          </Link>
        </div>
      </form>
    </div>
  );
}
