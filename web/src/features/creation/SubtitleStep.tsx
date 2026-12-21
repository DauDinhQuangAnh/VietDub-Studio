import { defaultOptions } from "../../lib/api_models";

import type { CreationState } from "./useCreation";

export default function SubtitleStep({
  state,
}: {
  state: Pick<CreationState, "options" | "patch">;
}) {
  const { options, patch } = state;
  const burnIn = Boolean(options.subtitle.burn_in);

  const selectBurnIn = (enabled: boolean) => {
    patch({
      subtitle: {
        burn_in: enabled,
        style: { ...defaultOptions().subtitle.style },
      },
      tiktok: {
        ...(options.tiktok ?? defaultOptions().tiktok!),
        convert_vertical: true,
      },
    });
  };

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold">Gắn phụ đề vào video</h2>
        <p className="mt-1 text-xs text-ink-soft">
          Mọi video luôn xuất chuẩn <strong>khổ dọc 9:16 TikTok</strong>. Chỉ cần chọn{" "}
          <strong>Có</strong> hoặc <strong>Không</strong> gắn phụ đề Cổ điển vào hình.
        </p>
      </div>

      <div
        role="radiogroup"
        aria-label="Gắn phụ đề cứng vào video"
        className="grid gap-3 sm:grid-cols-2"
      >
        <button
          type="button"
          role="radio"
          aria-checked={burnIn}
          onClick={() => selectBurnIn(true)}
          className={
            "flex flex-col justify-between gap-3 rounded-2xl border p-4 text-left transition " +
            (burnIn
              ? "border-primary bg-primary-soft/70 shadow-xs ring-2 ring-primary/20"
              : "border-line bg-surface hover:border-primary/40")
          }
        >
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-bold text-ink">Có — Gắn phụ đề Cổ điển</span>
              <span
                className={
                  "rounded-full px-2 py-0.5 text-[10px] font-bold " +
                  (burnIn ? "bg-primary text-white" : "bg-cream-soft text-ink-soft")
                }
              >
                Khuyên dùng
              </span>
            </div>
            <p className="text-xs leading-relaxed text-ink-soft">
              Chữ trắng đậm viền đen sắc nét, trải rộng <strong>94% chiều ngang</strong>, tự đặt{" "}
              <strong>ngay sát bên dưới khung video</strong> trên nền dọc 9:16 TikTok.
            </p>
          </div>
          <p className="text-[11px] font-medium text-primary">
            ✓ Tối ưu sẵn, không cần căn chỉnh thủ công
          </p>
        </button>

        <button
          type="button"
          role="radio"
          aria-checked={!burnIn}
          onClick={() => selectBurnIn(false)}
          className={
            "flex flex-col justify-between gap-3 rounded-2xl border p-4 text-left transition " +
            (!burnIn
              ? "border-primary bg-primary-soft/70 shadow-xs ring-2 ring-primary/20"
              : "border-line bg-surface hover:border-primary/40")
          }
        >
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-bold text-ink">Không — Chỉ xuất phụ đề rời</span>
              <span
                className={
                  "rounded-full px-2 py-0.5 text-[10px] font-bold " +
                  (!burnIn ? "bg-primary text-white" : "bg-cream-soft text-ink-soft")
                }
              >
                Video sạch
              </span>
            </div>
            <p className="text-xs leading-relaxed text-ink-soft">
              Video vẫn xuất chuẩn <strong>khổ dọc 9:16 TikTok</strong> nhưng không gắn chữ lên
              hình. Tệp <code>.srt</code> / <code>.vtt</code> / <code>.ass</code> vẫn xuất đầy đủ.
            </p>
          </div>
          <p className="text-[11px] font-medium text-ink-soft">
            Phù hợp khi muốn tự thêm phụ đề trong CapCut / TikTok
          </p>
        </button>
      </div>

      {/* Compact 9:16 layout illustration */}
      <div className="flex flex-col items-center gap-4 rounded-2xl border border-line bg-cream-soft/60 p-4 sm:flex-row sm:items-center">
        <div
          aria-hidden="true"
          className="relative flex aspect-[9/16] w-28 shrink-0 flex-col items-center justify-center overflow-hidden rounded-xl border border-slate-700 bg-gradient-to-b from-slate-800 via-slate-900 to-slate-950 shadow-inner"
        >
          <div className="flex aspect-video w-full items-center justify-center bg-slate-700/80 text-[9px] font-semibold tracking-wide text-slate-200">
            VIDEO 16:9
          </div>
          {burnIn ? (
            <div className="mt-1.5 w-[94%] text-center text-[8px] font-bold leading-tight text-white [text-shadow:0_1px_2px_#000]">
              Phụ đề Cổ điển trải rộng ngay sát dưới video
            </div>
          ) : (
            <div className="mt-2 text-[8px] text-slate-400">Không gắn chữ</div>
          )}
        </div>
        <div className="min-w-0 space-y-1.5 text-xs text-ink-soft">
          <p className="font-semibold text-ink">Bố cục tự động chuẩn TikTok 9:16 (1080×1920)</p>
          <ul className="space-y-1">
            <li>• Video ngang (YouTube) tự chuyển sang khung dọc 9:16 nền mờ, giữ trọn hình ảnh.</li>
            <li>• Video dọc (Shorts/Reels) giữ nguyên khung dọc gốc, không thêm viền mờ.</li>
            <li>
              •{" "}
              {burnIn
                ? "Phụ đề Cổ điển đặt ngay sát mép dưới video (cách 24px), trải rộng 94% và nằm gọn trên thanh caption TikTok."
                : "Đang tắt gắn phụ đề cứng — chỉ xuất tệp phụ đề rời đi kèm."}
            </li>
          </ul>
        </div>
      </div>
    </div>
  );
}
