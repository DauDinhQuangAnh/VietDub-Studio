import { useState } from "react";
import { Link, useLocation } from "react-router-dom";

import ExecutionModeToggle, { type ExecutionMode } from "./ExecutionModeToggle";

const NAV_ITEMS = [
  { to: "/", label: "Bảng điều khiển", shortLabel: "Studio", match: (p: string) => p === "/" || p === "/studio" },
  { to: "/downloader", label: "Tải video", shortLabel: "Tải về", match: (p: string) => p.startsWith("/downloader") },
  { to: "/voices", label: "Giọng nói", shortLabel: "Giọng", match: (p: string) => p.startsWith("/voices") },
  { to: "/admin", label: "Cài đặt", shortLabel: "Cài đặt", match: (p: string) => p.startsWith("/admin") },
];

function NavIcon({ to, active }: { to: string; active: boolean }) {
  const cls = "h-5 w-5 " + (active ? "text-primary" : "text-slate-500");
  if (to === "/") {
    return (
      <svg className={cls} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
        <path strokeLinecap="round" strokeLinejoin="round" d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5.5v-6.5h-5V21H4a1 1 0 0 1-1-1v-9.5Z" />
      </svg>
    );
  }
  if (to === "/downloader") {
    return (
      <svg className={cls} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
        <path strokeLinecap="round" strokeLinejoin="round" d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
      </svg>
    );
  }
  if (to === "/voices") {
    return (
      <svg className={cls} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
        <path strokeLinecap="round" strokeLinejoin="round" d="M12 18.75a6 6 0 0 0 6-6v-1.5m-6 7.5a6 6 0 0 1-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 0 1-3-3V4.5a3 3 0 1 1 6 0v8.25a3 3 0 0 1-3 3Z" />
      </svg>
    );
  }
  return (
    <svg className={cls} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path strokeLinecap="round" strokeLinejoin="round" d="M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.37.49l1.296 2.247a1.125 1.125 0 0 1-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.955.26 1.43l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 0 1-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.281c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 0 1-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.49l-1.297-2.247a1.125 1.125 0 0 1 .26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 0 1 0-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 0 1-.26-1.43l1.297-2.247a1.125 1.125 0 0 1 1.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28Z" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" />
    </svg>
  );
}

export default function AppNavigation() {
  const { pathname } = useLocation();
  const [executionMode, setExecutionMode] = useState<ExecutionMode>(() => {
    return (localStorage.getItem("vietdub_execution_mode") as ExecutionMode) || "CLOUD_FREE_API";
  });

  const handleModeChange = (newMode: ExecutionMode) => {
    setExecutionMode(newMode);
    localStorage.setItem("vietdub_execution_mode", newMode);
    window.dispatchEvent(new CustomEvent("vietdub_mode_change", { detail: newMode }));
  };

  const isCreateActive = pathname.startsWith("/studio/new");

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-line/80 bg-white/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-3.5 py-2.5 sm:gap-4 sm:px-4 sm:py-3">
          <div className="flex min-w-0 items-center gap-3 sm:gap-5">
            <Link to="/" className="group flex shrink-0 items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-orange-500 to-orange-600 text-white shadow-sm transition-transform group-hover:scale-105 sm:h-9 sm:w-9">
                <svg className="h-4 w-4 sm:h-5 sm:w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 18.75a6 6 0 0 0 6-6v-1.5m-6 7.5a6 6 0 0 1-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 0 1-3-3V4.5a3 3 0 1 1 6 0v8.25a3 3 0 0 1-3 3Z" />
                </svg>
              </span>
              <div className="leading-tight">
                <span className="text-[15px] font-extrabold tracking-tight text-ink sm:text-base">
                  VietDub<span className="text-primary">Studio</span>
                </span>
                <span className="hidden text-[11px] font-medium text-ink-soft sm:block">
                  AI Video Dubbing
                </span>
              </div>
            </Link>

            <div className="hidden md:block">
              <ExecutionModeToggle mode={executionMode} onChange={handleModeChange} compact={true} />
            </div>
          </div>

          {/* Mobile compact Cloud/GPU switcher right in the header */}
          <div className="flex items-center md:hidden">
            <div className="inline-flex rounded-xl border border-line bg-slate-100/90 p-0.5 text-[11px] font-bold">
              <button
                type="button"
                onClick={() => handleModeChange("CLOUD_FREE_API")}
                className={
                  "rounded-lg px-2.5 py-1.5 transition " +
                  (executionMode === "CLOUD_FREE_API"
                    ? "bg-primary text-white shadow-xs"
                    : "text-ink-soft")
                }
              >
                ⚡ Cloud
              </button>
              <button
                type="button"
                onClick={() => handleModeChange("GPU_LOCAL")}
                className={
                  "rounded-lg px-2.5 py-1.5 transition " +
                  (executionMode === "GPU_LOCAL"
                    ? "bg-primary text-white shadow-xs"
                    : "text-ink-soft")
                }
              >
                🖥️ GPU
              </button>
            </div>
          </div>

          {/* Desktop nav */}
          <nav className="hidden items-center gap-1 md:flex sm:gap-1.5">
            {NAV_ITEMS.map((item) => {
              const active = item.match(pathname);
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  className={
                    "rounded-xl px-3 py-2 text-sm font-medium transition-colors " +
                    (active
                      ? "bg-primary-soft font-semibold text-primary"
                      : "text-ink-soft hover:bg-slate-100 hover:text-ink")
                  }
                >
                  {item.label}
                </Link>
              );
            })}
            <Link to="/studio/new" className="btn-primary ml-1.5 px-4 py-2 text-sm">
              <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
              </svg>
              <span>Tạo video mới</span>
            </Link>
          </nav>
        </div>
      </header>

      {/* Mobile Bottom Tab Bar (Galaxy S25 Ultra / One UI thumb ergonomics) */}
      <nav
        aria-label="Điều hướng di động"
        className="fixed inset-x-0 bottom-0 z-40 border-t border-line/90 bg-white/95 backdrop-blur-lg md:hidden"
        style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
      >
        <div className="mx-auto grid max-w-md grid-cols-5 items-center px-1.5 py-1.5">
          {NAV_ITEMS.slice(0, 2).map((item) => {
            const active = item.match(pathname);
            return (
              <Link
                key={item.to}
                to={item.to}
                className={
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[11px] font-semibold transition active:scale-95 " +
                  (active ? "text-primary" : "text-ink-soft")
                }
              >
                <NavIcon to={item.to} active={active} />
                <span>{item.shortLabel}</span>
              </Link>
            );
          })}

          <Link
            to="/studio/new"
            className="flex flex-col items-center justify-center active:scale-95"
            aria-label="Tạo video mới"
          >
            <span
              className={
                "flex h-11 w-11 items-center justify-center rounded-2xl shadow-md transition " +
                (isCreateActive
                  ? "bg-orange-600 text-white ring-4 ring-orange-200"
                  : "bg-gradient-to-br from-orange-500 to-orange-600 text-white")
              }
            >
              <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
              </svg>
            </span>
          </Link>

          {NAV_ITEMS.slice(2).map((item) => {
            const active = item.match(pathname);
            return (
              <Link
                key={item.to}
                to={item.to}
                className={
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[11px] font-semibold transition active:scale-95 " +
                  (active ? "text-primary" : "text-ink-soft")
                }
              >
                <NavIcon to={item.to} active={active} />
                <span>{item.shortLabel}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </>
  );
}
