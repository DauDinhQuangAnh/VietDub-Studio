import { Link } from "react-router-dom";

import Spinner from "../../components/Spinner";

import { LOCKED_VI_VOICE, isVoiceLocked, languageName } from "../../lib/job_options";

import type { CreationState } from "./useCreation";

export default function VoiceStep({
  state,
}: {
  state: Pick<
    CreationState,
    | "audioRef"
    | "customVoices"
    | "languages"
    | "options"
    | "patch"
    | "previewVoice"
    | "sampleUrl"
    | "usingClonedVoice"
    | "voices"
    | "voicesLoading"
  >;
}) {
  const {
    audioRef,
    customVoices,
    languages,
    options,
    patch,
    previewVoice,
    sampleUrl,
    usingClonedVoice,
    voices,
    voicesLoading,
  } = state;
  const voiceLocked = isVoiceLocked(options.dubbing.target_language);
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
                    ...(isVoiceLocked(e.target.value) ? LOCKED_VI_VOICE : {}),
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
            <label className="label">Kiểu giọng đọc</label>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => patch({ dubbing: { ...options.dubbing, custom_voice_id: null } })}
                className={
                  "rounded-lg border px-3 py-2 text-sm transition " +
                  (!usingClonedVoice
                    ? "border-primary bg-primary-soft"
                    : "border-line bg-surface hover:border-primary/40")
                }
              >
                Giọng có sẵn
              </button>
              <button
                type="button"
                disabled={customVoices.length === 0}
                onClick={() =>
                  patch({
                    dubbing: {
                      ...options.dubbing,
                      custom_voice_id: customVoices[0]?.id ?? null,
                    },
                  })
                }
                className={
                  "rounded-lg border px-3 py-2 text-sm transition disabled:cursor-not-allowed disabled:opacity-40 " +
                  (usingClonedVoice
                    ? "border-primary bg-primary-soft"
                    : "border-line bg-surface hover:border-primary/40")
                }
              >
                Giọng đã tạo
              </button>
            </div>
            {customVoices.length === 0 && (
              <p className="mt-1 text-xs text-ink-soft">
                Chưa có giọng nào được tạo. Hãy tạo giọng tại{" "}
                <Link to="/voices" className="underline">
                  Giọng của tôi
                </Link>
                .
              </p>
            )}
          </div>

          {usingClonedVoice ? (
            <div>
              <label className="label">Chọn giọng đã tạo</label>
              <select
                className="input"
                value={options.dubbing.custom_voice_id ?? ""}
                onChange={(e) =>
                  patch({
                    dubbing: { ...options.dubbing, custom_voice_id: e.target.value },
                  })
                }
              >
                {customVoices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-xs text-ink-soft">
                Giọng đã tạo áp dụng cho toàn bộ video (chưa hỗ trợ gán riêng theo từng người nói,
                và bỏ qua tốc độ nói/cao độ bên dưới).
              </p>
            </div>
          ) : (
            <>
              {voiceLocked ? (
                <div className="rounded-lg border border-primary bg-primary-soft px-3 py-2 text-sm">
                  <p className="font-medium">
                    Giọng đọc cố định:{" "}
                    {voices.find((v) => v.id === LOCKED_VI_VOICE.voice)?.label ??
                      "NamMinh — Review Công Nghệ TikTok (nam)"}
                  </p>
                  <p className="text-xs text-ink-soft">
                    Tốc độ +{LOCKED_VI_VOICE.rate_percent}% · Cao độ +{LOCKED_VI_VOICE.pitch_hz}Hz.
                    Giọng tiếng Việt đã được khóa cứng cho mọi video, không đổi được.
                  </p>
                </div>
              ) : (
                <>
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
                          onClick={() => patch({ dubbing: { ...options.dubbing, voice: v.id } })}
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
                      ★ = giọng phù hợp với ngôn ngữ. Video có nhiều người nói sẽ được tự động gán thêm
                      các giọng khác nhau.
                    </p>
                  </div>

                  <div className="grid gap-4 sm:grid-cols-2">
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
                    <div>
                      <label className="label">
                        Cao độ: {options.dubbing.pitch_hz > 0 ? "+" : ""}
                        {options.dubbing.pitch_hz}Hz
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
                  </div>
                </>
              )}

              <div className="flex items-center gap-3">
                <button
                  className="btn-ghost"
                  onClick={() => previewVoice.mutate()}
                  disabled={previewVoice.isPending}
                >
                  {previewVoice.isPending && <Spinner />}
                  {previewVoice.isPending ? "Đang tạo mẫu..." : "▶ Nghe thử giọng này"}
                </button>
                {sampleUrl && <audio ref={audioRef} controls src={sampleUrl} />}
              </div>
              {previewVoice.isError && (
                <p className="text-sm text-red-600 dark:text-rose-400">Không tạo được mẫu giọng (cần internet).</p>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
