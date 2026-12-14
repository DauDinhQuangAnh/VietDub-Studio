import { useEffect, useRef, useState } from "react";

import type { BackgroundMusicConfig } from "../lib/api_models";

interface BackgroundMusicEditorProps {
  value: BackgroundMusicConfig;
  file: File | null;
  reusedJobId?: string | null;
  onChange: (next: BackgroundMusicConfig) => void;
  onFileChange: (file: File | null) => void;
}

function formatTime(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export default function BackgroundMusicEditor({
  value,
  file,
  reusedJobId,
  onChange,
  onFileChange,
}: BackgroundMusicEditorProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [duration, setDuration] = useState<number>(0);
  const [currentTime, setCurrentTime] = useState<number>(0);
  const [isPlayingTrim, setIsPlayingTrim] = useState(false);

  useEffect(() => {
    if (file) {
      const url = URL.createObjectURL(file);
      setPreviewUrl(url);
      setDuration(0);
      setIsPlayingTrim(false);
      return () => URL.revokeObjectURL(url);
    }
    if (reusedJobId && value.stored_name) {
      setPreviewUrl(
        `/api/jobs/${encodeURIComponent(reusedJobId)}/bgm?name=${encodeURIComponent(value.stored_name)}`
      );
      return;
    }
    setPreviewUrl(null);
    setDuration(0);
    setIsPlayingTrim(false);
  }, [file, reusedJobId, value.stored_name]);

  const effectiveEnd =
    value.trim_end_sec != null && value.trim_end_sec > value.trim_start_sec
      ? duration > 0
        ? Math.min(value.trim_end_sec, duration)
        : value.trim_end_sec
      : duration;

  const trimmedLength = Math.max(0, effectiveEnd - value.trim_start_sec);

  const handleTogglePlayTrim = () => {
    const el = audioRef.current;
    if (!el) return;
    if (isPlayingTrim && !el.paused) {
      el.pause();
      setIsPlayingTrim(false);
      return;
    }
    el.currentTime = Math.max(0, value.trim_start_sec);
    el.volume = Math.max(0.15, Math.min(1, value.volume * 2));
    void el.play().then(() => setIsPlayingTrim(true)).catch(() => setIsPlayingTrim(false));
  };

  const handleTimeUpdate = () => {
    const el = audioRef.current;
    if (!el) return;
    setCurrentTime(el.currentTime);
    if (isPlayingTrim && effectiveEnd > value.trim_start_sec + 0.1 && el.currentTime >= effectiveEnd) {
      el.pause();
      el.currentTime = value.trim_start_sec;
      setIsPlayingTrim(false);
    }
  };

  const handleSelectFile = (picked: File | null) => {
    onFileChange(picked);
    if (picked) {
      onChange({
        ...value,
        enabled: true,
        filename: picked.name,
        stored_name: null,
        trim_start_sec: 0,
        trim_end_sec: null,
      });
    }
  };

  const handleRemoveFile = () => {
    onFileChange(null);
    onChange({
      ...value,
      enabled: false,
      filename: null,
      stored_name: null,
      trim_start_sec: 0,
      trim_end_sec: null,
    });
  };

  const applyQuickTrim = (mode: "full" | "first30" | "first60" | "middle") => {
    if (duration <= 0) return;
    if (mode === "full") {
      onChange({ ...value, trim_start_sec: 0, trim_end_sec: null });
    } else if (mode === "first30") {
      onChange({ ...value, trim_start_sec: 0, trim_end_sec: Math.min(30, Math.floor(duration)) });
    } else if (mode === "first60") {
      onChange({ ...value, trim_start_sec: 0, trim_end_sec: Math.min(60, Math.floor(duration)) });
    } else {
      const span = Math.min(45, Math.max(10, Math.floor(duration * 0.4)));
      const start = Math.max(0, Math.floor((duration - span) / 2));
      onChange({
        ...value,
        trim_start_sec: start,
        trim_end_sec: Math.min(Math.floor(duration), start + span),
      });
    }
  };

  const startPct = duration > 0 ? Math.min(100, (value.trim_start_sec / duration) * 100) : 0;
  const endPct = duration > 0 ? Math.min(100, (effectiveEnd / duration) * 100) : 100;
  const playheadPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;

  return (
    <div className="mt-5 rounded-2xl border border-indigo-200/80 bg-indigo-50/40 p-3.5 dark:border-indigo-500/30 dark:bg-indigo-500/10 sm:mt-6 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <label className="flex min-w-0 cursor-pointer items-start gap-3">
          <input
            type="checkbox"
            className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
            checked={value.enabled}
            onChange={(e) => onChange({ ...value, enabled: e.target.checked })}
          />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
              <span className="text-sm font-bold text-ink sm:text-base">
                🎵 Chèn nhạc nền (tùy chọn)
              </span>
              <span className="shrink-0 whitespace-nowrap rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                Smart Auto-Ducking
              </span>
            </div>
            <p className="mt-0.5 text-xs text-ink-soft">
              Tải nhạc nền trực tiếp cho video này (không lưu thư viện), cắt đoạn tùy ý. Nhạc tự động
              nhỏ lại khi có giọng nói và nổi lên bình thường khi im lặng.
            </p>
          </div>
        </label>
        {value.enabled && (file || value.filename) && (
          <button
            type="button"
            onClick={handleRemoveFile}
            className="rounded-lg border border-rose-200 bg-surface px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-500/35 dark:text-rose-300 dark:hover:bg-rose-500/15"
          >
            Gỡ nhạc nền
          </button>
        )}
      </div>

      {value.enabled && (
        <div className="mt-4 space-y-5 border-t border-indigo-200/60 pt-4 dark:border-indigo-500/25">
          {/* 1. Upload file nhac */}
          <div>
            <label className="label">Tệp nhạc nền (.mp3, .wav, .m4a, .ogg, .flac)</label>
            <div className="flex flex-wrap items-center gap-3">
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-dashed border-indigo-300 bg-surface px-4 py-2.5 text-sm font-semibold text-indigo-800 transition hover:border-primary hover:bg-primary-soft/40 dark:border-indigo-400/40 dark:text-indigo-200">
                <span>📂 {file || value.filename ? "Đổi tệp nhạc khác" : "Chọn tệp nhạc từ máy"}</span>
                <input
                  type="file"
                  accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/*"
                  className="hidden"
                  onChange={(e) => handleSelectFile(e.target.files?.[0] ?? null)}
                />
              </label>
              {file || value.filename ? (
                <div className="min-w-0 flex-1 rounded-xl border border-indigo-200 bg-surface px-3 py-2 text-xs dark:border-indigo-500/30">
                  <div className="truncate font-semibold text-ink">
                    🎶 {file?.name ?? value.filename}
                  </div>
                  <div className="text-ink-soft">
                    {file
                      ? `${(file.size / (1024 * 1024)).toFixed(2)} MB`
                      : "Đang dùng lại tệp nhạc từ phiên bản trước"}
                    {duration > 0 ? ` · Tổng thời lượng ${formatTime(duration)}` : ""}
                  </div>
                </div>
              ) : (
                <span className="text-xs text-amber-700 dark:text-amber-300">
                  Hãy chọn 1 tệp nhạc để kích hoạt công đoạn Chèn nhạc nền.
                </span>
              )}
            </div>
          </div>

          {/* 2. Audio Trimmer & Preview */}
          {previewUrl && (
            <div className="space-y-3 rounded-xl border border-line bg-surface p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-ink">✂️ Cắt ghép & Nghe thử đoạn nhạc</h3>
                  <p className="text-xs text-ink-soft">
                    Đoạn đang chọn:{" "}
                    <strong className="text-primary">
                      {formatTime(value.trim_start_sec)} →{" "}
                      {duration > 0 ? formatTime(effectiveEnd) : "hết bài"}
                    </strong>
                    {duration > 0 ? ` (${trimmedLength.toFixed(1)}s)` : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleTogglePlayTrim}
                  className="rounded-xl bg-primary px-3.5 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:opacity-90"
                >
                  {isPlayingTrim ? "⏸ Dừng nghe thử" : "▶ Nghe thử đoạn cắt"}
                </button>
              </div>

              <audio
                ref={audioRef}
                src={previewUrl}
                preload="metadata"
                onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)}
                onTimeUpdate={handleTimeUpdate}
                onEnded={() => setIsPlayingTrim(false)}
                controls
                className="h-9 w-full"
              />

              {/* Visual trim bar */}
              {duration > 0 && (
                <>
                  <div className="relative h-3 w-full overflow-hidden rounded-full bg-cream-dark">
                    <div
                      className="absolute top-0 bottom-0 rounded-full bg-primary/80"
                      style={{
                        left: `${startPct}%`,
                        width: `${Math.max(1, endPct - startPct)}%`,
                      }}
                    />
                    <div
                      className="absolute top-0 bottom-0 w-0.5 bg-ink"
                      style={{ left: `${playheadPct}%` }}
                    />
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label className="label text-xs">
                        Bắt đầu cắt: {formatTime(value.trim_start_sec)} ({value.trim_start_sec.toFixed(1)}s)
                      </label>
                      <input
                        type="range"
                        min={0}
                        max={Math.max(0, Math.floor(duration - 1))}
                        step={0.5}
                        value={Math.min(value.trim_start_sec, Math.max(0, duration - 1))}
                        className="w-full accent-primary"
                        onChange={(e) => {
                          const nextStart = Number(e.target.value);
                          const nextEnd =
                            value.trim_end_sec != null && value.trim_end_sec <= nextStart + 1
                              ? Math.min(duration, nextStart + 2)
                              : value.trim_end_sec;
                          onChange({ ...value, trim_start_sec: nextStart, trim_end_sec: nextEnd });
                        }}
                      />
                    </div>
                    <div>
                      <label className="label text-xs">
                        Kết thúc cắt: {formatTime(effectiveEnd)} ({effectiveEnd.toFixed(1)}s)
                      </label>
                      <input
                        type="range"
                        min={Math.min(duration, value.trim_start_sec + 1)}
                        max={Math.ceil(duration)}
                        step={0.5}
                        value={Math.min(Math.ceil(duration), effectiveEnd)}
                        className="w-full accent-primary"
                        onChange={(e) => {
                          const v = Number(e.target.value);
                          onChange({
                            ...value,
                            trim_end_sec: v >= duration - 0.5 ? null : v,
                          });
                        }}
                      />
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className="text-[11px] font-semibold text-ink-soft">Cắt nhanh:</span>
                    {(
                      [
                        ["full", "Toàn bộ bài"],
                        ["first30", "30 giây đầu"],
                        ["first60", "60 giây đầu"],
                        ["middle", "Điệp khúc giữa bài"],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => applyQuickTrim(id)}
                        className="rounded-lg border border-line bg-cream-soft px-2.5 py-1 text-[11px] font-medium text-ink hover:border-primary hover:bg-primary-soft/50"
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}

          {/* 3. Smart Mixing & Auto-Ducking controls */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-3 rounded-xl border border-line bg-surface p-4">
              <div>
                <label className="label">
                  Âm lượng nhạc nền (lúc im lặng): {Math.round(value.volume * 100)}%
                </label>
                <input
                  type="range"
                  min={5}
                  max={60}
                  value={Math.round(value.volume * 100)}
                  className="w-full accent-primary"
                  onChange={(e) => onChange({ ...value, volume: Number(e.target.value) / 100 })}
                />
                <p className="text-[11px] text-ink-soft">
                  Khuyên dùng 18%–28%: vừa đủ rõ ở đoạn nghỉ mà không gây gắt.
                </p>
              </div>

              <label className="flex cursor-pointer items-start gap-2.5 pt-1">
                <input
                  type="checkbox"
                  className="mt-0.5 h-4 w-4 accent-primary"
                  checked={value.ducking}
                  onChange={(e) => onChange({ ...value, ducking: e.target.checked })}
                />
                <span className="text-xs text-ink">
                  <strong>Tự động giảm nhạc khi có giọng nói</strong>
                  <span className="block text-ink-soft">
                    Giọng đọc cất lên nhạc tự hạ nhỏ; hết câu / im lặng nhạc nổi lên bình thường.
                  </span>
                </span>
              </label>

              {value.ducking && (
                <div>
                  <label className="label text-xs">Mức giảm nhạc khi nói</label>
                  <div className="grid grid-cols-3 gap-1.5">
                    {(
                      [
                        ["light", "Nhẹ (-7dB)"],
                        ["medium", "Vừa (-12dB)"],
                        ["strong", "Mạnh (-18dB)"],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => onChange({ ...value, ducking_strength: id })}
                        className={
                          "rounded-lg border px-2 py-1.5 text-xs font-semibold transition " +
                          (value.ducking_strength === id
                            ? "border-primary bg-primary-soft text-primary"
                            : "border-line bg-cream-soft text-ink-soft hover:border-primary/40")
                        }
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="space-y-3 rounded-xl border border-line bg-surface p-4">
              <label className="flex cursor-pointer items-start gap-2.5">
                <input
                  type="checkbox"
                  className="mt-0.5 h-4 w-4 accent-primary"
                  checked={value.loop}
                  onChange={(e) => onChange({ ...value, loop: e.target.checked })}
                />
                <span className="text-xs text-ink">
                  <strong>Tự động lặp đoạn nhạc đã cắt</strong>
                  <span className="block text-ink-soft">
                    Lặp mượt không tiếng tách nếu video dài hơn đoạn nhạc.
                  </span>
                </span>
              </label>

              <div>
                <label className="label text-xs">Chèn nhạc bắt đầu từ giây thứ (trong video)</label>
                <input
                  type="number"
                  min={0}
                  step={1}
                  className="input py-1.5 text-sm"
                  value={value.insert_at_sec}
                  onChange={(e) =>
                    onChange({ ...value, insert_at_sec: Math.max(0, Number(e.target.value) || 0) })
                  }
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label text-xs">Fade vào (giây)</label>
                  <input
                    type="number"
                    min={0}
                    max={10}
                    step={0.5}
                    className="input py-1.5 text-sm"
                    value={value.fade_in_sec}
                    onChange={(e) =>
                      onChange({
                        ...value,
                        fade_in_sec: Math.max(0, Math.min(10, Number(e.target.value) || 0)),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="label text-xs">Fade ra (giây)</label>
                  <input
                    type="number"
                    min={0}
                    max={10}
                    step={0.5}
                    className="input py-1.5 text-sm"
                    value={value.fade_out_sec}
                    onChange={(e) =>
                      onChange({
                        ...value,
                        fade_out_sec: Math.max(0, Math.min(10, Number(e.target.value) || 0)),
                      })
                    }
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
