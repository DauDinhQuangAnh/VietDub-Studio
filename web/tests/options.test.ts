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
    expect(edited.tiktok).toMatchObject({ mode: "inbox", auto_publish: false });
    expect(edited.subtitle.style.animation).toBe("karaoke_pop");
    expect(edited.dubbing.pitch_hz).toBe(0);
    expect(edited.meta?.version).toBe(version);
    const updated = buildOptions(edited, "upload", null, "", "best", null);
    expect(updated.audio).toEqual(old.audio);
    expect(old.tiktok!.auto_publish).toBe(true);
  }
});
it("uses the same voice and music defaults in batch", () => {
  const job = buildBatch("htx_tech_review", "karaoke_pop", false);
  expect(job.dubbing).toEqual(defaultOptions().dubbing);
  expect(job.audio.original_music_volume).toBe(0.95);
  expect(job.tiktok?.auto_publish).toBe(false);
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

it("ép cấu hình tiếng Việt cũ về giọng khóa cứng NamMinh +8% +10Hz", async () => {
  const { withLockedVoice, LOCKED_VI_VOICE } = await import("../src/lib/job_options");
  const old = defaultOptions();
  old.dubbing = { ...old.dubbing, voice: "gemini:Fenrir", rate_percent: 6, pitch_hz: 0 };
  const locked = withLockedVoice(old).dubbing;
  expect([locked.voice, locked.rate_percent, locked.pitch_hz]).toEqual([
    LOCKED_VI_VOICE.voice,
    8,
    10,
  ]);
  const en = { ...old, dubbing: { ...old.dubbing, target_language: "en", voice: "en-US-GuyNeural" } };
  expect(withLockedVoice(en)).toBe(en);
});
