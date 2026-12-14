import {
  languageName,
  PRONUNCIATION_DOMAIN_CHOICES,
  TRANSLATE_PRESETS,
} from "../../lib/job_options";

import type { CreationState } from "./useCreation";

export default function TranslationStep({
  state,
}: {
  state: Pick<CreationState, "options" | "patch" | "presetIndex" | "setPresetIndex" | "setStep">;
}) {
  const { options, patch, presetIndex, setPresetIndex, setStep } = state;
  return (
    <div className="space-y-5">
      <h2 className="text-lg font-semibold">Ngữ cảnh dịch</h2>
      <p className="rounded-lg bg-cream px-4 py-2 text-sm text-ink-soft">
        {options.dubbing.enabled ? (
          <>
            Đang dịch và lồng tiếng sang{" "}
            <strong>{languageName(options.dubbing.target_language)}</strong> — đổi ngôn ngữ ở{" "}
            <button type="button" className="underline" onClick={() => setStep(1)}>
              Bước 2 · Giọng đọc
            </button>
            .
          </>
        ) : (
          <>
            Tính năng lồng tiếng đang <strong>tắt</strong> ở Bước 2 nên bản dịch sẽ không được tạo.
          </>
        )}
      </p>
      <div>
        <label className="label">Cách trình bày phụ đề dịch</label>
        <div className="flex flex-wrap gap-2">
          {TRANSLATE_PRESETS.map((p, i) => (
            <button
              key={p.label}
              onClick={() => {
                setPresetIndex(i);
                patch({
                  translation: {
                    ...options.translation,
                    max_chars_per_line: p.maxChars,
                    max_lines: p.maxLines,
                  },
                });
              }}
              className={presetIndex === i ? "btn-primary" : "btn-ghost"}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      <div>
        <div className="flex items-center justify-between">
          <label className="label">
            Chủ đề và lĩnh vực (đã chọn{" "}
            {(options.translation.pronunciation_domains || ["it"]).length} /{" "}
            {PRONUNCIATION_DOMAIN_CHOICES.length})
          </label>
          <div className="flex items-center gap-2 text-xs">
            <button
              type="button"
              className="text-primary hover:underline font-medium"
              onClick={() =>
                patch({
                  translation: {
                    ...options.translation,
                    pronunciation_domains: PRONUNCIATION_DOMAIN_CHOICES.map((d) => d.id),
                  },
                })
              }
            >
              Chọn tất cả
            </button>
            <span className="text-line">|</span>
            <button
              type="button"
              className="text-ink-soft hover:underline"
              onClick={() =>
                patch({
                  translation: {
                    ...options.translation,
                    pronunciation_domains: ["it"],
                  },
                })
              }
            >
              Mặc định (công nghệ thông tin)
            </button>
          </div>
        </div>

        <div className="space-y-3 pt-1">
          {Array.from(new Set(PRONUNCIATION_DOMAIN_CHOICES.map((d) => d.category))).map(
            (category) => (
              <div key={category} className="rounded-lg border border-line/60 bg-cream/30 p-2.5">
                <p className="mb-2 text-xs font-semibold text-ink-soft uppercase tracking-wider">
                  {category}
                </p>
                <div className="flex flex-wrap gap-2">
                  {PRONUNCIATION_DOMAIN_CHOICES.filter((d) => d.category === category).map(
                    (dom) => {
                      const selected = (
                        options.translation.pronunciation_domains || ["it"]
                      ).includes(dom.id);
                      return (
                        <button
                          key={dom.id}
                          type="button"
                          onClick={() => {
                            const current = options.translation.pronunciation_domains || ["it"];
                            const next = selected
                              ? current.filter((id) => id !== dom.id)
                              : [...current, dom.id];
                            patch({
                              translation: {
                                ...options.translation,
                                pronunciation_domains: next.length > 0 ? next : ["it"],
                              },
                            });
                          }}
                          className={
                            "flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition " +
                            (selected
                              ? "border-primary bg-primary text-white shadow-sm"
                              : "border-line bg-surface text-ink hover:border-primary/50")
                          }
                        >
                          <span>{dom.icon}</span>
                          <span>{dom.label}</span>
                        </button>
                      );
                    },
                  )}
                </div>
              </div>
            ),
          )}
        </div>

        <p className="mt-2 text-xs text-ink-soft">
          💡 <strong>Tự động:</strong> Chọn chủ đề có trong video để hệ thống ưu tiên cách đọc tiếng
          Việt phù hợp, không cần nhập từng từ.
        </p>
      </div>
    </div>
  );
}
