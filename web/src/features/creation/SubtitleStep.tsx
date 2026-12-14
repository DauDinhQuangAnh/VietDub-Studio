import SubtitlePlayground from "../../components/SubtitlePlayground";

import { FONT_CHOICES } from "../../lib/job_options";

import type { CreationState } from "./useCreation";

export default function SubtitleStep({
  state,
}: {
  state: Pick<CreationState, "options" | "patch">;
}) {
  const { options, patch } = state;
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold">Studio phụ đề & Hiệu ứng động</h2>
          <p className="text-xs text-ink-soft">
            Chọn hiệu ứng viral cho TikTok/Shorts/YouTube và căn chỉnh trực tiếp trên khung hình
            16:9 hoặc 9:16.
          </p>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-2.5 rounded-xl border border-line bg-cream-soft px-3.5 py-2 text-sm font-medium text-ink">
          <input
            type="checkbox"
            className="h-4 w-4 accent-primary"
            checked={options.subtitle.burn_in}
            onChange={(e) =>
              patch({ subtitle: { ...options.subtitle, burn_in: e.target.checked } })
            }
          />
          <span>Gắn phụ đề cứng vào video</span>
        </label>
      </div>

      {/* Interactive Animated Subtitle Playground */}
      <SubtitlePlayground
        style={options.subtitle.style}
        burnIn={options.subtitle.burn_in}
        onEnableBurnIn={() => patch({ subtitle: { ...options.subtitle, burn_in: true } })}
        onChange={(stylePatch) =>
          patch({
            subtitle: {
              ...options.subtitle,
              style: { ...options.subtitle.style, ...stylePatch },
            },
          })
        }
      />

      {/* Typography & Color Fine-Tuning */}
      <div className="rounded-xl border border-line bg-cream-soft/50 p-4">
        <p className="mb-3 text-xs font-bold uppercase tracking-wide text-ink-soft">
          Tinh chỉnh kiểu chữ & Màu cơ bản
        </p>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label className="label">Phông chữ</label>
            <select
              className="input"
              value={options.subtitle.style.font}
              onChange={(e) =>
                patch({
                  subtitle: {
                    ...options.subtitle,
                    style: { ...options.subtitle.style, font: e.target.value },
                  },
                })
              }
            >
              {FONT_CHOICES.map((f) => (
                <option key={f}>{f}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="label">Cỡ chữ: {options.subtitle.style.font_size}px</label>
            <input
              type="range"
              min={24}
              max={96}
              value={options.subtitle.style.font_size}
              className="mt-2 w-full accent-primary"
              onChange={(e) =>
                patch({
                  subtitle: {
                    ...options.subtitle,
                    style: {
                      ...options.subtitle.style,
                      font_size: Number(e.target.value),
                    },
                  },
                })
              }
            />
          </div>
          <div>
            <label className="label">Màu chữ chính</label>
            <input
              type="color"
              className="h-10 w-full cursor-pointer rounded-lg border border-line bg-surface p-1"
              value={options.subtitle.style.text_color}
              onChange={(e) =>
                patch({
                  subtitle: {
                    ...options.subtitle,
                    style: { ...options.subtitle.style, text_color: e.target.value },
                  },
                })
              }
            />
          </div>
          <div>
            <label className="label">Màu hộp nền</label>
            <input
              type="color"
              className="h-10 w-full cursor-pointer rounded-lg border border-line bg-surface p-1"
              value={options.subtitle.style.background_color}
              onChange={(e) =>
                patch({
                  subtitle: {
                    ...options.subtitle,
                    style: {
                      ...options.subtitle.style,
                      background_color: e.target.value,
                    },
                  },
                })
              }
            />
          </div>
          <label className="flex cursor-pointer items-center gap-3 self-end pb-2 sm:col-span-2">
            <input
              type="checkbox"
              className="h-4 w-4 accent-primary"
              checked={options.subtitle.style.opaque_box}
              onChange={(e) =>
                patch({
                  subtitle: {
                    ...options.subtitle,
                    style: { ...options.subtitle.style, opaque_box: e.target.checked },
                  },
                })
              }
            />
            <span className="text-sm text-ink">Hộp nền đặc sau chữ (chế độ Cổ điển / Cinema)</span>
          </label>
        </div>
      </div>
    </div>
  );
}
