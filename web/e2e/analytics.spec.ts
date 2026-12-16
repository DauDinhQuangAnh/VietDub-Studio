import { test, expect } from "@playwright/test";
import type { Entry } from "../src/features/analytics/metrics";

for (const width of [412, 1440]) {
  test("analytics at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 915 });
    let rows: Entry[] = [];
    const job = {
      id: "sample",
      filename: "Máy quay thử nghiệm.mp4",
      current_version: 4,
      status: "done",
    };
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/jobs") return route.fulfill({ json: [job] });
      if (path === "/api/jobs/sample/config")
        return route.fulfill({
          json: {
            versions: [
              { version: 2, has_video: true },
              { version: 4, has_video: true },
            ],
          },
        });
      if (path === "/api/analytics" && route.request().method() === "PUT") {
        const payload = route.request().postDataJSON();
        const entry = {
          ...payload,
          title: payload.data.kind === "channel" ? "Kênh TikTok" : job.filename,
          revision: crypto.randomUUID(),
        };
        rows = [entry, ...rows.filter((r) => r.revision !== payload.revision)];
        return route.fulfill({ json: entry });
      }
      if (path === "/api/analytics") return route.fulfill({ json: rows });
      if (
        path.startsWith("/api/analytics/") &&
        route.request().method() === "DELETE"
      ) {
        rows = rows.filter((r) => !path.endsWith(r.revision));
        return route.fulfill({ json: { deleted: true } });
      }
      return route.fulfill({ json: {} });
    });
    await page.goto("/analytics");
    const dialog = page.getByRole("dialog");
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    for (const [day, count] of [
      ["2025-10-12", "2010"],
      ["2025-10-13", "2150"],
    ]) {
      await button("Cập nhật follower").click();
      await dialog.getByLabel("Ngày ghi nhận").fill(day);
      await dialog.getByLabel("Tổng follower trên kênh").fill(count);
      await button("Lưu số liệu").click();
      await expect(dialog).toHaveCount(0);
    }
    await expect(page.getByText("+140 từ 12/10/2025")).toBeVisible();
    await button("+ Nhập video").click();
    await dialog.getByLabel("Kênh hoặc video").selectOption("sample");
    await expect(dialog.getByLabel("Phiên bản")).toHaveValue("4");
    await dialog.getByLabel("Lượt xem").fill("1000");
    await dialog.getByLabel("Follow từ video").fill("26");
    await button("+ Thêm sản phẩm").click();
    await dialog.getByLabel("Tên sản phẩm").fill("Cáp sạc");
    await dialog.getByLabel("Số đơn").fill("3");
    await dialog.getByLabel("Hoa hồng").fill("75000");
    await expect(
      dialog.evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
    ).resolves.toBe(true);
    await button("Lưu số liệu").click();
    await expect(page.getByText("26 / 1.000 lượt xem")).toBeVisible();
    await page.reload();
    await button("Cập nhật").click();
    await expect(dialog.getByLabel("Lượt xem")).toHaveValue("1000");
    await dialog.getByLabel("Số đơn").fill("4");
    await dialog.getByRole("button", { name: "Cập nhật", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await button("Sản phẩm").click();
    await expect(page.locator("article")).toContainText("Cáp sạc");
    await expect(page.locator("article")).toContainText("75.000 ₫");
    await expect(page.locator("article dd").nth(1)).toHaveText("4");
    await button("Lịch sử").click();
    await expect(page.locator("article")).toHaveCount(3);
    page.once("dialog", async (d) => d.accept());
    await page
      .locator("article")
      .filter({ hasText: job.filename })
      .getByText("Xóa")
      .click();
    await expect(page.locator("article")).toHaveCount(2);
    await expect(
      page.evaluate(() => document.documentElement.scrollWidth),
    ).resolves.toBeLessThanOrEqual(width);
  });
}
