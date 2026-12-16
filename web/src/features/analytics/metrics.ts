export type Product = {
  name: string;
  clicks: number;
  orders: number;
  commission: number;
};
export type Video = {
  kind: "video";
  job_id: string;
  version: number;
  views: number;
  follows: number;
  products: Product[];
};
export type Channel = { kind: "channel"; followers: number };
export type Entry = {
  day: string;
  revision: string;
  title: string;
  data: Video | Channel;
};
export type Selection = {
  day?: string;
  job?: string;
  version?: number;
  edit?: Entry;
};

export function today() {
  return new Date(Date.now() + 7 * 3600000).toISOString().slice(0, 10);
}
export const dateLabel = (day: string) => day.split("-").reverse().join("/");
export const fmt = (n: number) =>
  n.toLocaleString("vi-VN", { maximumFractionDigits: 2 });
export const currency = (n: number) => fmt(n) + " ₫";
export const ratio = (value: number, total: number, scale = 1) =>
  total ? (value * scale) / total : null;
export const scope = (d: Entry["data"]) =>
  d.kind === "video" ? d.job_id + ":" + d.version : "channel";
export const productId = (name: string) =>
  name.trim().replace(/\s+/g, " ").toLocaleLowerCase("vi").normalize("NFC");

export function sum(
  items: Pick<Product, "orders" | "clicks" | "commission">[],
) {
  return items.reduce(
    (a, p) => ({
      clicks: a.clicks + p.clicks,
      orders: a.orders + p.orders,
      commission: a.commission + p.commission,
    }),
    { clicks: 0, orders: 0, commission: 0 },
  );
}

export function summary(rows: Entry[]) {
  const sorted = [...rows].sort((a, b) => a.day.localeCompare(b.day));
  const channel = sorted.flatMap((r) =>
    r.data.kind === "channel"
      ? [{ day: r.day, followers: r.data.followers }]
      : [],
  );
  const current = new Map<string, Entry & { data: Video }>();
  for (const r of sorted) {
    if (r.data.kind === "video")
      current.set(scope(r.data), { ...r, data: r.data });
  }
  const products = new Map<string, Product & { videos: number }>();
  const videos = Array.from(current.values()).map((r) => {
    for (const p of r.data.products) {
      const key = productId(p.name);
      const old = products.get(key);
      products.set(key, {
        name: p.name,
        videos: (old?.videos ?? 0) + 1,
        ...sum(old ? [old, p] : [p]),
      });
    }
    return {
      ...r,
      ...sum(r.data.products),
      rate: ratio(r.data.follows, r.data.views, 1000),
    };
  });
  const views = videos.reduce((n, r) => n + r.data.views, 0);
  const follows = videos.reduce((n, r) => n + r.data.follows, 0);
  return {
    videos,
    channel,
    products: [...products.values()].sort(
      (a, b) => b.commission - a.commission || b.orders - a.orders,
    ),
    views,
    follows,
    rate: ratio(follows, views, 1000),
    ...sum(videos),
  };
}

// One row per observation. Keep products in a single field to avoid inflating view totals.
export function historyCsv(rows: Entry[]) {
  const escape = (value: string | number) => {
    const raw = String(value);
    const safe = /^\s*[=+@-]/.test(raw) ? "'" + raw : raw;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const data = rows.map(({ day, title, data: d }) => {
    if (d.kind === "channel")
      return [day, title, "", "", d.followers, "", "", "", "", "", ""];
    const totals = sum(d.products);
    return [
      day,
      title,
      d.job_id,
      d.version,
      "",
      d.views,
      d.follows,
      totals.clicks,
      totals.orders,
      totals.commission,
      JSON.stringify(d.products),
    ];
  });
  return (
    "\uFEFF" +
    [
      [
        "Ngày",
        "Tên",
        "Job",
        "Phiên bản",
        "Follower kênh",
        "Lượt xem",
        "Follow từ video",
        "Lượt nhấp",
        "Đơn",
        "Hoa hồng VND",
        "Sản phẩm",
      ],
      ...data,
    ]
      .map((row) => row.map(escape).join(","))
      .join("\r\n")
  );
}
export function downloadHistory(rows: Entry[]) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([historyCsv(rows)], { type: "text/csv;charset=utf-8" }),
  );
  a.download = "vietdub-analytics-" + today() + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
