import Spinner from "../../components/Spinner";

import { formatEngineLabel, languageName } from "../../lib/job_options";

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
  const targetLanguages = languages?.targets?.length ? languages.targets : ["vi"];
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
                    voice: voices[0]?.id ?? "local:tien-dat",
                  },
                })
              }
            >
              {targetLanguages.map((l) => (
                <option key={l} value={l}>
                  {languageName(l)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="label">Giọng đọc offline trên máy</label>
            {voicesLoading && (
              <p className="flex items-center gap-2 py-2 text-sm text-ink-soft">
                <Spinner /> Đang tải danh sách giọng...
              </p>
            )}
            <div className="grid max-h-64 gap-2 overflow-y-auto sm:grid-cols-2">
              {voices.map((v) => (
                <button
                  type="button"
                  key={v.id}
                  onClick={() =>
                    patch({
                      dubbing: {
                        ...options.dubbing,
                        voice: v.id,
                        pitch_hz: 0,
                        prefer_quality: false,
                      },
                    })
                  }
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
              Giọng offline (ZeroTTS &amp; VieNeu v3 Turbo) chạy hoàn toàn trên máy, không giới hạn
              quota và giữ đồng nhất 1 giọng nam cho cả video.
            </p>
          </div>

          <div className="grid gap-4">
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
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              className="btn-ghost"
              onClick={() => previewVoice.mutate()}
              disabled={!selected || previewVoice.isPending}
            >
              ▶ Nghe thử giọng này
            </button>
            {previewVoice.isPending && (
              <>
                <Spinner /> Đang tạo mẫu...
              </>
            )}
            {sampleUrl && (
              <>
                <span className="text-xs text-ink-soft">
                  Đang nghe {formatEngineLabel(previewVoice.data?.engine)}
                </span>
                <audio ref={audioRef} controls src={sampleUrl} className="h-9" />
              </>
            )}
          </div>
          {previewVoice.isError && (
            <p className="text-xs text-rose-700">
              Không tạo được mẫu giọng offline. Hãy kiểm tra bộ mô hình TTS trên máy.
            </p>
          )}
        </>
      )}
    </div>
  );
}
