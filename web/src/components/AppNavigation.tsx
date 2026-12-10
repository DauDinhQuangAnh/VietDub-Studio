import { useState } from "react";
import { Link, useLocation } from "react-router-dom";

import ExecutionModeToggle, { type ExecutionMode } from "./ExecutionModeToggle";

const NAV_ITEMS = [
  { to: "/", label: "Bảng điều khiển", match: (p: string) => p === "/" || p === "/studio" },
  { to: "/downloader", label: "Tải video", match: (p: string) => p.startsWith("/downloader") },
  { to: "/voices", label: "Giọng nói", match: (p: string) => p.startsWith("/voices") },
  { to: "/admin", label: "Cài đặt", match: (p: string) => p.startsWith("/admin") },
];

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

  return (
    <header className="sticky top-0 z-30 border-b border-line/80 bg-white/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
        <div className="flex items-center gap-3 sm:gap-5">
          <Link to="/" className="group flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-orange-500 to-orange-600 text-white shadow-sm transition-transform group-hover:scale-105">
              <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 18.75a6 6 0 0 0 6-6v-1.5m-6 7.5a6 6 0 0 1-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 0 1-3-3V4.5a3 3 0 1 1 6 0v8.25a3 3 0 0 1-3 3Z" />
              </svg>
            </span>
            <div className="leading-tight">
              <span className="text-base font-extrabold tracking-tight text-ink">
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

        <nav className="flex items-center gap-1 sm:gap-1.5">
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
            <span className="hidden sm:inline">Tạo video mới</span>
            <span className="sm:hidden">Mới</span>
          </Link>
        </nav>
      </div>
    </header>
  );
}
