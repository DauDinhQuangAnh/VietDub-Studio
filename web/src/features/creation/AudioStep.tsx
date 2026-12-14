import BackgroundMusicEditor from "../../components/BackgroundMusicEditor";

import { RENDER_QUALITY_CHOICES } from "../../lib/job_options";
import { defaultOptions } from "../../lib/api_models";

import type { CreationState } from "./useCreation";

export default function AudioStep({
  state,
}: {
  state: Pick<CreationState, "bgmFile" | "fromJobId" | "options" | "patch" | "setBgmFile">;
}) {
  const { bgmFile, fromJobId, options, patch, setBgmFile } = state;
  return (
    <div>
      <div className="grid gap-6 sm:grid-cols-2">
        <div className="space-y-5">
          <h2 className="text-lg font-semibold">Phối âm</h2>
          <div>
            <label className="label">
              Âm lượng âm gốc: {Math.round(options.audio.original_volume * 100)}%
            </label>
            <input
              type="range"
              min={0}
              max={100}
              value={Math.round(options.audio.original_volume * 100)}
              className="w-full accent-primary"
              onChange={(e) =>
                patch({
                  audio: {
                    ...options.audio,
                    original_volume: Number(e.target.value) / 100,
                    ducking: Number(e.target.value) === 0 ? false : options.audio.ducking,
                  },
                })
              }
            />
            <p className="text-xs text-ink-soft">
              0% = xóa hẳn tiếng gốc · &gt;0% = giữ nhạc nền (kiểu thuyết minh)
            </p>
          </div>
          <div>
            <label className="label">
              Âm lượng giọng lồng tiếng: {Math.round(options.audio.dub_volume * 100)}%
            </label>
            <input
              type="range"
              min={50}
              max={150}
              value={Math.round(options.audio.dub_volume * 100)}
              className="w-full accent-primary"
              onChange={(e) =>
                patch({
                  audio: { ...options.audio, dub_volume: Number(e.target.value) / 100 },
                })
              }
            />
          </div>
          <label className="flex items-center gap-3">
            <input
              type="checkbox"
              className="h-5 w-5 accent-primary"
              disabled={options.audio.original_volume === 0}
              checked={options.audio.ducking}
              onChange={(e) => patch({ audio: { ...options.audio, ducking: e.target.checked } })}
            />
            <span>
              Giảm âm gốc khi có lời thoại{" "}
              <span className="text-sm text-ink-soft">(tự giảm âm nền khi có lời)</span>
            </span>
          </label>
          <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/60 p-3.5 dark:border-indigo-500/30 dark:bg-indigo-500/10">
            <label className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                className="mt-0.5 h-5 w-5 accent-indigo-600"
                checked={Boolean(options.audio.preserve_original_music)}
                onChange={(e) => {
                  const checked = e.target.checked;
                  patch({
                    audio: {
                      ...options.audio,
                      preserve_original_music: checked,
                      original_music_volume: options.audio.original_music_volume ?? 0.95,
                      original_music_ducking: options.audio.original_music_ducking ?? true,
                      original_volume: checked ? 0 : options.audio.original_volume,
                      ducking: checked ? false : options.audio.ducking,
                    },
                  });
                }}
              />
              <span className="text-sm">
                <strong className="text-indigo-950 dark:text-indigo-200">
                  🎼 Tách lời gốc bằng AI & giữ nhạc nền gốc của video (UVR MDX-Net)
                </strong>
                <span className="mt-0.5 block text-xs text-indigo-900/80 dark:text-indigo-300/80">
                  Tự động xóa giọng nói nước ngoài gốc, giữ nguyên nhạc nền & hiệu ứng âm thanh
                  (SFX) của video rồi hạ nhẹ (~4 dB) khi giọng lồng tiếng Việt đọc.
                </span>
              </span>
            </label>
            {options.audio.preserve_original_music && (
              <div className="space-y-2.5 border-t border-indigo-200/70 pt-2.5 dark:border-indigo-500/25">
                <div>
                  <label className="label text-indigo-950 dark:text-indigo-200">
                    Âm lượng nhạc nền gốc:{" "}
                    {Math.round((options.audio.original_music_volume ?? 0.95) * 100)}%
                  </label>
                  <input
                    type="range"
                    min={20}
                    max={120}
                    step={5}
                    value={Math.round((options.audio.original_music_volume ?? 0.95) * 100)}
                    className="w-full accent-indigo-600"
                    onChange={(e) =>
                      patch({
                        audio: {
                          ...options.audio,
                          original_music_volume: Number(e.target.value) / 100,
                        },
                      })
                    }
                  />
                  <p className="text-[11px] text-indigo-900/75 dark:text-indigo-300/80">
                    Khuyên dùng 90–100% (chỉ hạ nhẹ ~4 dB khi có giọng đọc để giữ trọn không khí &
                    SFX gốc).
                  </p>
                </div>
                <label className="flex cursor-pointer items-center gap-2.5 text-xs font-medium text-indigo-950 dark:text-indigo-200">
                  <input
                    type="checkbox"
                    className="h-4 w-4 accent-indigo-600"
                    checked={options.audio.original_music_ducking ?? true}
                    onChange={(e) =>
                      patch({
                        audio: {
                          ...options.audio,
                          original_music_ducking: e.target.checked,
                        },
                      })
                    }
                  />
                  <span>Tự giảm nhẹ nhạc nền gốc khi đang đọc lời Việt (Auto-Ducking)</span>
                </label>
              </div>
            )}
          </div>
          <label className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50/50 p-3 dark:border-emerald-500/30 dark:bg-emerald-500/10">
            <input
              type="checkbox"
              className="mt-0.5 h-5 w-5 accent-emerald-600"
              checked={options.audio.broadcast_mastering ?? true}
              onChange={(e) =>
                patch({
                  audio: { ...options.audio, broadcast_mastering: e.target.checked },
                })
              }
            />
            <span className="text-sm">
              <strong className="text-emerald-900 dark:text-emerald-200">Chuẩn hóa phát sóng Broadcast (-14 LUFS)</strong>
              <span className="mt-0.5 block text-xs text-emerald-800/80 dark:text-emerald-300/80">
                Lọc tạp âm trầm 75Hz, nâng EQ giọng ấm/sắc nét và cân bằng âm lượng chuẩn
                YouTube/TikTok.
              </span>
            </span>
          </label>
        </div>
        <div className="space-y-5">
          <h2 className="text-lg font-semibold">Đầu ra</h2>
          <div>
            <label className="label">Định dạng</label>
            <select
              className="input"
              value={options.output.format}
              onChange={(e) =>
                patch({
                  output: {
                    ...options.output,
                    format: e.target.value as "mp4" | "mkv",
                  },
                })
              }
            >
              <option value="mp4">MP4</option>
              <option value="mkv">MKV</option>
            </select>
          </div>
          <div>
            <label className="label">Tốc độ dựng (khi gắn phụ đề cứng)</label>
            <select
              className="input"
              value={options.output.quality}
              onChange={(e) =>
                patch({
                  output: {
                    ...options.output,
                    quality: e.target.value as "fast" | "balanced" | "high",
                  },
                })
              }
            >
              {RENDER_QUALITY_CHOICES.map((q) => (
                <option key={q.value} value={q.value}>
                  {q.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>
      <BackgroundMusicEditor
        value={options.background_music ?? defaultOptions().background_music!}
        file={bgmFile}
        reusedJobId={fromJobId}
        onChange={(nextBgm) => patch({ background_music: nextBgm })}
        onFileChange={setBgmFile}
      />
    </div>
  );
}
