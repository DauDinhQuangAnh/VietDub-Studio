import type { WorkspaceState } from "../../pages/JobWorkspace";

export default function VersionSwitcher({
  state,
}: {
  state: Pick<WorkspaceState, "setSelectedVersion" | "versionConfig" | "viewingVersion">;
}) {
  const { setSelectedVersion, versionConfig, viewingVersion } = state;
  return (
    <>
      {(versionConfig?.versions?.length ?? 0) > 1 && (
        <div className="mb-5 flex flex-col gap-2 rounded-2xl border border-indigo-200/80 bg-surface px-3.5 py-2.5 shadow-xs dark:border-indigo-500/30 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:px-4">
          <div className="no-scrollbar flex items-center gap-2 overflow-x-auto pb-0.5 sm:flex-wrap sm:overflow-visible sm:pb-0">
            <span className="shrink-0 text-xs font-bold text-ink-soft">Phiên bản:</span>
            {versionConfig!.versions.map((ver) => {
              const active = ver.version === viewingVersion;
              return (
                <button
                  key={ver.version}
                  type="button"
                  onClick={() => setSelectedVersion(ver.version)}
                  className={
                    "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl px-3 py-1.5 text-xs font-semibold transition " +
                    (active
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "bg-cream-soft text-ink hover:bg-indigo-50 hover:text-indigo-800 dark:hover:bg-indigo-500/20 dark:hover:text-indigo-200")
                  }
                >
                  <span className="font-mono">v{ver.version}</span>
                  {ver.is_latest && (
                    <span
                      className={
                        "rounded px-1 text-[10px] " +
                        (active
                          ? "bg-white/20 text-white"
                          : "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300")
                      }
                    >
                      Mới nhất
                    </span>
                  )}
                  {ver.quality_score != null && (
                    <span
                      className={
                        "font-mono text-[10px] " + (active ? "text-indigo-100" : "text-ink-soft")
                      }
                    >
                      {ver.quality_score}đ
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          <span className="text-[11px] text-ink-soft">
            Tất cả phiên bản nằm gọn trong cùng 1 tác vụ
          </span>
        </div>
      )}
    </>
  );
}
