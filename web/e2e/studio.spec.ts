import { test, expect } from "@playwright/test";
import { defaultOptions } from "../src/lib/options.generated";

for (const width of [412, 1440])
  test("studio at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 915 });
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const job = {
      id: "sample",
      status: "done",
      tts_engine: "gtts",
      tts_voice: "vi · 0.915×",
      tts_fallback: true,
      config_summary: {
        dubbing_enabled: true,
        target_language: "vi",
        voice: "vi-preset:tiktok_review",
      },
      current_version: 4,
      version_count: 4,
      filename: "a".repeat(155) + ".mp4",
      created_at: "2026-12-15T05:00:00Z",
    };
    const options = defaultOptions();
    options.source.input_mode = "upload";
    const versions = [1, 2, 3, 4].map((version) => ({
      ...job,
      version,
      changes: [],
      is_latest: version === 4,
      has_video: true,
    }));
    await page.route("**/api/**", async (route) => {
      const url = new URL(route.request().url());
      const version = Number(url.searchParams.get("version")) || 4;
      const path = url.pathname;
      if (path.endsWith("/voices/vi")) {
        return route.fulfill({ json: [
          { id: "vi-preset:htx_clear_250", label: "HTX 250 Hz Clear" },
          { id: "vi-preset:tiktok_review", label: "NamMinh Review" },
        ] });
      }
      if (path.endsWith("/voice-sample")) {
        const body = route.request().postDataJSON();
        const clear = body.voice === "vi-preset:htx_clear_250";
        expect(body.engine).toBe(clear ? "auto" : "gtts");
        expect(body.pitch_hz).toBe(clear ? 0 : 20);
        if (!clear) expect(body.voice).toBe("vi-preset:tiktok_review");
        return route.fulfill({
          contentType: "audio/mpeg",
          headers: { "X-TTS-Engine": "gtts" },
          body: "mock",
        });
      }
      if (route.request().method() !== "GET") {
        errors.push("Unexpected write");
        return route.abort();
      }
      if (path.includes("/files/")) return route.fulfill({ status: 204 });
      const data =
        path === "/api/jobs"
          ? [job]
          : path.endsWith("/sample")
            ? job
            : path.endsWith("/config")
              ? {
                  ...job,
                  available: true,
                  active_version: 4,
                  current_version: version,
                  source_file_exists: true,
                  versions,
                  options,
                }
              : path.endsWith("/files")
                ? {
                    videos: [
                      { name: "v" + version + ".vi.dubbed.mp4", size_bytes: 9000, language: "vi" },
                    ],
                    subtitles: [{ language: "vi", files: [] }],
                  }
                : path.endsWith("/languages")
                  ? { sources: ["en"], targets: ["vi"] }
                  : path.endsWith("/logs")
                    ? { entries: [], stages: [] }
                    : path.endsWith("/quality")
                      ? { available: false }
                      : path.endsWith("/status")
                        ? { connected: false }
                        : path.includes("/subtitles/")
                          ? [{ start: 0, end: 1, text: "Nội dung thử" }]
                          : [];
      return route.fulfill({ json: data });
    });
    async function check() {
      expect(errors).toEqual([]);
      await expect(page.locator("main")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width,
      );
      const nav = page.locator("nav.fixed");
      if (width === 412) await expect(nav).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      const overlaps = await page.evaluate(() => {
        const top = document.querySelector("nav.fixed")?.getBoundingClientRect().top || innerHeight;
        const buttons = Array.from(document.querySelectorAll("main button")).filter(
          (b) => b.getBoundingClientRect().height,
        );
        return buttons.length
          ? buttons[buttons.length - 1].getBoundingClientRect().bottom > top + 1
          : false;
      });
      expect(overlaps).toBe(false);
    }
    await page.goto("/studio");
    await expect(page.getByTitle(job.filename).first()).toBeVisible();
    await expect(page.getByText(/Đã dùng dự phòng gTTS · vi · 0.915×/).first()).toBeVisible();
    await check();
    // Trang nhan ban giong va trang Phan tich da go: duong dan cu ve trang chu, menu khong con 2 muc.
    for (const removed of ["/voices", "/analytics"]) {
      await page.goto(removed);
      await expect(page).toHaveURL(/\/$/);
      await expect(page.locator(`a[href^="${removed}"]`)).toHaveCount(0);
    }
    if (width === 412) {
      // Studio, Tai ve, nut tao, Cai dat: 4 o rong bang nhau.
      const cells = page.locator("nav.fixed a");
      await expect(cells).toHaveCount(4);
      const widths = await cells.evaluateAll((links) =>
        links.map((a) => Math.round(a.getBoundingClientRect().width)),
      );
      expect(Math.max(...widths) - Math.min(...widths)).toBeLessThanOrEqual(1);
    }
    await page.goto("/studio/jobs/sample?version=1");
    await expect(page.locator("video").first()).toHaveAttribute("src", /v1.*version=1/);
    await check();
    await page.getByRole("button", { name: /^v2/ }).first().click();
    await expect(page.locator("video").first()).toHaveAttribute("src", /v2.*version=2/);
    await page.getByRole("link", { name: "Sửa phụ đề" }).first().click();
    await expect(page.locator("textarea").first()).toHaveValue("Nội dung thử");
    await expect(page).toHaveURL(/edit\?version=2/);
    await check();
    await page.goto("/studio/new?fromJob=sample&version=1&step=review");
    await expect(page.getByText("Xem lại cấu hình đã xác nhận")).toBeVisible();
    await check();
    await page.goto("/studio/new?fromJob=sample&version=1&step=voice");
    await expect(page.getByText("Cao độ mục tiêu 250 Hz")).toBeVisible();
    await expect(page.getByRole("button", { name: /Thử giọng dự phòng/ })).toHaveCount(0);
    await page.getByRole("button", { name: /Nghe thử giọng này/ }).click();
    await expect(page.getByText("Đang nghe HTX Clear · 250 Hz")).toBeVisible();
    await check();
    await page.getByRole("button", { name: /NamMinh Review/ }).click();
    await page.getByRole("checkbox", { name: /Ưu tiên chất lượng giọng/ }).check();
    await expect(page.getByRole("button", { name: /Thử Gemini/ })).toBeVisible();
    await page.getByRole("button", { name: /Thử giọng dự phòng gTTS/ }).click();
    await expect(page.getByText("Đang nghe gTTS (dự phòng)")).toBeVisible();
    await check();
    const pitch = page.getByRole("slider").last();
    await expect(pitch).toHaveValue("20");
    await pitch.press("ArrowLeft");
    await expect(pitch).toHaveValue("19");
    await expect(page.locator("main audio")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Hook 3 giây/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^3.*Dịch/ })).toHaveCount(0);
    await page.goto("/studio/new?fromJob=sample&version=1&step=subtitle");
    await expect(page.getByRole("radio", { name: /Không — Không gắn/ })).toBeChecked();
    await expect(page.getByRole("radio", { name: /Có — Gắn phụ đề Cổ điển/ })).toBeVisible();
    await page.getByRole("radio", { name: /Có — Gắn phụ đề Cổ điển/ }).click();
    await expect(page.getByRole("radio", { name: /Có — Gắn phụ đề Cổ điển/ })).toBeChecked();
    await check();
    await page.goto("/studio/new?fromJob=sample&version=1&step=audio");
    await expect(page.getByText(/Âm lượng âm gốc: 10%/)).toBeVisible();
    await expect(page.getByText(/Tách lời gốc bằng AI/)).toBeVisible();
    await expect(page.getByText(/Chèn nhạc nền \(tùy chọn\)/)).toHaveCount(0);
    await check();
  });
