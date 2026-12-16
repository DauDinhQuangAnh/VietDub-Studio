import { Link } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import Spinner from "../components/Spinner";

import { STEPS } from "../features/creation/options";
import SourceStep from "../features/creation/SourceStep";
import HookStep from "../features/creation/HookStep";
import VoiceStep from "../features/creation/VoiceStep";
import TranslationStep from "../features/creation/TranslationStep";
import SubtitleStep from "../features/creation/SubtitleStep";
import AudioStep from "../features/creation/AudioStep";
import ReviewStep from "../features/creation/ReviewStep";
import { useCreation } from "../features/creation/useCreation";

export default function NewJob() {
  const state = useCreation();
  const {
    canAdvanceFromStep,
    canSubmit,
    createJob,
    fromJobId,
    nextVersionNumber,
    resetCurrentStep,
    setMaxStepReached,
    setStep,
    sourceConfigError,
    sourceConfigLoading,
    sourceJobConfig,
    sourceValid,
    step,
  } = state;
  const stepKey = STEPS[step].key;
  return (
    <div className="min-h-screen">
      <NavBar />
      <main className="mx-auto max-w-6xl px-4 py-8">
        <div className="mb-6 flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              {fromJobId ? `Tạo phiên bản v${nextVersionNumber} cho cùng video` : "Tạo video"} ·
              Bước {step + 1} / {STEPS.length}
            </p>
            <h1 className="text-2xl font-bold">
              {fromJobId ? `Chỉnh sửa cấu hình → Tạo phiên bản v${nextVersionNumber}` : "Tạo video"}
            </h1>
          </div>
          <Link to={fromJobId ? `/studio/jobs/${fromJobId}` : "/studio"} className="btn-ghost">
            Hủy
          </Link>
        </div>

        {fromJobId && (
          <div className="mb-6 rounded-2xl border border-indigo-200 bg-indigo-50/70 p-4 dark:border-indigo-500/30 dark:bg-indigo-500/10">
            {sourceConfigLoading ? (
              <p className="flex items-center gap-2 text-xs font-medium text-indigo-900 dark:text-indigo-200">
                <Spinner className="h-3.5 w-3.5" /> Đang nạp toàn bộ cấu hình cũ từ lịch sử...
              </p>
            ) : sourceConfigError || !sourceJobConfig?.available ? (
              <p className="text-xs text-rose-700 dark:text-rose-300">
                Không tải được cấu hình cũ của tác vụ này. Bạn vẫn có thể cấu hình lại từ đầu bên
                dưới.
              </p>
            ) : (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="text-xs font-bold text-indigo-950 dark:text-indigo-100">
                    📋 Đang tạo phiên bản{" "}
                    <span className="rounded bg-indigo-600 px-1.5 py-0.5 font-mono text-white">
                      v{nextVersionNumber}
                    </span>{" "}
                    ngay trong cùng tác vụ:{" "}
                    <span className="underline">{sourceJobConfig.filename}</span> (nạp từ v
                    {sourceJobConfig.current_version ?? 1})
                  </p>
                  <p className="mt-0.5 text-xs text-indigo-900/80 dark:text-indigo-200/80">
                    Bản v{sourceJobConfig.current_version ?? 1} cũ vẫn được giữ nguyên để so sánh —
                    hãy nhảy thẳng sang bước cần chỉnh rồi bấm{" "}
                    <strong>Tạo phiên bản v{nextVersionNumber}</strong>.
                  </p>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  <Link
                    to={`/studio/jobs/${fromJobId}`}
                    className="rounded-xl border border-indigo-200 bg-surface px-3 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-100/60 dark:border-indigo-500/35 dark:text-indigo-200 dark:hover:bg-indigo-500/20"
                  >
                    Quay lại v{sourceJobConfig.current_version ?? 1}
                  </Link>
                  <button
                    type="button"
                    disabled={!canSubmit || createJob.isPending}
                    onClick={() => createJob.mutate()}
                    className="btn-primary px-4 py-2 text-xs"
                  >
                    {createJob.isPending && <Spinner className="h-3.5 w-3.5" />}
                    {createJob.isPending
                      ? `Đang khởi tạo v${nextVersionNumber}...`
                      : `🚀 Tạo phiên bản v${nextVersionNumber}`}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-col gap-4 sm:gap-6 lg:flex-row">
          {/* Stepper sidebar: compact scrollable pills on mobile, vertical cards on desktop */}
          <aside className="lg:w-60">
            <ol className="no-scrollbar -mx-1 flex gap-2 overflow-x-auto px-1 pb-1 lg:mx-0 lg:flex-col lg:overflow-visible lg:px-0 lg:pb-0">
              {STEPS.map((s, i) => {
                const locked = i > 0 && !sourceValid;
                return (
                  <li key={s.key} className="shrink-0 lg:shrink">
                    <button
                      disabled={locked}
                      onClick={() => {
                        setStep(i);
                        window.scrollTo({ top: 0, behavior: "smooth" });
                      }}
                      title={locked ? "Hoàn thành các bước trước để mở khóa" : undefined}
                      className={
                        "flex items-center whitespace-nowrap rounded-xl border px-3 py-2 text-left text-xs transition lg:block lg:w-full lg:whitespace-normal lg:px-4 lg:py-3 lg:text-sm " +
                        (i === step
                          ? "border-primary bg-primary-soft shadow-xs"
                          : locked
                            ? "cursor-not-allowed border-line bg-surface opacity-50"
                            : "border-line bg-surface hover:border-primary/40")
                      }
                    >
                      <span
                        className={
                          "mr-2 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold lg:h-6 lg:w-6 lg:text-xs " +
                          (i < step
                            ? "bg-green-500 text-white"
                            : i === step
                              ? "bg-primary text-white"
                              : "bg-cream-dark text-ink-soft")
                        }
                      >
                        {i < step ? "✓" : locked ? "🔒" : i + 1}
                      </span>
                      <span className="font-semibold">{s.title}</span>
                      <p className="ml-8 hidden text-xs text-ink-soft lg:block">{s.desc}</p>
                    </button>
                  </li>
                );
              })}
            </ol>
          </aside>

          {/* Step content */}
          <section className="min-w-0 flex-1">
            <div className="card">
              <div className="mb-5 flex flex-col gap-3 border-b border-line pb-4 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-primary">
                    Bước {step + 1}
                  </p>
                  <p className="text-sm text-ink-soft">{STEPS[step].desc}</p>
                </div>
                <button type="button" className="btn-ghost self-start" onClick={resetCurrentStep}>
                  {step === STEPS.length - 1 ? "Đặt lại tất cả" : "Đặt lại bước này"}
                </button>
              </div>

              {stepKey === "source" && <SourceStep state={state} />}

              {stepKey === "hook" && <HookStep state={state} />}

              {stepKey === "voice" && <VoiceStep state={state} />}

              {stepKey === "translate" && <TranslationStep state={state} />}

              {stepKey === "subtitle" && <SubtitleStep state={state} />}

              {stepKey === "audio" && <AudioStep state={state} />}

              {stepKey === "review" && <ReviewStep state={state} />}
            </div>

            {/* Prev/next: sticky thumb-bar on mobile right above Bottom Nav */}
            <div className="sticky bottom-[4.4rem] z-20 mt-4 flex items-center justify-between gap-2.5 rounded-2xl border border-line/90 bg-surface/95 p-2.5 shadow-lg backdrop-blur-md md:static md:mt-4 md:border-0 md:bg-transparent md:p-0 md:shadow-none md:backdrop-blur-none">
              <button
                className="btn-ghost flex-1 whitespace-nowrap px-4 md:flex-none"
                disabled={step === 0}
                onClick={() => {
                  setStep((s) => Math.max(0, s - 1));
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
              >
                ← Quay lại
              </button>
              {step < STEPS.length - 1 && (
                <button
                  className="btn-primary flex-1 whitespace-nowrap px-4 md:flex-none"
                  disabled={!canAdvanceFromStep(step)}
                  title={
                    canAdvanceFromStep(step)
                      ? undefined
                      : stepKey === "hook"
                        ? (state.hookError ?? undefined)
                        : "Vui lòng chọn tệp video trước khi tiếp tục."
                  }
                  onClick={() => {
                    setMaxStepReached((m) => Math.max(m, step + 1));
                    setStep((s) => s + 1);
                    window.scrollTo({ top: 0, behavior: "smooth" });
                  }}
                >
                  Tiếp tục →
                </button>
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
