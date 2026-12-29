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
      tts_engine: "zerotts",
      tts_voice: "local:tien-dat",
      tts_fallback: false,
      config_summary: {
        execution_mode: "GPU_LOCAL",
        dubbing_enabled: true,
        target_language: "vi",
        voice: "local:tien-dat",
      },
      current_version: 4,
      version_count: 4,
      filename: "a".repeat(155) + ".mp4",
      created_at: "2026-12-15T05:00:00Z",
    };
    const allJobs = [
      job,
      ...Array.from({ length: 11 }, (_, idx) => ({
        ...job,
        id: `old-${idx + 1}`,
        filename: `Dự án cũ #${idx + 1}.mp4`,
        created_at: `2026-12-14T0${Math.min(9, idx)}:00:00Z`,
      })),
    ];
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
          {
            id: "local:tien-dat",
            label: "Tiến Đạt · ZeroTTS (Offline, nam miền Bắc)",
            style: "ZeroTTS offline trên GPU · nam miền Bắc, rõ chữ",
            recommended: true,
          },
          {
            id: "local:thai-son",
            label: "Thái Sơn · VieNeu v3 Turbo (Offline, nam miền Bắc)",
            style: "VieNeu v3 Turbo offline · nhanh, đều nhịp",
            recommended: false,
          },
        ] });
      }
      if (path.endsWith("/voice-sample")) {
        const body = route.request().postDataJSON();
        expect(body.engine).toBe("auto");
        expect(body.pitch_hz).toBe(0);
        const engine = body.voice === "local:thai-son" ? "vieneu" : "zerotts";
        return route.fulfill({
          contentType: "audio/mpeg",
          headers: { "X-TTS-Engine": engine },
          body: "mock",
        });
      }
      if (route.request().method() !== "GET") {
        errors.push("Unexpected write");
        return route.abort();
      }
      if (path.includes("/files/")) return route.fulfill({ status: 204 });
      if (path.endsWith("/auto-publish/queue")) {
        return route.fulfill({
          json: {
            paused: false,
            can_manage: false,
            config: {
              buffer_ahead: 1,
              min_gap_minutes: 5,
              tail_delay_minutes: 5,
              pause_on_high_risk: true,
            },
            items: [
              {
                item_id: "q1",
                job_id: "sample",
                job_filename: "Clip hàng đợi từ xa.mp4",
                job_status: "done",
                version: 4,
                caption: "Caption thử từ xa #KhoaHoc",
                visibility: "public",
                status: "pending",
                state: "waiting_buffer",
                wait_reason: "Chờ clip #2 render xong",
              },
            ],
          },
        });
      }
      if (path === "/api/jobs/page") {
        const reqPage = Number(url.searchParams.get("page")) || 1;
        const pageSize = Number(url.searchParams.get("page_size")) || 10;
        expect(pageSize).toBe(10);
        const start = (reqPage - 1) * pageSize;
        return route.fulfill({
          json: {
            items: allJobs.slice(start, start + pageSize),
            page: reqPage,
            page_size: pageSize,
            total: allJobs.length,
            total_pages: Math.ceil(allJobs.length / pageSize),
            counts: { all: allJobs.length, active: 0, done: allJobs.length, failed: 0 },
          },
        });
      }
      const data =
        path === "/api/jobs"
          ? allJobs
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
    await expect(page.getByText("Dịch & lồng tiếng video chỉ trong 1 bước")).toHaveCount(0);
    await expect(page.getByText("Hàng loạt (Xây kênh)")).toHaveCount(0);
    // Hàng đợi tự động đăng TikTok hiển thị ở chế độ Chỉ xem từ xa trên mọi thiết bị.
    const remoteQueue = page.locator("#auto-publish");
    await expect(remoteQueue.getByText("Hàng đợi tự động đăng TikTok")).toBeVisible();
    await expect(remoteQueue.getByText("Chỉ xem từ xa")).toBeVisible();
    await expect(remoteQueue.getByText("Clip hàng đợi từ xa.mp4")).toBeVisible();
    await expect(remoteQueue.getByRole("button", { name: "Chép caption" })).toBeVisible();
    await expect(remoteQueue.getByRole("button", { name: "Tạm dừng tự đăng" })).toHaveCount(0);
    await expect(remoteQueue.getByRole("button", { name: "Gỡ khỏi hàng" })).toHaveCount(0);
    await expect(page.getByTitle(job.filename).first()).toBeVisible();
    await expect(page.getByText(/Đã dùng ZeroTTS \(Offline\) · local:tien-dat/).first()).toBeVisible();
    await expect(page.getByText(/Đám mây/)).toHaveCount(0);
    // Trang 1 chỉ tải đúng 10 dự án mới nhất; trên màn hình rộng hiển thị 2 dự án / dòng.
    const cards = page.locator("main article");
    await expect(cards).toHaveCount(10);
    await expect(page.getByTitle("Dự án cũ #10.mp4")).toHaveCount(0);
    const [box0, box1] = await Promise.all([cards.nth(0).boundingBox(), cards.nth(1).boundingBox()]);
    expect(box0 && box1).toBeTruthy();
    if (width >= 768) {
      expect(Math.abs(box0!.y - box1!.y)).toBeLessThanOrEqual(4);
      expect(box1!.x).toBeGreaterThan(box0!.x + box0!.width - 1);
    } else {
      expect(box1!.y).toBeGreaterThan(box0!.y + box0!.height - 1);
    }
    await check();
    // Chuyển sang trang 2 tải nốt 2 dự án cũ hơn.
    const pager = page.getByRole("navigation", { name: "Phân trang dự án" });
    await pager.getByRole("button", { name: "2", exact: true }).click();
    await expect(cards).toHaveCount(2);
    await expect(page.getByTitle("Dự án cũ #10.mp4")).toBeVisible();
    await expect(page.getByTitle("Dự án cũ #11.mp4")).toBeVisible();
    await pager.getByRole("button", { name: "← Trước" }).click();
    await expect(cards).toHaveCount(10);
    await check();

    // Trang Cài đặt → Toàn bộ tác vụ cũng phân trang 10 tác vụ / trang, 2 tác vụ / dòng.
    await page.goto("/admin");
    const adminSection = page.locator("section", { hasText: "Toàn bộ tác vụ (12)" });
    const adminCards = adminSection.locator('a[href^="/studio/jobs/"]');
    await expect(adminCards).toHaveCount(10);
    const [ab0, ab1] = await Promise.all([
      adminCards.nth(0).boundingBox(),
      adminCards.nth(1).boundingBox(),
    ]);
    expect(ab0 && ab1).toBeTruthy();
    if (width >= 768) {
      expect(Math.abs(ab0!.y - ab1!.y)).toBeLessThanOrEqual(4);
      expect(ab1!.x).toBeGreaterThan(ab0!.x + ab0!.width - 1);
    } else {
      expect(ab1!.y).toBeGreaterThan(ab0!.y + ab0!.height - 1);
    }
    const adminPager = page.getByRole("navigation", { name: "Phân trang toàn bộ tác vụ" });
    await adminPager.getByRole("button", { name: "2", exact: true }).click();
    await expect(adminCards).toHaveCount(2);
    await expect(adminSection.getByTitle("Dự án cũ #11.mp4")).toBeVisible();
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
    await expect(page.getByText("Giọng đọc offline trên máy")).toBeVisible();
    await expect(page.getByText(/HTX 250 Hz Clear|Cao độ mục tiêu/)).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Thử giọng dự phòng|Thử Gemini/ })).toHaveCount(0);
    await expect(page.getByRole("checkbox", { name: /Ưu tiên chất lượng giọng/ })).toHaveCount(0);
    await page.getByRole("button", { name: /Nghe thử giọng này/ }).click();
    await expect(page.getByText("Đang nghe ZeroTTS (Offline)")).toBeVisible();
    await check();
    await page.getByRole("button", { name: /Thái Sơn/ }).click();
    await expect(page.locator("main audio")).toHaveCount(0);
    await page.getByRole("button", { name: /Nghe thử giọng này/ }).click();
    await expect(page.getByText("Đang nghe VieNeu v3 Turbo (Offline)")).toBeVisible();
    await check();
    await expect(page.getByRole("slider")).toHaveCount(1);
    const rate = page.getByRole("slider").first();
    await expect(rate).toHaveValue("5");
    await rate.press("ArrowLeft");
    await expect(rate).toHaveValue("4");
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
