import { Link } from "react-router-dom";

import JobConfigHistoryCard from "../../components/JobConfigHistoryCard";

import QualityScorecard from "../../components/QualityScorecard";
import Spinner from "../../components/Spinner";
import { fileUrl } from "../../lib/api_client";

import type { WorkspaceState } from "../../pages/JobWorkspace";

export default function Player({
  state,
}: {
  state: Pick<
    WorkspaceState,
    | "selectFile"
    | "files"
    | "id"
    | "isJobBusy"
    | "isSaving"
    | "qualityReport"
    | "resultVideo"
    | "saveMessage"
    | "saveVideoAs"
    | "setSelectedVersion"
    | "viewingVersion"
  >;
}) {
  const {
    id,
    isJobBusy,
    isSaving,
    qualityReport,
    resultVideo,
    saveMessage,
    saveVideoAs,
    setSelectedVersion,
    viewingVersion,
  } = state;
  return (
    <div className="min-w-0 lg:col-span-8">
      {state.files && state.files.videos.length > 1 && (
        <label className="block text-sm mb-2">
          Tệp phát, tải và gửi
          <select
            className="input w-full min-w-0"
            value={resultVideo?.name}
            onChange={(e) => state.selectFile(e.target.value)}
          >
            {state.files.videos.map((v) => (
              <option key={v.name}>{v.name}</option>
            ))}
          </select>
        </label>
      )}
      {resultVideo ? (
        <section className="overflow-hidden rounded-2xl border border-line bg-surface shadow-card">
          <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3.5 sm:px-5">
            <div className="min-w-0">
              <h2 className="text-sm font-bold text-ink">
                Video đã lồng tiếng — Phiên bản v{viewingVersion}
              </h2>
              <p className="truncate text-xs text-ink-soft">{resultVideo.name}</p>
            </div>
            <span className="shrink-0 whitespace-nowrap rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30">
              Sẵn sàng
            </span>
          </div>
          <div className="bg-slate-950 p-2 sm:p-3">
            <video
              key={`${id}-v${viewingVersion}-${resultVideo.name}`}
              controls
              playsInline
              preload="metadata"
              className="mx-auto max-h-[72svh] w-full max-w-[405px] rounded-xl bg-black object-contain"
              src={fileUrl(id, resultVideo.name, viewingVersion)}
            />
          </div>
          <div className="flex flex-col gap-2.5 border-t border-line px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5 sm:py-3.5">
            <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
              <button
                type="button"
                className="btn-ghost whitespace-nowrap px-3 py-1.5 text-xs"
                disabled={isSaving}
                onClick={() => saveVideoAs(resultVideo.name)}
              >
                {isSaving && <Spinner className="h-3 w-3" />}
                {isSaving ? "Đang lưu..." : "Chọn vị trí lưu"}
              </button>
            </div>
            <a
              href={fileUrl(id, resultVideo.name, viewingVersion)}
              download
              className="btn-primary w-full whitespace-nowrap px-4 py-2 text-xs sm:w-auto sm:py-1.5"
            >
              Tải video v{viewingVersion} ({(resultVideo.size_bytes / 1024 / 1024).toFixed(1)} MB)
            </a>
          </div>
          {saveMessage && (
            <div className="border-t border-line bg-cream-soft px-5 py-2.5 text-xs text-ink-soft">
              {saveMessage && <p>{saveMessage}</p>}
            </div>
          )}
        </section>
      ) : (
        <div className="card flex items-center justify-between gap-3 text-sm text-ink-soft">
          Chưa tìm thấy video kết quả.
          <Link
            to={"/studio/jobs/" + id + "/edit?version=" + viewingVersion}
            className="btn-ghost shrink-0"
          >
            Mở trình chỉnh sửa
          </Link>
        </div>
      )}

      {qualityReport?.available && <QualityScorecard report={qualityReport} />}

      <div className="mt-6">
        <JobConfigHistoryCard
          jobId={id}
          selectedVersion={viewingVersion}
          onSelectVersion={setSelectedVersion}
          isJobBusy={isJobBusy}
        />
      </div>
    </div>
  );
}
