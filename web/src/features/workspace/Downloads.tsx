import { fileUrl } from "../../lib/api_client";

import type { WorkspaceState } from "../../pages/JobWorkspace";

export default function Downloads({
  state,
}: {
  state: Pick<WorkspaceState, "files" | "id" | "viewingVersion">;
}) {
  const { files, id, viewingVersion } = state;
  return (
    <div className="card">
      <h2 className="text-sm font-bold text-ink">Phụ đề & Tệp xuất</h2>
      <p className="mt-0.5 text-xs text-ink-soft">
        Tải nhanh các định dạng phụ đề đã đồng bộ thời gian.
      </p>

      {files?.subtitles?.length ? (
        <div className="mt-4 space-y-4">
          {files.subtitles.map((group) => (
            <div
              key={group.language}
              className="rounded-xl border border-line bg-cream-soft/70 p-3.5"
            >
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-bold text-ink">{group.label}</span>
                <span className="rounded-md bg-surface px-2 py-0.5 text-[11px] font-semibold uppercase text-ink-soft ring-1 ring-line">
                  {group.language}
                </span>
              </div>
              {group.preview_text && (
                <p className="mb-3 line-clamp-4 whitespace-pre-line rounded-lg bg-surface p-2.5 text-xs leading-relaxed text-ink-soft ring-1 ring-line/70">
                  {group.preview_text}
                </p>
              )}
              <div className="flex flex-wrap gap-1.5">
                {group.files.map((f) => (
                  <a
                    key={f.name}
                    href={fileUrl(id, f.name, viewingVersion)}
                    download
                    className="rounded-lg border border-line bg-surface px-2.5 py-1 text-[11px] font-semibold uppercase text-ink transition hover:border-primary hover:text-primary"
                  >
                    {f.format}
                  </a>
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="mt-4 text-xs text-ink-soft">Chưa có tệp phụ đề.</p>
      )}
    </div>
  );
}
