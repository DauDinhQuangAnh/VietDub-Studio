import { buildPaginationItems } from "../features/dashboard/options";

export interface PaginationBarProps {
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
  itemLabel?: string;
  navLabel?: string;
  isFetching?: boolean;
  onPageChange: (nextPage: number) => void;
}

export default function PaginationBar({
  page,
  pageSize,
  total,
  totalPages,
  itemLabel = "dự án",
  navLabel = "Phân trang dự án",
  isFetching = false,
  onPageChange,
}: PaginationBarProps) {
  if (total <= 0) return null;

  const startIndex = (page - 1) * pageSize + 1;
  const endIndex = Math.min(total, page * pageSize);
  const pages = buildPaginationItems(page, totalPages);

  return (
    <div className="mt-5 flex flex-col gap-3 rounded-2xl border border-line/80 bg-surface px-4 py-3 shadow-xs sm:flex-row sm:items-center sm:justify-between">
      <p className="text-xs font-medium text-ink-soft">
        Hiển thị{" "}
        <span className="font-bold text-ink">
          {startIndex}–{endIndex}
        </span>{" "}
        / <span className="font-bold text-ink">{total}</span> {itemLabel}
        {totalPages > 1 && (
          <span className="ml-1.5 text-ink-soft">
            (Trang {page}/{totalPages})
          </span>
        )}
        {isFetching && <span className="ml-2 text-primary">· Đang tải...</span>}
      </p>

      {totalPages > 1 && (
        <nav
          aria-label={navLabel}
          className="flex flex-wrap items-center justify-center gap-1.5 sm:justify-end"
        >
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
            className="inline-flex min-h-[36px] items-center justify-center rounded-xl border border-line bg-surface px-3 text-xs font-semibold text-ink transition hover:border-slate-300 hover:bg-cream-soft disabled:cursor-not-allowed disabled:opacity-45 dark:hover:border-slate-600"
          >
            ← Trước
          </button>

          {pages.map((entry, idx) =>
            entry === "ellipsis" ? (
              <span
                key={`ellipsis-${idx}`}
                aria-hidden="true"
                className="inline-flex min-h-[36px] min-w-[28px] items-center justify-center text-xs font-semibold text-ink-soft"
              >
                …
              </span>
            ) : (
              <button
                key={entry}
                type="button"
                aria-current={entry === page ? "page" : undefined}
                onClick={() => onPageChange(entry)}
                className={
                  "inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded-xl px-2.5 text-xs font-bold transition " +
                  (entry === page
                    ? "bg-primary text-white shadow-xs"
                    : "border border-line bg-surface text-ink-soft hover:border-slate-300 hover:bg-cream-soft hover:text-ink dark:hover:border-slate-600")
                }
              >
                {entry}
              </button>
            ),
          )}

          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onPageChange(page + 1)}
            className="inline-flex min-h-[36px] items-center justify-center rounded-xl border border-line bg-surface px-3 text-xs font-semibold text-ink transition hover:border-slate-300 hover:bg-cream-soft disabled:cursor-not-allowed disabled:opacity-45 dark:hover:border-slate-600"
          >
            Sau →
          </button>
        </nav>
      )}
    </div>
  );
}
