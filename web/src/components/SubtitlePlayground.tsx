import { useEffect, useMemo, useRef, useState } from "react";

import type {
  SubtitleAnimationId,
  SubtitleAnimationPreset,
  SubtitleStyleConfig,
} from "../lib/api_models";
import { FONT_CHOICES } from "../lib/job_options";
import {
  findAnimationPreset,
  HIGHLIGHT_SWATCHES,
  useSubtitleAnimations,
} from "../lib/subtitle_presets";

export interface SubtitlePlaygroundProps {
  style: SubtitleStyleConfig;
  onChange: (next: Partial<SubtitleStyleConfig>) => void;
  sampleText?: string;
  compact?: boolean;
  burnIn?: boolean;
  onEnableBurnIn?: () => void;
}

type AspectMode = "16:9" | "9:16";

const DEFAULT_SAMPLE_LINES = [
  "Chip ASIC chuyên dụng giúp tăng tốc xử lý AI gấp mười lần.",
  "Giọng lồng tiếng chuẩn phát sóng khớp từng nhịp người nói gốc.",
];

const POWER_WORD_PATTERN =
  /^(ASIC|AI|NVIDIA|GPU|CPU|CHIP|TỐC|GẤP|MƯỜI|LẦN|CHUẨN|PHÁT|SÓNG|TIKTOK|10X|PRO|V3|LLM)$/i;

const BADGE_STYLE: Record<string, string> = {
  classic:
    "bg-cream-soft text-ink ring-1 ring-line",
  karaoke_pop:
    "bg-orange-50 text-orange-700 ring-1 ring-orange-200 dark:bg-orange-500/15 dark:text-orange-300 dark:ring-orange-500/30",
  hormozi_bold:
    "bg-amber-50 text-amber-800 ring-1 ring-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
  typewriter_tech:
    "bg-cyan-50 text-cyan-800 ring-1 ring-cyan-200 dark:bg-cyan-500/15 dark:text-cyan-300 dark:ring-cyan-500/30",
  cinema_fade:
    "bg-cream-soft text-ink ring-1 ring-line",
  neon_glow:
    "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
};

function splitIntoChunks(words: string[], chunkSize: number): string[][] {
  if (words.length === 0) return [[]];
  const chunks: string[][] = [];
  for (let i = 0; i < words.length; i += chunkSize) {
    chunks.push(words.slice(i, i + chunkSize));
  }
  return chunks;
}

function MiniPresetPreview({
  preset,
  accent,
  font,
}: {
  preset: SubtitleAnimationPreset;
  accent: string;
  font: string;
}) {
  const fontFamily = `"${font}", "Be Vietnam Pro", sans-serif`;
  if (preset.id === "karaoke_pop") {
    return (
      <div
        className="flex h-11 items-center justify-center rounded-lg bg-slate-950 px-2 text-xs font-extrabold leading-relaxed tracking-tight"
        style={{ fontFamily }}
      >
        <span className="text-white">Tăng </span>
        <span
          className="mx-1 rounded px-1 py-0.5 text-slate-950"
          style={{ backgroundColor: accent }}
        >
          tốc AI
        </span>
        <span className="text-slate-400">10x</span>
      </div>
    );
  }
  if (preset.id === "hormozi_bold") {
    return (
      <div
        className="flex h-11 items-center justify-center rounded-lg bg-slate-950 px-2 text-xs font-black uppercase leading-relaxed tracking-wide"
        style={{ fontFamily }}
      >
        <span
          className="text-white"
          style={{
            WebkitTextStroke: "2px #000",
            paintOrder: "stroke fill",
            textShadow: "0 2px 0 #000",
          }}
        >
          CHIP <span style={{ color: accent }}>ASIC</span> SIÊU TỐC
        </span>
      </div>
    );
  }
  if (preset.id === "typewriter_tech") {
    return (
      <div
        className="flex h-11 items-center justify-center rounded-lg bg-slate-950 px-2 text-xs font-semibold leading-relaxed text-white"
        style={{ fontFamily }}
      >
        <span
          className="mr-1.5 inline-block h-3.5 w-1 shrink-0 rounded-full"
          style={{ backgroundColor: accent }}
        />
        <span>Công nghệ AI mới</span>
      </div>
    );
  }
  if (preset.id === "cinema_fade") {
    return (
      <div
        className="flex h-11 items-center justify-center rounded-lg bg-slate-950 px-2"
        style={{ fontFamily }}
      >
        <span className="rounded bg-black/70 px-2.5 py-1 text-[11px] font-medium leading-relaxed tracking-wide text-slate-100 ring-1 ring-white/15">
          Tài liệu chuẩn điện ảnh
        </span>
      </div>
    );
  }
  if (preset.id === "neon_glow") {
    return (
      <div
        className="flex h-11 items-center justify-center rounded-lg bg-slate-950 px-2 text-xs font-bold leading-relaxed text-white"
        style={{ fontFamily }}
      >
        <span
          style={{
            WebkitTextStroke: "1.5px #000",
            paintOrder: "stroke fill",
            textShadow: `0 0 6px ${accent}, 0 0 14px ${accent}`,
          }}
        >
          Phụ đề Neon
        </span>
      </div>
    );
  }
  return (
    <div
      className="flex h-11 items-center justify-center rounded-lg bg-slate-950 px-2 text-xs font-semibold leading-relaxed text-white"
      style={{ fontFamily }}
    >
      <span style={{ textShadow: "0 1px 3px #000" }}>Phụ đề chuẩn nét</span>
    </div>
  );
}

export default function SubtitlePlayground({
  style,
  onChange,
  sampleText,
  compact = false,
  burnIn,
  onEnableBurnIn,
}: SubtitlePlaygroundProps) {
  const { presets } = useSubtitleAnimations();
  const activeAnimation: SubtitleAnimationId = style.animation ?? "classic";
  const activeHighlight = style.highlight_color || "#FACC15";
  const activePreset = findAnimationPreset(presets, activeAnimation);

  const [aspect, setAspect] = useState<AspectMode>("16:9");
  const [isPlaying, setIsPlaying] = useState(true);
  const [tick, setTick] = useState(0);
  const [replayNonce, setReplayNonce] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [resizingSide, setResizingSide] = useState<"left" | "right" | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const boxWidthPct = Math.min(96, Math.max(40, Math.round(style.box_width_pct ?? 84)));
  const minSafeX = Math.min(50, Math.round(boxWidthPct / 2 + 2));
  const maxSafeX = Math.max(50, Math.round(100 - boxWidthPct / 2 - 2));
  const clampedPosX = Math.min(maxSafeX, Math.max(minSafeX, Math.round(style.position_x)));
  const clampedPosY = Math.min(94, Math.max(8, Math.round(style.position_y)));

  const resolveWeight = (presetDefault: number) => {
    if (style.font_weight === "bold") return 800;
    if (style.font_weight === "normal") return 400;
    return presetDefault;
  };
  const sharedTextStyle = {
    fontFamily: `"${style.font}", "Be Vietnam Pro", "Noto Sans", sans-serif`,
    fontStyle: style.italic ? ("italic" as const) : ("normal" as const),
    textTransform: style.uppercase ? ("uppercase" as const) : undefined,
    fontKerning: "normal" as const,
    textRendering: "optimizeLegibility" as const,
    overflowWrap: "break-word" as const,
  };

  const effectiveText = (sampleText?.trim() || DEFAULT_SAMPLE_LINES[0]).replace(/\s+/g, " ");
  const words = useMemo(() => effectiveText.split(" ").filter(Boolean), [effectiveText]);
  const hormoziChunks = useMemo(
    () => splitIntoChunks(words, aspect === "9:16" ? 3 : 4),
    [words, aspect]
  );

  // Real-time looping ticker for karaoke word sweep, hormozi chunking, and slide/fade replays
  useEffect(() => {
    if (!isPlaying) return;
    const stepMs =
      activeAnimation === "karaoke_pop"
        ? 360
        : activeAnimation === "hormozi_bold"
          ? 950
          : activeAnimation === "typewriter_tech"
            ? 2400
            : 2600;
    const timer = window.setInterval(() => {
      setTick((prev) => prev + 1);
    }, stepMs);
    return () => window.clearInterval(timer);
  }, [isPlaying, activeAnimation, replayNonce]);

  const handleReplay = () => {
    setTick(0);
    setReplayNonce((n) => n + 1);
    setIsPlaying(true);
  };

  const handleSelectPreset = (preset: SubtitleAnimationPreset) => {
    const patch: Partial<SubtitleStyleConfig> = {
      animation: preset.id,
      highlight_color:
        preset.id === "classic" ? style.highlight_color || "#FACC15" : preset.default_highlight,
    };
    if (preset.id === "cinema_fade") {
      patch.opaque_box = true;
    }
    onChange(patch);
    setTick(0);
    setReplayNonce((n) => n + 1);
    setIsPlaying(true);
  };

  const moveSubtitleTo = (clientX: number, clientY: number) => {
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect) return;
    const rawX = ((clientX - rect.left) / rect.width) * 100;
    const rawY = ((clientY - rect.top) / rect.height) * 100;
    const x = Math.min(maxSafeX, Math.max(minSafeX, rawX));
    const y = Math.min(94, Math.max(8, rawY));
    onChange({ position_x: Math.round(x), position_y: Math.round(y) });
  };

  const resizeBoxFromPointer = (clientX: number) => {
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect) return;
    const pointerPct = ((clientX - rect.left) / rect.width) * 100;
    const halfSpan = Math.abs(pointerPct - clampedPosX);
    const nextWidth = Math.min(96, Math.max(40, Math.round(halfSpan * 2)));
    const nextMinX = Math.min(50, Math.round(nextWidth / 2 + 2));
    const nextMaxX = Math.max(50, Math.round(100 - nextWidth / 2 - 2));
    const nextX = Math.min(nextMaxX, Math.max(nextMinX, Math.round(style.position_x)));
    onChange({ box_width_pct: nextWidth, position_x: nextX });
  };

  const activeWordIndex = words.length > 0 ? tick % words.length : 0;
  const activeChunkIndex = hormoziChunks.length > 0 ? tick % hormoziChunks.length : 0;
  const previewFontSize =
    aspect === "9:16"
      ? Math.max(13, Math.min(24, Math.round(style.font_size / 2.7)))
      : Math.max(15, Math.min(30, Math.round(style.font_size / 2.2)));

  const renderAnimatedText = () => {
    if (activeAnimation === "karaoke_pop") {
      return (
        <span
          className="inline-flex flex-wrap items-center justify-center gap-x-1.5 gap-y-1"
          style={{
            ...sharedTextStyle,
            fontSize: previewFontSize,
            fontWeight: resolveWeight(800),
            lineHeight: 1.4,
          }}
        >
          {words.map((word, idx) => {
            const isActive = idx === activeWordIndex;
            const isPast = idx < activeWordIndex;
            return (
              <span
                key={`${idx}-${word}-${isActive ? tick : "idle"}`}
                className={
                  "inline-block rounded px-1 transition-colors duration-150 " +
                  (isActive ? "anim-karaoke-word-active" : "")
                }
                style={{
                  color: isActive || isPast ? activeHighlight : style.text_color,
                  WebkitTextStroke: "2.5px #000000",
                  paintOrder: "stroke fill",
                  textShadow: isActive
                    ? `0 2px 10px rgba(0,0,0,0.95), 0 0 12px ${activeHighlight}55`
                    : "0 2px 4px rgba(0,0,0,0.95)",
                }}
              >
                {word}
              </span>
            );
          })}
        </span>
      );
    }

    if (activeAnimation === "hormozi_bold") {
      const chunk = hormoziChunks[activeChunkIndex] ?? words;
      return (
        <span
          key={`hormozi-${activeChunkIndex}-${replayNonce}`}
          className="anim-hormozi-chunk inline-flex flex-wrap items-center justify-center gap-x-2 gap-y-1.5 uppercase tracking-wide"
          style={{
            ...sharedTextStyle,
            textTransform: "uppercase",
            fontSize: Math.round(previewFontSize * 1.15),
            fontWeight: resolveWeight(900),
            lineHeight: 1.36,
          }}
        >
          {chunk.map((word, idx) => {
            const cleaned = word.replace(/[.,!?:;]/g, "");
            const isAccent = POWER_WORD_PATTERN.test(cleaned) || idx === chunk.length - 1;
            return (
              <span
                key={`${idx}-${word}`}
                style={{
                  color: isAccent ? activeHighlight : style.text_color,
                  WebkitTextStroke: "3px #000000",
                  paintOrder: "stroke fill",
                  textShadow: "0 3px 0 #000, 0 5px 12px rgba(0,0,0,0.9)",
                }}
              >
                {word}
              </span>
            );
          })}
        </span>
      );
    }

    if (activeAnimation === "typewriter_tech") {
      return (
        <span
          key={`tech-${tick}-${replayNonce}`}
          className="anim-typewriter-tech inline-flex max-w-full items-stretch gap-2.5 rounded-lg border border-white/15 bg-slate-950/80 px-3.5 py-2 text-left backdrop-blur-sm"
          style={{
            ...sharedTextStyle,
            fontSize: previewFontSize,
            fontWeight: resolveWeight(700),
            lineHeight: 1.4,
            color: style.text_color,
            boxShadow: `0 6px 20px rgba(0,0,0,0.45)`,
          }}
        >
          <span
            className="w-1 shrink-0 rounded-full"
            style={{ backgroundColor: activeHighlight }}
          />
          <span style={{ textShadow: "0 1px 2px rgba(0,0,0,0.8)" }}>{effectiveText}</span>
        </span>
      );
    }

    if (activeAnimation === "cinema_fade") {
      return (
        <span
          key={`cinema-${replayNonce}`}
          className="anim-cinema-fade inline-block rounded-md px-3.5 py-2"
          style={{
            ...sharedTextStyle,
            fontSize: Math.max(13, previewFontSize - 1),
            fontWeight: resolveWeight(500),
            lineHeight: 1.44,
            color: style.text_color,
            backgroundColor: "rgba(9, 13, 24, 0.72)",
            letterSpacing: "0.015em",
            boxShadow: "0 4px 18px rgba(0,0,0,0.4)",
          }}
        >
          {effectiveText}
        </span>
      );
    }

    if (activeAnimation === "neon_glow") {
      return (
        <span
          key={`neon-${replayNonce}`}
          className="anim-neon-glow inline-block"
          style={{
            ...sharedTextStyle,
            fontSize: previewFontSize,
            fontWeight: resolveWeight(800),
            lineHeight: 1.4,
            color: style.text_color,
            WebkitTextStroke: "2px #000000",
            paintOrder: "stroke fill",
            textShadow: `0 0 8px ${activeHighlight}, 0 0 18px ${activeHighlight}, 0 0 28px ${activeHighlight}88`,
          }}
        >
          {effectiveText}
        </span>
      );
    }

    return (
      <span
        className="inline-block"
        style={{
          ...sharedTextStyle,
          fontSize: previewFontSize,
          fontWeight: resolveWeight(600),
          lineHeight: 1.4,
          color: style.text_color,
          WebkitTextStroke: "2px #000000",
          paintOrder: "stroke fill",
          textShadow: "0 2px 4px rgba(0,0,0,0.9)",
          backgroundColor: style.opaque_box ? style.background_color : "transparent",
          padding: style.opaque_box ? "6px 14px" : 0,
          borderRadius: 6,
        }}
      >
        {effectiveText}
      </span>
    );
  };

  return (
    <div className="space-y-5">
      {/* Animation Preset Selector Cards */}
      <div>
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div>
            <label className="label mb-0">Hiệu ứng phụ đề động (Studio Presets)</label>
            <p className="text-xs text-ink-soft">
              Chọn phong cách hiển thị — đồng bộ trực tiếp với bộ dựng ASS FFmpeg.
            </p>
          </div>
          <span className="rounded-full bg-cream-soft px-2.5 py-1 text-[11px] font-semibold text-ink-soft">
            Đang chọn: <strong className="text-ink">{activePreset.name}</strong>
          </span>
        </div>

        <div className={`grid gap-2.5 ${compact ? "grid-cols-2 sm:grid-cols-3" : "grid-cols-2 lg:grid-cols-3"}`}>
          {presets.map((preset) => {
            const selected = activeAnimation === preset.id;
            const badgeCls = BADGE_STYLE[preset.id] ?? BADGE_STYLE.classic;
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={selected}
                onClick={() => handleSelectPreset(preset)}
                className={
                  "group relative flex flex-col gap-2 rounded-xl border p-3 text-left transition-all " +
                  (selected
                    ? "border-primary bg-primary-soft/60 ring-2 ring-primary/20 shadow-xs"
                    : "border-line bg-surface hover:border-slate-300 hover:bg-cream-soft/70 dark:hover:border-slate-600")
                }
              >
                <MiniPresetPreview
                  preset={preset}
                  accent={selected ? activeHighlight : preset.default_highlight}
                  font={style.font}
                />
                <div className="flex items-center justify-between gap-1.5">
                  <span className="text-xs font-bold text-ink">{preset.name}</span>
                  <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${badgeCls}`}>
                    {preset.badge}
                  </span>
                </div>
                {!compact && (
                  <>
                    <p className="line-clamp-2 text-[11px] leading-relaxed text-ink-soft">
                      {preset.description}
                    </p>
                    <p className="mt-auto text-[10px] font-medium text-slate-500">
                      Hợp với: {preset.recommended_for}
                    </p>
                  </>
                )}
              </button>
            );
          })}
        </div>

        {burnIn === false && activeAnimation !== "classic" && onEnableBurnIn && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
            <span>
              Hiệu ứng <strong>{activePreset.name}</strong> sẽ hiển thị trực tiếp trên video khi bật{" "}
              <strong>Gắn phụ đề cứng</strong>.
            </span>
            <button
              type="button"
              onClick={onEnableBurnIn}
              className="rounded-lg bg-amber-600 px-3 py-1 font-semibold text-white transition hover:bg-amber-700"
            >
              Bật gắn phụ đề cứng
            </button>
          </div>
        )}
      </div>

      {/* Highlight Accent Color Swatches */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-cream-soft/60 px-3.5 py-3">
        <div>
          <p className="text-xs font-bold text-ink">Màu nhấn hiệu ứng (Highlight)</p>
          <p className="text-[11px] text-ink-soft">
            Dùng cho từ đang đọc (Karaoke), từ khóa (Hormozi) và viền sáng (Neon/Tech).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {HIGHLIGHT_SWATCHES.map((swatch) => {
            const isSelected = activeHighlight.toUpperCase() === swatch.hex.toUpperCase();
            return (
              <button
                key={swatch.hex}
                type="button"
                title={`${swatch.label} (${swatch.hex})`}
                aria-label={`Chọn màu nhấn ${swatch.label}`}
                aria-pressed={isSelected}
                onClick={() => onChange({ highlight_color: swatch.hex })}
                className={
                  "flex h-8 w-8 items-center justify-center rounded-full border-2 transition " +
                  (isSelected
                    ? "scale-110 border-ink ring-2 ring-primary/30"
                    : "border-white shadow-xs hover:scale-105")
                }
                style={{ backgroundColor: swatch.hex }}
              >
                {isSelected && (
                  <svg className="h-4 w-4 text-slate-950" viewBox="0 0 20 20" fill="currentColor">
                    <path
                      fillRule="evenodd"
                      d="M16.704 4.153a.75.75 0 0 1 .143 1.052l-8 10.5a.75.75 0 0 1-1.127.075l-4.5-4.5a.75.75 0 0 1 1.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 0 1 1.05-.143Z"
                      clipRule="evenodd"
                    />
                  </svg>
                )}
              </button>
            );
          })}
          <label
            className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-line bg-surface px-2 py-1 text-[11px] font-semibold text-ink hover:border-slate-300 dark:hover:border-slate-600"
            title="Chọn màu tùy chỉnh"
          >
            <input
              type="color"
              aria-label="Màu nhấn tùy chỉnh"
              value={activeHighlight}
              onChange={(e) => onChange({ highlight_color: e.target.value.toUpperCase() })}
              className="h-5 w-5 cursor-pointer rounded border-0 bg-transparent p-0"
            />
            <span className="font-mono">{activeHighlight.toUpperCase()}</span>
          </label>
        </div>
      </div>

      {/* Interactive Dark-Player Live Preview Stage */}
      <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 shadow-card">
        {/* Stage Header Controls */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/90 px-4 py-2.5 text-xs text-slate-200">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-2 w-2 rounded-full bg-emerald-400" />
            <span className="font-semibold text-white">Xem trước trực tiếp</span>
            <span className="hidden rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300 sm:inline">
              X {Math.round(style.position_x)}% · Y {Math.round(style.position_y)}%
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Aspect Ratio Toggle */}
            <div
              role="group"
              aria-label="Tỷ lệ khung hình xem trước"
              className="inline-flex rounded-lg border border-slate-700 bg-slate-950 p-0.5"
            >
              <button
                type="button"
                onClick={() => setAspect("16:9")}
                className={
                  "rounded-md px-2.5 py-1 text-[11px] font-semibold transition " +
                  (aspect === "16:9"
                    ? "bg-primary text-white"
                    : "text-slate-400 hover:text-white")
                }
              >
                16:9 Ngang
              </button>
              <button
                type="button"
                onClick={() => setAspect("9:16")}
                className={
                  "rounded-md px-2.5 py-1 text-[11px] font-semibold transition " +
                  (aspect === "9:16"
                    ? "bg-primary text-white"
                    : "text-slate-400 hover:text-white")
                }
              >
                9:16 Dọc (TikTok)
              </button>
            </div>

            {/* Play / Replay Controls */}
            <button
              type="button"
              onClick={() => setIsPlaying((p) => !p)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-100 transition hover:bg-slate-700"
            >
              {isPlaying ? "❚❚ Tạm dừng" : "▶ Phát"}
            </button>
            <button
              type="button"
              onClick={handleReplay}
              className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-100 transition hover:bg-slate-700"
            >
              ↻ Phát lại
            </button>
            <button
              type="button"
              onClick={() => onChange({ position_x: 50, position_y: aspect === "9:16" ? 76 : 90 })}
              className="rounded-lg border border-slate-700 px-2 py-1 text-[11px] text-slate-400 transition hover:border-slate-500 hover:text-white"
              title="Đưa về vị trí chuẩn an toàn"
            >
              Căn giữa
            </button>
          </div>
        </div>

        {/* Canvas Container */}
        <div className="flex items-center justify-center bg-[radial-gradient(circle_at_top,_rgba(30,41,59,0.7),_rgba(2,6,23,1))] p-4 sm:p-5">
          <div
            ref={stageRef}
            onPointerMove={(e) => {
              if (resizingSide) {
                resizeBoxFromPointer(e.clientX);
              } else if (dragging) {
                moveSubtitleTo(e.clientX, e.clientY);
              }
            }}
            onPointerUp={() => {
              setDragging(false);
              setResizingSide(null);
            }}
            onPointerLeave={() => {
              setDragging(false);
              setResizingSide(null);
            }}
            className={
              "relative touch-none select-none overflow-hidden rounded-xl border border-slate-700/80 bg-gradient-to-br from-slate-800 via-slate-900 to-black shadow-2xl transition-all duration-200 " +
              (aspect === "16:9"
                ? "aspect-video w-full"
                : "aspect-[9/16] w-full max-w-[270px]")
            }
          >
            {/* Subtle Broadcast Backdrop Simulation */}
            <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_25%_25%,rgba(234,88,12,0.16),transparent_55%),radial-gradient(circle_at_80%_70%,rgba(34,211,238,0.12),transparent_50%)]" />
            <div className="pointer-events-none absolute inset-3 rounded-lg border border-dashed border-white/10" />

            {/* Top Broadcast Telemetry Tag */}
            <div className="pointer-events-none absolute left-3 top-3 flex items-center gap-1.5 rounded-full bg-black/50 px-2.5 py-1 text-[10px] font-semibold text-slate-300 backdrop-blur-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-orange-400" />
              <span>{activePreset.name}</span>
              <span className="text-slate-500">·</span>
              <span>{aspect}</span>
            </div>

            {/* TikTok 9:16 Safe-Zone Guides */}
            {aspect === "9:16" && (
              <>
                <div className="pointer-events-none absolute right-2.5 bottom-20 flex flex-col items-center gap-2.5 opacity-45">
                  <div className="h-7 w-7 rounded-full border border-white/40 bg-white/15" />
                  <div className="h-6 w-6 rounded-full bg-white/20" />
                  <div className="h-6 w-6 rounded-full bg-white/20" />
                  <div className="h-6 w-6 rounded-full bg-white/20" />
                </div>
                <div className="pointer-events-none absolute inset-x-3 bottom-3 space-y-1 opacity-35">
                  <div className="h-2 w-24 rounded bg-white/40" />
                  <div className="h-2 w-36 rounded bg-white/25" />
                </div>
              </>
            )}

            {/* Draggable & Horizontally Resizable Animated Subtitle Node */}
            <div
              role="button"
              tabIndex={0}
              aria-label="Kéo để thay đổi vị trí hoặc kéo mép trái/phải để chỉnh chiều ngang phụ đề"
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                setDragging(true);
                moveSubtitleTo(e.clientX, e.clientY);
              }}
              onKeyDown={(e) => {
                if (e.key === "ArrowUp") {
                  e.preventDefault();
                  onChange({ position_y: Math.max(8, Math.round(clampedPosY - 2)) });
                } else if (e.key === "ArrowDown") {
                  e.preventDefault();
                  onChange({ position_y: Math.min(94, Math.round(clampedPosY + 2)) });
                } else if (e.key === "ArrowLeft") {
                  e.preventDefault();
                  onChange({ position_x: Math.max(minSafeX, Math.round(clampedPosX - 2)) });
                } else if (e.key === "ArrowRight") {
                  e.preventDefault();
                  onChange({ position_x: Math.min(maxSafeX, Math.round(clampedPosX + 2)) });
                }
              }}
              className="group touch-none absolute cursor-grab rounded-lg border border-primary/50 px-3 py-1.5 text-center transition-colors hover:border-primary focus:outline-none focus:ring-2 focus:ring-primary active:cursor-grabbing"
              style={{
                left: `${clampedPosX}%`,
                top: `${clampedPosY}%`,
                width: `${boxWidthPct}%`,
                transform: "translate(-50%, -50%)",
              }}
            >
              {/* Left horizontal resize handle */}
              <span
                title="Kéo để chỉnh chiều ngang hộp chữ"
                onPointerDown={(e) => {
                  e.stopPropagation();
                  e.currentTarget.setPointerCapture(e.pointerId);
                  setResizingSide("left");
                }}
                onPointerUp={(e) => {
                  e.stopPropagation();
                  setResizingSide(null);
                }}
                className="touch-none absolute -left-2 top-1/2 h-9 w-3.5 -translate-y-1/2 cursor-ew-resize rounded-full border border-white/80 bg-primary shadow sm:-left-1.5 sm:h-7 sm:w-2.5"
              />
              {/* Right horizontal resize handle */}
              <span
                title="Kéo để chỉnh chiều ngang hộp chữ"
                onPointerDown={(e) => {
                  e.stopPropagation();
                  e.currentTarget.setPointerCapture(e.pointerId);
                  setResizingSide("right");
                }}
                onPointerUp={(e) => {
                  e.stopPropagation();
                  setResizingSide(null);
                }}
                className="touch-none absolute -right-2 top-1/2 h-9 w-3.5 -translate-y-1/2 cursor-ew-resize rounded-full border border-white/80 bg-primary shadow sm:-right-1.5 sm:h-7 sm:w-2.5"
              />
              {renderAnimatedText()}
            </div>
          </div>
        </div>

        {/* Direct Typography & Horizontal Width Quick Controls Bar */}
        <div className="grid gap-3 border-t border-slate-800 bg-slate-900/90 px-4 py-3 text-xs text-slate-200 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-300">
              Phông & Kiểu chữ
            </label>
            <div className="flex items-center gap-1.5">
              <select
                value={style.font}
                onChange={(e) => onChange({ font: e.target.value })}
                className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white focus:border-primary focus:outline-none"
                style={{ fontFamily: `"${style.font}", sans-serif` }}
              >
                {FONT_CHOICES.map((f) => (
                  <option key={f} value={f} style={{ fontFamily: `"${f}", sans-serif` }}>
                    {f}
                  </option>
                ))}
              </select>
              <button
                type="button"
                title="Chữ đậm (Bold)"
                onClick={() =>
                  onChange({
                    font_weight: style.font_weight === "bold" ? "normal" : "bold",
                  })
                }
                className={
                  "rounded-lg border px-2 py-1.5 text-xs font-black transition " +
                  (style.font_weight === "bold"
                    ? "border-primary bg-primary text-white"
                    : "border-slate-700 bg-slate-800 text-slate-300 hover:text-white")
                }
              >
                B
              </button>
              <button
                type="button"
                title="Chữ nghiêng (Italic)"
                onClick={() => onChange({ italic: !style.italic })}
                className={
                  "rounded-lg border px-2 py-1.5 text-xs italic transition " +
                  (style.italic
                    ? "border-primary bg-primary text-white"
                    : "border-slate-700 bg-slate-800 text-slate-300 hover:text-white")
                }
              >
                I
              </button>
              <button
                type="button"
                title="Viết IN HOA"
                onClick={() => onChange({ uppercase: !style.uppercase })}
                className={
                  "rounded-lg border px-1.5 py-1.5 text-[11px] font-bold transition " +
                  (style.uppercase
                    ? "border-primary bg-primary text-white"
                    : "border-slate-700 bg-slate-800 text-slate-300 hover:text-white")
                }
              >
                AA
              </button>
            </div>
          </div>

          <div>
            <label className="mb-1 flex items-center justify-between text-[11px] font-semibold text-slate-300">
              <span>Chiều ngang hộp chữ</span>
              <span className="font-mono text-primary">{boxWidthPct}%</span>
            </label>
            <input
              type="range"
              min={40}
              max={96}
              value={boxWidthPct}
              onChange={(e) => {
                const nextW = Number(e.target.value);
                const nextMin = Math.min(50, Math.round(nextW / 2 + 2));
                const nextMax = Math.max(50, Math.round(100 - nextW / 2 - 2));
                onChange({
                  box_width_pct: nextW,
                  position_x: Math.min(nextMax, Math.max(nextMin, Math.round(style.position_x))),
                });
              }}
              className="mt-1.5 w-full accent-primary"
            />
          </div>

          <div>
            <label className="mb-1 flex items-center justify-between text-[11px] font-semibold text-slate-300">
              <span>Vị trí ngang (X)</span>
              <span className="font-mono text-slate-300">{clampedPosX}%</span>
            </label>
            <input
              type="range"
              min={minSafeX}
              max={maxSafeX}
              value={clampedPosX}
              onChange={(e) => onChange({ position_x: Number(e.target.value) })}
              className="mt-1.5 w-full accent-primary"
            />
          </div>

          <div>
            <label className="mb-1 flex items-center justify-between text-[11px] font-semibold text-slate-300">
              <span>Cỡ chữ · Dọc (Y)</span>
              <span className="font-mono text-slate-300">
                {style.font_size}px · {clampedPosY}%
              </span>
            </label>
            <div className="mt-1.5 flex items-center gap-2">
              <input
                type="range"
                min={24}
                max={96}
                value={style.font_size}
                title="Cỡ chữ"
                onChange={(e) => onChange({ font_size: Number(e.target.value) })}
                className="w-1/2 accent-primary"
              />
              <input
                type="range"
                min={10}
                max={94}
                value={clampedPosY}
                title="Vị trí dọc Y"
                onChange={(e) => onChange({ position_y: Number(e.target.value) })}
                className="w-1/2 accent-primary"
              />
            </div>
          </div>
        </div>

        {/* Stage Footer Hint */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 bg-slate-950/80 px-4 py-2 text-[11px] text-slate-400">
          <span>
            Kéo giữa hộp để di chuyển, kéo 2 thanh cam ở mép trái/phải để chỉnh chiều ngang hộp chữ.
          </span>
          <span className="font-mono text-slate-300">
            {style.font} · {style.font_size}px · Ngang {boxWidthPct}%
          </span>
        </div>
      </div>
    </div>
  );
}
