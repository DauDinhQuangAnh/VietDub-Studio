import Spinner from "../../components/Spinner";

import {
  formatEngineLabel,
  HTX_CLEAR,
  isLocalVoice,
  languageName,
  localVoiceEngine,
  pitchLabel,
} from "../../lib/job_options";

import type { CreationState } from "./useCreation";

export default function VoiceStep({
  state,
}: {
  state: Pick<
    CreationState,
    | "audioRef"
    | "languages"
    | "options"
    | "patch"
    | "previewVoice"
    | "sampleUrl"
    | "voices"
    | "voicesLoading"
  >;
}) {
  const {
    audioRef,
    languages,
    options,
    patch,
    previewVoice,
    sampleUrl,
    voices,
    voicesLoading,
  } = state;
  const selected = options.dubbing.voice ?? voices[0]?.id;
  const geminiSelected = selected?.startsWith("gemini:");
  const localSelected = isLocalVoice(selected);
  const clear = selected === HTX_CLEAR;
  const primary = clear
    ? "gtts"
    : geminiSelected
      ? "gemini"
      : localSelected
        ? (localVoiceEngine(selected) ?? "vieneu")
        : "edge";
  return (
    <div className="space-y-5">
      <h2 className="text-lg font-semibold">Giọng đọc và cách diễn đạt</h2>
      <label className="flex items-center gap-3">
        <input
          type="checkbox"
          className="h-5 w-5 accent-primary"
          checked={options.dubbing.enabled}
          onChange={(e) => patch({ dubbing: { ...options.dubbing, enabled: e.target.checked } })}
        />
        <span>Lồng tiếng tự động sau khi tạo phụ đề</span>
      </label>

      {options.dubbing.enabled && (
        <>
          <div>
            <label className="label">Ngôn ngữ lồng tiếng</label>
            <select
              className="input"
              value={options.dubbing.target_language}
              onChange={(e) =>
                patch({
                  dubbing: {
                    ...options.dubbing,
                    target_language: e.target.value,
                    voice: null,
                  },
                })
              }
            >
              {languages?.targets.map((l) => (
                <option key={l} value={l}>
                  {languageName(l)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="label">Giọng đọc</label>
            {voicesLoading && (
              <p className="flex items-center gap-2 py-2 text-sm text-ink-soft">
                <Spinner /> Đang tải danh sách giọng...
              </p>
            )}
            <div className="grid max-h-64 gap-2 overflow-y-auto sm:grid-cols-2">
              {voices.map((v) => (
                <button
                  key={v.id}
                  onClick={() => patch({
                    dubbing: {
                      ...options.dubbing,
                      voice: v.id,
                      ...(v.id === HTX_CLEAR && !clear ? { pitch_hz: 0, prefer_quality: false } : {}),
                      ...(isLocalVoice(v.id) ? { pitch_hz: 0, prefer_quality: false } : {}),
                      ...(clear && v.id !== HTX_CLEAR && !isLocalVoice(v.id)
                        ? { pitch_hz: v.id === "vi-preset:tiktok_review" ? 20 : 0 }
                        : {}),
                    },
                  })}
                  className={
                    "rounded-lg border px-3 py-2 text-left text-sm transition " +
                    ((options.dubbing.voice ?? voices[0]?.id) === v.id
                      ? "border-primary bg-primary-soft"
                      : "border-line bg-surface hover:border-primary/40")
                  }
                >
                  <span className="font-medium">
                    {v.recommended && "★ "}
                    {v.label}
                  </span>
                  <p className="text-xs text-ink-soft">{v.style}</p>
                </button>
              ))}
            </div>
            <p className="mt-1 text-xs text-ink-soft">
              {clear
                ? "HTX Clear dùng gTTS tiếng Việt và giữ cùng một giọng cho cả video. Cao độ được cân chỉnh theo trung vị của phần lời."
                : localSelected
                  ? "Giọng offline chạy hoàn toàn trên máy (không cần mạng, không giới hạn quota) và giữ đồng nhất 1 giọng nam cho cả video."
                  : "★ = giọng phù hợp với ngôn ngữ. Video có nhiều người nói sẽ được tự động gán thêm các giọng khác nhau."}
            </p>
          </div>

          <div className={localSelected ? "grid gap-4" : "grid gap-4 sm:grid-cols-2"}>
            <div>
              <label className="label">
                Tốc độ nói: {options.dubbing.rate_percent > 0 ? "+" : ""}
                {options.dubbing.rate_percent}%
              </label>
              <input
                type="range"
                min={-50}
                max={50}
                value={options.dubbing.rate_percent}
                className="w-full accent-primary"
                onChange={(e) =>
                  patch({
                    dubbing: {
                      ...options.dubbing,
                      rate_percent: Number(e.target.value),
                    },
                  })
                }
              />
            </div>
            {!localSelected && (
              <div>
                <label className="label">
                  {clear ? "Cao độ mục tiêu" : "Cao độ"} {pitchLabel(selected, options.dubbing.pitch_hz)}
                </label>
                <input
                  type="range"
                  min={-20}
                  max={20}
                  value={options.dubbing.pitch_hz}
                  className="w-full accent-primary"
                  onChange={(e) =>
                    patch({
                      dubbing: {
                        ...options.dubbing,
                        pitch_hz: Number(e.target.value),
                      },
                    })
                  }
                />
              </div>
            )}
          </div>

          {!clear && !geminiSelected && !localSelected && (
            <label className="flex items-start gap-3 rounded-lg border border-line p-3">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 shrink-0 accent-primary"
                checked={!!options.dubbing.prefer_quality}
                onChange={(e) =>
                  patch({ dubbing: { ...options.dubbing, prefer_quality: e.target.checked } })
                }
              />
              <span className="text-sm">
                <strong>Ưu tiên chất lượng giọng cho video dài</strong>
                <span className="mt-1 block text-xs text-ink-soft">
                  Nếu Edge lỗi và đã cấu hình khóa Gemini, thử Gemini trước gTTS cả với video dài.
                  Có thể mất thêm thời gian và dùng hạn mức Gemini.
                </span>
              </span>
            </label>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button
              className="btn-ghost"
              onClick={() => previewVoice.mutate("auto")}
              disabled={!selected || previewVoice.isPending}
            >
              ▶ Nghe thử giọng này
            </button>
            {!clear && !geminiSelected && !localSelected && options.dubbing.prefer_quality && (
              <button
                className="btn-ghost"
                onClick={() => previewVoice.mutate("gemini")}
                disabled={!selected || previewVoice.isPending}
              >
                ▶ Thử Gemini
              </button>
            )}
            {!clear && !localSelected && <button
              className="btn-ghost"
              onClick={() => previewVoice.mutate("gtts")}
              disabled={!selected || previewVoice.isPending}
            >
              ▶ Thử giọng dự phòng gTTS
            </button>}
            {previewVoice.isPending && <><Spinner /> Đang tạo mẫu...</>}
          </div>
          {sampleUrl && (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <span role="status">
                Đang nghe {clear ? "HTX Clear · " + pitchLabel(selected, options.dubbing.pitch_hz) : formatEngineLabel(previewVoice.data?.engine)}
                {previewVoice.data?.engine && previewVoice.data.engine !== primary && " (dự phòng)"}
              </span>
              <audio ref={audioRef} controls src={sampleUrl} />
            </div>
          )}
          {previewVoice.isError && (
            <p className="text-sm text-red-600 dark:text-rose-400">Không tạo được mẫu giọng. Hãy kiểm tra kết nối và hạn mức dịch vụ.</p>
          )}
        </>
      )}
    </div>
  );
}
