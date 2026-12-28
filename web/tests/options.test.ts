import { expect, it, vi } from "vitest";
import { defaultOptions } from "../src/lib/api_models";
import { api, fileUrl } from "../src/lib/api_client";
import { hydrateOptions, buildOptions } from "../src/features/creation/options";
import { buildBatch, pollJobs } from "../src/features/dashboard/options";
import { scheduleLabel } from "../src/features/workspace/status";

it("keeps HTX and legacy versions safe to edit", () => {
  for (const version of [1, 2, 3, 4]) {
    const old = defaultOptions();
    old.meta = { version };
    old.tiktok!.auto_publish = true;
    old.dubbing.pitch_hz = 0;
    Object.assign(old.subtitle.style, { animation: "pop_scale" });
    const edited = hydrateOptions(old);
    expect(edited.tiktok).toMatchObject({ mode: "inbox", auto_publish: false, convert_vertical: true });
    expect(edited.subtitle.style.animation).toBe("classic");
    expect(edited.subtitle.style.box_width_pct).toBe(94);
    expect(edited.dubbing.pitch_hz).toBe(0);
    expect(edited.meta?.version).toBe(version);
    const updated = buildOptions(edited, "upload", null, "", "best");
    expect(updated.audio).toEqual(old.audio);
    expect(old.tiktok!.auto_publish).toBe(true);
  }
});
it("submits a stock voice even when an old config used a cloned voice", () => {
  const old = defaultOptions();
  old.dubbing.voice = "vi-preset:podcast";
  old.dubbing.custom_voice_id = "clone-123";
  const submitted = buildOptions(hydrateOptions(old), "upload", null, "", "best");
  expect(submitted.dubbing.custom_voice_id).toBeNull();
  expect(submitted.dubbing.voice).toBe("vi-preset:podcast");
  expect(old.dubbing.custom_voice_id).toBe("clone-123");
});
it("uses the same voice and music defaults in batch", () => {
  const job = buildBatch("htx_tech_review", "none", false);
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
