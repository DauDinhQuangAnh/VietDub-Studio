import { expect, it, vi } from "vitest";
import { defaultOptions } from "../src/lib/api_models";
import { api, fileUrl } from "../src/lib/api_client";
import { hydrateOptions, buildOptions } from "../src/features/creation/options";
import {
  buildBatch,
  buildPaginationItems,
  normalizeJobPage,
  pollJobs,
} from "../src/features/dashboard/options";
import { scheduleLabel } from "../src/features/workspace/status";

it("coerces legacy cloud/HTX configs safely to GPU Local and default offline voice", () => {
  for (const version of [1, 2, 3, 4]) {
    const old = defaultOptions();
    old.meta = { version };
    old.tiktok!.auto_publish = true;
    Object.assign(old, { execution_mode: "CLOUD_FREE_API" });
    old.dubbing.voice = "vi-preset:htx_clear_250";
    old.dubbing.pitch_hz = 12;
    Object.assign(old.subtitle.style, { animation: "pop_scale" });
    const edited = hydrateOptions(old);
    expect(edited.execution_mode).toBe("GPU_LOCAL");
    expect(edited.dubbing.voice).toBe("local:tien-dat");
    expect(edited.dubbing.pitch_hz).toBe(0);
    expect(edited.dubbing.prefer_quality).toBe(false);
    expect(edited.tiktok).toMatchObject({ mode: "inbox", auto_publish: false, convert_vertical: true });
    expect(edited.subtitle.style.animation).toBe("classic");
    expect(edited.subtitle.style.box_width_pct).toBe(94);
    expect(edited.meta?.version).toBe(version);
    const updated = buildOptions(edited, "upload", null, "", "best");
    expect(updated.audio).toEqual(old.audio);
    expect(old.tiktok!.auto_publish).toBe(true);
  }
});
it("preserves offline voice and drops cloned voice when editing an old config", () => {
  const old = defaultOptions();
  old.dubbing.voice = "local:thai-son";
  old.dubbing.custom_voice_id = "clone-123";
  const submitted = buildOptions(hydrateOptions(old), "upload", null, "", "best");
  expect(submitted.dubbing.custom_voice_id).toBeNull();
  expect(submitted.dubbing.voice).toBe("local:thai-son");
  expect(old.dubbing.custom_voice_id).toBe("clone-123");
});
it("uses the same offline voice and music defaults in batch", () => {
  const job = buildBatch("vi_offline_tiendat", "none", false);
  expect(job.execution_mode).toBe("GPU_LOCAL");
  expect(job.dubbing).toEqual(defaultOptions().dubbing);
  expect(job.subtitle.burn_in).toBe(false);
  expect(job.subtitle.style.animation).toBe("classic");
  expect(job.subtitle.style.box_width_pct).toBe(94);
  expect(job.audio.original_volume).toBe(0.1);
  expect(job.audio.original_music_volume).toBe(1);
  expect(job.tiktok?.auto_publish).toBe(false);
  expect(job.tiktok?.convert_vertical).toBe(true);
  expect(pollJobs([])).toBe(30000);
});
it("never labels an inbox draft as public", () => {
  expect(
    scheduleLabel({ status: "done", mode: "inbox", tiktok_status: "SEND_TO_USER_INBOX" }),
  ).toBe("Đã gửi vào hộp thư");
  expect(scheduleLabel({ status: "done", tiktok_status: "FAILED" })).toBe("Lỗi");
  expect(scheduleLabel({ status: "processing" })).toBe("Đang xử lý");
});
it("uses ngrok headers and versioned links", async () => {
  const mock = vi.fn(async (_path: string, _request: RequestInit) => new Response("{}"));
  vi.stubGlobal("fetch", mock);
  await api.get("/api/jobs");
  expect(new Headers(mock.mock.calls[0][1].headers).get("ngrok-skip-browser-warning")).toBe("true");
  expect(fileUrl("a", "name 1.mp4", 2)).toBe("/api/jobs/a/files/name%201.mp4?version=2");
  vi.unstubAllGlobals();
});

it("retains the analyzed channel only for a downloaded video", () => {
  const metadata = { url: "https://youtu.be/abc123", title: "Piano", uploader: "Mark Rober", qualities: [] };
  const options = buildOptions(defaultOptions(), "download", metadata, metadata.url, "720p");
  expect(options.source.download?.uploader).toBe("Mark Rober");
  expect(buildOptions(options, "upload", null, "", "best").source.download).toBeUndefined();
});

it("builds compact pagination items with ellipsis and polls active paginated jobs", () => {
  expect(buildPaginationItems(1, 5)).toEqual([1, 2, 3, 4, 5]);
  expect(buildPaginationItems(1, 11)).toEqual([1, 2, 3, 4, 5, "ellipsis", 11]);
  expect(buildPaginationItems(6, 11)).toEqual([1, "ellipsis", 5, 6, 7, "ellipsis", 11]);
  expect(buildPaginationItems(11, 11)).toEqual([1, "ellipsis", 7, 8, 9, 10, 11]);

  const page = normalizeJobPage({
    items: [],
    page: 2,
    page_size: 10,
    total: 12,
    total_pages: 2,
    counts: { all: 12, active: 1, done: 11, failed: 0 },
  });
  expect(pollJobs(page)).toBe(3000);
  expect(pollJobs({ ...page, counts: { all: 12, active: 0, done: 12, failed: 0 } })).toBe(30000);
});
