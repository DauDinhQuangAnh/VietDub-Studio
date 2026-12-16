import { useState } from "react";
import { dateLabel, fmt } from "./metrics";

type Point = { day: string; followers: number };

export default function Growth({
  series,
  add,
}: {
  series: Point[];
  add: () => void;
}) {
  const [period, setPeriod] = useState(30);
  const last = series.at(-1);
  const points = series.filter(
    (p) =>
      !period || Date.parse(p.day) > Date.parse(last!.day) - period * 86400000,
  );
  const start = points[0];
  const diff = last ? last.followers - start.followers : 0;
  const values = points.map((p) => p.followers);
  const min = Math.min(...values),
    max = Math.max(...values);
  const coords = points.map((p) => ({
    x:
      2 +
      (596 * (Date.parse(p.day) - Date.parse(start.day))) /
        Math.max(1, Date.parse(last!.day) - Date.parse(start.day)),
    y: max === min ? 54 : 96 - ((p.followers - min) / (max - min)) * 84,
    ...p,
  }));
  const path = coords.map((p) => p.x + "," + p.y).join(" ");
  return (
    <section className="card grid min-w-0 items-center gap-4 md:grid-cols-[240px_1fr]">
      <div>
        <h2 className="text-sm font-medium text-ink-soft">
          Follower toàn kênh
        </h2>
        <p className="my-2 text-4xl font-bold tracking-tight tabular-nums">
          {last ? fmt(last.followers) : "—"}
        </p>
        {points.length > 1 ? (
          <p
            className={
              "text-sm font-semibold " +
              (diff < 0
                ? "text-rose-500"
                : "text-emerald-600 dark:text-emerald-400")
            }
          >
            {diff > 0 ? "+" : ""}
            {fmt(diff)} từ {dateLabel(start.day)}
          </p>
        ) : (
          <p className="text-xs text-ink-soft">
            {last
              ? "Ghi nhận ngày " + dateLabel(last.day)
              : "Chưa ghi nhận số liệu"}
          </p>
        )}
        <button type="button" className="btn-ghost mt-4 text-xs" onClick={add}>
          Cập nhật follower
        </button>
      </div>
      <div className="min-w-0">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">Tăng trưởng follower</h3>
          <div className="flex rounded-xl bg-cream-soft p-1">
            {[7, 30, 0].map((p) => (
              <button
                type="button"
                key={p}
                aria-pressed={period === p}
                onClick={() => setPeriod(p)}
                className={
                  "rounded-lg px-2.5 py-1.5 text-xs font-semibold " +
                  (period === p
                    ? "bg-surface text-primary shadow-xs"
                    : "text-ink-soft")
                }
              >
                {p ? p + " ngày" : "Tất cả"}
              </button>
            ))}
          </div>
        </div>
        {points.length > 1 ? (
          <>
            <svg
              viewBox="0 0 600 110"
              preserveAspectRatio="none"
              className="h-28 w-full overflow-visible"
              role="img"
              aria-label={
                "Từ " +
                fmt(start.followers) +
                " đến " +
                fmt(last!.followers) +
                " follower"
              }
            >
              <defs>
                <linearGradient id="growth" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="currentColor" stopOpacity=".22" />
                  <stop offset="1" stopColor="currentColor" stopOpacity=".01" />
                </linearGradient>
              </defs>
              {[12, 54, 96].map((y) => (
                <line
                  key={y}
                  x1="0"
                  x2="600"
                  y1={y}
                  y2={y}
                  className="stroke-line"
                  strokeDasharray="4 4"
                />
              ))}
              <polygon
                points={"2,108 " + path + " 598,108"}
                fill="url(#growth)"
                className="text-primary"
              />
              <polyline
                points={path}
                fill="none"
                className="stroke-primary"
                strokeWidth="2.5"
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
              />
              {coords.map((p) => (
                <circle
                  key={p.day}
                  cx={p.x}
                  cy={p.y}
                  r={coords.length > 60 ? 2 : 4}
                  className="fill-primary stroke-surface"
                  strokeWidth="1.5"
                >
                  <title>{dateLabel(p.day) + " · " + fmt(p.followers)}</title>
                </circle>
              ))}
            </svg>
            <div className="flex justify-between text-[11px] text-ink-soft">
              <span>
                {dateLabel(start.day)} · {fmt(start.followers)}
              </span>
              <span>
                {dateLabel(last!.day)} · {fmt(last!.followers)}
              </span>
            </div>
          </>
        ) : (
          <div className="flex min-h-28 items-center justify-center rounded-xl border border-dashed border-line bg-cream px-4 text-center text-sm leading-relaxed text-ink-soft">
            {last
              ? "Cần thêm một ngày trong khoảng đã chọn để so sánh."
              : "Nhập tổng follower ở hai ngày khác nhau để xem mức tăng."}
          </div>
        )}
      </div>
    </section>
  );
}
