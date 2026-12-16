import { describe, expect, it } from "vitest";
import { defaultOptions } from "../src/lib/api_models";
import { buildOptions, hydrateOptions, STEPS } from "../src/features/creation/options";
import {
  clockLabel,
  countWords,
  hookSummary,
  hookSummaryFromConfig,
  hookValidationError,
  hookWindowSec,
  hookWordBudget,
  isHookEnabled,
  parseClock,
  recommendedHook,
} from "../src/features/creation/hook";

describe("Hook 3 giây đầu", () => {
  it("defaults to off and keeps the HTX male voice untouched", () => {
    const opts = defaultOptions();
    expect(opts.hook).toEqual({
      trim_leading_silence: false,
      teaser_mode: "off",
      teaser_duration_sec: 2.2,
      teaser_start_sec: null,
      teaser_badge_text: null,
      verbal_hook_mode: "off",
      verbal_hook_text: null,
    });
    expect(opts.source.trim_end_seconds ?? null).toBeNull();
    expect(opts.dubbing).toMatchObject({
      voice: "vi-preset:tiktok_review",
      pitch_hz: 10,
      rate_percent: 8,
    });
    expect(isHookEnabled(opts)).toBe(false);
    expect(STEPS.map((s) => s.key)).toContain("hook");
  });

  it("hydrates legacy job_config without hook and preserves partial hook", () => {
    const legacy = defaultOptions();
    delete legacy.hook;
    legacy.meta = { version: 3 };
    const edited = hydrateOptions(legacy);
    expect(edited.hook).toEqual(defaultOptions().hook);
    expect(hookSummary(edited.hook)).toBe("Tắt");

    const partial = defaultOptions();
    partial.hook = { teaser_mode: "auto" } as never;
    expect(hydrateOptions(partial).hook).toMatchObject({
      teaser_mode: "auto",
      teaser_duration_sec: 2.2,
      verbal_hook_mode: "off",
    });
    const built = buildOptions(hydrateOptions(partial), "upload", null, "", "best", null);
    expect(built.hook?.teaser_mode).toBe("auto");
  });

  it("matches the backend word budget and window", () => {
    expect(hookWordBudget(2.2, 8)).toBe(10);
    expect(hookWordBudget(3.0, 8)).toBe(14);
    expect(hookWordBudget(0.5, 8)).toBe(6);
    expect(hookWordBudget(9, 8)).toBe(16);
    const hook = defaultOptions().hook!;
    expect(hookWindowSec(hook)).toBe(3);
    expect(hookWindowSec({ ...hook, teaser_mode: "auto", teaser_duration_sec: 2.5 })).toBe(2.5);
    expect(countWords("  Đừng   sạc iPhone kiểu này nữa... ")).toBe(6);
  });

  it("validates manual teaser and custom hook before submit", () => {
    const opts = defaultOptions();
    expect(hookValidationError(opts)).toBeNull();
    opts.hook = { ...opts.hook!, teaser_mode: "manual" };
    expect(hookValidationError(opts)).toMatch(/mốc giây/);
    opts.hook = { ...opts.hook!, teaser_start_sec: 95, verbal_hook_mode: "custom" };
    expect(hookValidationError(opts)).toMatch(/câu hook/);
    opts.hook = { ...opts.hook!, verbal_hook_text: "Tưởng dễ, ai ngờ..." };
    expect(hookValidationError(opts)).toBeNull();
  });

  it("summarizes like the backend history label", () => {
    const hook = {
      ...recommendedHook(defaultOptions().hook!),
      teaser_badge_text: "Kết quả sau 3 ngày...",
    };
    expect(hookSummary(hook)).toBe(
      "Cắt đầu tĩnh · Teaser tự động 2.2s · Chữ nổi “Kết quả sau 3 ngày...” · Câu hook AI",
    );
    expect(
      hookSummary({
        teaser_mode: "manual",
        teaser_start_sec: 95,
        teaser_duration_sec: 3,
        verbal_hook_mode: "custom",
        verbal_hook_text: "Đừng làm kiểu này nữa...",
      }),
    ).toBe("Teaser từ 1:35 (3s) · Câu hook “Đừng làm kiểu này nữa...”");
    expect(hookSummaryFromConfig(null)).toBe("Tắt");
    expect(
      hookSummaryFromConfig({ hook_trim_leading_silence: true, hook_teaser_mode: "off" } as never),
    ).toBe("Cắt đầu tĩnh");
  });

  it("parses and formats clock values", () => {
    expect(parseClock("1:35")).toBe(95);
    expect(parseClock("95,5")).toBe(95.5);
    expect(parseClock("")).toBeNull();
    expect(parseClock("1:2:3")).toBeNull();
    expect(parseClock("-4")).toBeNull();
    expect(clockLabel(95)).toBe("1:35");
    expect(clockLabel(62.5)).toBe("1:02.5");
  });
});
