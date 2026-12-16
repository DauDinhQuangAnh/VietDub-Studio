import { expect, test } from "vitest";
import {
  summary,
  historyCsv,
  type Entry,
} from "../src/features/analytics/metrics";

const sample = (
  day: string,
  version: number,
  views: number,
  name = "Cáp sạc",
): Entry => ({
  day,
  revision: day,
  title: "=Sheet",
  data: {
    kind: "video",
    job_id: "demo",
    version,
    views,
    follows: views / 100,
    products: [{ name, clicks: 7, orders: 2, commission: 17000 }],
  },
});
test("snapshots count only the latest per version, merge products across videos", () => {
  const r = summary([
    sample("2026-11-03", 1, 500),
    sample("2026-11-01", 1, 100),
    sample("2026-11-02", 2, 1000, " CÁP   sạc "),
  ]);
  expect(r).toMatchObject({
    views: 1500,
    follows: 15,
    rate: 10,
    commission: 34000,
    orders: 4,
    clicks: 14,
  });
  expect(r.products).toHaveLength(1);
  expect(r.products[0].videos).toBe(2);
});
test("channel is separate and zero views have no conversion rate", () => {
  const r = summary([
    sample("2026-11-03", 1, 0),
    {
      day: "2026-11-02",
      title: "Kênh",
      revision: "r",
      data: { kind: "channel", followers: 2150 },
    },
  ]);
  expect(r.channel[0].followers).toBe(2150);
  expect(r.follows).toBe(0);
  expect(r.rate).toBeNull();
  expect(r.videos[0].rate).toBeNull();
});
test("CSV keeps a single line per snapshot and escapes spreadsheet formulas", () => {
  const csv = historyCsv([sample("2026-11-02", 1, 1200)]);
  expect(csv.split("\r\n")).toHaveLength(2);
  expect(csv).toContain("'=Sheet");
  expect(csv).toContain("17000");
});
