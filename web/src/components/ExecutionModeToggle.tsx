export type ExecutionMode = "CLOUD_FREE_API" | "GPU_LOCAL";

interface ExecutionEngineToggleProps {
  mode: ExecutionMode;
  onChange: (mode: ExecutionMode) => void;
  compact?: boolean;
}

export default function ExecutionEngineToggle({
  mode,
  onChange,
  compact = false,
}: ExecutionEngineToggleProps) {
  if (compact) {
    return (
      <div className="inline-flex items-center rounded-xl bg-cream-soft p-1 border border-line shadow-xs">
        <button
          type="button"
          onClick={() => onChange("CLOUD_FREE_API")}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
            mode === "CLOUD_FREE_API"
              ? "bg-primary text-white shadow-sm"
              : "text-ink-soft hover:text-ink hover:bg-cream"
          }`}
          title="Cần Internet; dùng Groq và Gemini, không sử dụng GPU trên máy này"
        >
          <span>⚡</span> Dịch vụ đám mây
        </button>
        <button
          type="button"
          onClick={() => onChange("GPU_LOCAL")}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
            mode === "GPU_LOCAL"
              ? "bg-primary text-white shadow-sm"
              : "text-ink-soft hover:text-ink hover:bg-cream"
          }`}
          title="Xử lý bằng phần cứng trên máy tính của bạn"
        >
          <span>🖥️</span> GPU trên máy
        </button>
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-line bg-surface p-4 shadow-xs transition-all hover:shadow-md sm:p-5">
      <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-base font-bold text-ink">
            <span>⚙️</span> Chế độ xử lý AI
          </h3>
          <p className="mt-0.5 text-xs text-ink-soft">
            Lựa chọn hạ tầng xử lý AI cho tiến trình dịch và lồng tiếng của bạn
          </p>
        </div>
        <span
          className={`inline-flex w-fit shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-bold ${
            mode === "CLOUD_FREE_API"
              ? "border border-emerald-300 bg-emerald-100 text-emerald-800 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300"
              : "border border-indigo-300 bg-indigo-100 text-indigo-800 dark:border-indigo-500/35 dark:bg-indigo-500/15 dark:text-indigo-300"
          }`}
        >
          {mode === "CLOUD_FREE_API" ? "⚡ Đang dùng dịch vụ đám mây" : "🖥️ Đang dùng GPU trên máy"}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-2">
        {/* Option 1: Cloud API Free */}
        <div
          onClick={() => onChange("CLOUD_FREE_API")}
          className={`cursor-pointer rounded-xl border-2 p-3.5 transition-all sm:p-4 ${
            mode === "CLOUD_FREE_API"
              ? "border-primary bg-primary/5 shadow-sm dark:bg-primary/10"
              : "border-line bg-cream/40 hover:border-primary/50 hover:bg-cream-soft/60"
          }`}
        >
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 flex-1 items-start gap-2.5">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-500 text-lg text-white shadow-xs">
                ⚡
              </span>
              <div className="min-w-0 flex-1">
                <h4 className="text-sm font-bold text-ink">Dịch vụ đám mây (Khuyên dùng)</h4>
                <span className="mt-1 inline-block max-w-full rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold leading-snug text-emerald-700 whitespace-normal break-words dark:bg-emerald-500/15 dark:text-emerald-300">
                  Gemini STT + Dịch thuật ngữ + Giọng nam đồng nhất
                </span>
              </div>
            </div>
            <input
              type="radio"
              name="execution_mode"
              checked={mode === "CLOUD_FREE_API"}
              onChange={() => onChange("CLOUD_FREE_API")}
              className="mt-1 h-4 w-4 shrink-0 text-primary focus:ring-primary"
            />
          </div>
          <ul className="mt-3 text-xs text-ink-soft space-y-1.5">
            <li className="flex items-center gap-1.5">
              <span className="text-emerald-500 font-bold">✓</span> Không sử dụng GPU trên máy này
            </li>
            <li className="flex items-center gap-1.5">
              <span className="text-emerald-500 font-bold">✓</span> Groq (nhận dạng lời nói Whisper v3)
            </li>
            <li className="flex items-center gap-1.5">
              <span className="text-emerald-500 font-bold">✓</span> Gemini (dịch theo ngữ cảnh)
            </li>
            <li className="flex items-center gap-1.5">
              <span className="text-emerald-500 font-bold">✓</span> Edge-TTS (giọng đọc AI tự nhiên)
            </li>
          </ul>
        </div>

        {/* Option 2: GPU Local */}
        <div
          onClick={() => onChange("GPU_LOCAL")}
          className={`cursor-pointer rounded-xl border-2 p-3.5 transition-all sm:p-4 ${
            mode === "GPU_LOCAL"
              ? "border-primary bg-primary/5 shadow-sm dark:bg-primary/10"
              : "border-line bg-cream/40 hover:border-primary/50 hover:bg-cream-soft/60"
          }`}
        >
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 flex-1 items-start gap-2.5">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-lg text-white shadow-xs">
                🖥️
              </span>
              <div className="min-w-0 flex-1">
                <h4 className="text-sm font-bold text-ink">GPU trên máy tính</h4>
                <span className="mt-1 inline-block max-w-full rounded-md bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold leading-snug text-indigo-700 whitespace-normal break-words dark:bg-indigo-500/15 dark:text-indigo-300">
                  Cần GPU NVIDIA (từ 6 GB bộ nhớ)
                </span>
              </div>
            </div>
            <input
              type="radio"
              name="execution_mode"
              checked={mode === "GPU_LOCAL"}
              onChange={() => onChange("GPU_LOCAL")}
              className="mt-1 h-4 w-4 shrink-0 text-primary focus:ring-primary"
            />
          </div>
          <ul className="mt-3 text-xs text-ink-soft space-y-1.5">
            <li className="flex items-center gap-1.5">
              <span className="text-indigo-500 font-bold">✓</span> Xử lý trên máy, không gửi dữ liệu qua dịch vụ ngoài
            </li>
            <li className="flex items-center gap-1.5">
              <span className="text-indigo-500 font-bold">✓</span> Faster-Whisper + Pyannote (nhận diện người nói)
            </li>
            <li className="flex items-center gap-1.5">
              <span className="text-indigo-500 font-bold">✓</span> DeepFilterNet (lọc tạp âm)
            </li>
            <li className="flex items-center gap-1.5">
              <span className="text-indigo-500 font-bold">✓</span> VieNeu-TTS (nhân bản giọng nói)
            </li>
          </ul>
        </div>
      </div>
    </div>
  );
}
