import { test, expect } from "@playwright/test";
import { defaultOptions } from "../src/lib/options.generated";

const generatedCaption = "Đàn piano có thể tự chơi nhanh đến đâu? 🎹\nCre: HTX Studio\n\n#Piano #Robot #RushE #KhamPha #LearnOnTikTok";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: async (text: string) => { document.body.dataset.testCopy = text; } },
    });
  });
});

test("Phiên web, chọn bản cũ và khôi phục sau khi tải lại", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", err => errors.push(err.message));
  const job = {
    id: "sample", status: "done", filename: "sample.mp4", current_version: 2,
    version_count: 2, config_summary: { dubbing_enabled: true, target_language: "vi" },
    created_at: "2026-12-21T11:00:00Z",
  };
  const versions = [1, 2].map(version => ({...job, version, changes: [], is_latest: version === 2, has_video: true}));
  let connected = false;
  let posts = 0;
  let enqueued = 0;
  let finish = false;
  const task = {
    task_id: "fake", job_id: "sample", version: 1, filename: "v1.vi.dubbed.mp4",
    status: "running", progress: 65, visibility:"private", message:"Đang tải bản thử",
    created_at: job.created_at,
  };
  await page.route("**/api/**", async route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const version = Number(url.searchParams.get("version")) || 2;
    const send = (json: unknown) => route.fulfill({json});
    if (path.includes("/web-session/")) {
      if(path.endsWith("/import")) {
        expect(req.postDataJSON().sessionid).toBe("test-only");
        connected = true;
      }
      return send({ connected, available:true, account_name: connected ? "default" : null });
    }
    if (path.endsWith("/sample/caption")) {
      expect(req.postDataJSON()).toMatchObject({version: 1, credit: "HTX Studio"});
      return send({caption: generatedCaption, safety: { level: "caution", warnings: [
        {code: "example", severity: "caution", label: "Lưu ý", message: "Kiểm tra lại mô tả"},
      ]}});
    }
    if (path.endsWith("/auto-publish/queue")) {
      enqueued++;
      expect(req.method()).toBe("POST");
      expect(req.postDataJSON().items[0]).toMatchObject({
        job_id: "sample", version: 1, filename: task.filename,
        caption: "Mẫu #thu", visibility: "private", ai_label: true,
        allow_comment: true, allow_duet: true, allow_stitch: true, convert_vertical: true,
      });
      return send({items: []});
    }
    if (path.endsWith("/publish-direct")) {
      posts++;
      expect(req.postDataJSON()).toMatchObject({version:1, filename:task.filename,
        title:"Mẫu #thu", visibility:"private", ai_label:true});
      return send({...task, status:"pending",progress:5});
    }
    if (path.endsWith("/direct-tasks/fake")) {
      return send(finish ? {...task,status:"done",progress:100,message:"Đã nhận bản riêng tư"} : task);
    }
    if (path.endsWith("/direct-tasks")) return send(posts ? [task] : []);
    if (req.method() !== "GET") {
      errors.push(path);
      return route.abort();
    }
    if (path.endsWith("/sample")) return send(job);
    if (path.endsWith("/config")) return send({...job,available:true,active_version:2,
      current_version:version,source_file_exists:true,versions,source_uploader:"Mark Rober",options:defaultOptions()});
    if (path.endsWith("/files")) return send({videos:[{name: "v"+version+".vi.dubbed.mp4",
      size_bytes: 9000, language:"vi"}],subtitles:[{language:"vi",files:[]}]});
    if (path.includes("/files/")) return route.fulfill({status:204});
    if (path.endsWith("/logs")) return send({entries:[],stages:[]});
    if (path.endsWith("/quality")) return send({available:false});
    if (path.endsWith("/status")) return send({connected:false});
    return send([]);
  });
  await page.goto("/admin");
  const cookie = page.locator('[name="sessionid"]');
  await expect(cookie).toHaveAttribute("type","password");
  await cookie.fill("test-only");
  await page.getByRole("button",{name:"Lưu phiên TikTok"}).click();
  await expect(cookie).toHaveValue("");
  await page.goto("/studio/jobs/sample?version=1");
  const credit = page.getByLabel("Nguồn (Cre:)");
  await expect(credit).toHaveValue("Mark Rober");
  await credit.fill("HTX Studio");
  await page.getByRole("button", {name: /AI tự viết/}).click();
  await expect(page.getByLabel("Caption và hashtag")).toHaveValue(generatedCaption);
  await expect(page.getByRole("button", {name: /1 lưu ý/})).toBeVisible();
  await page.getByRole("button", {name: "Sao chép", exact: true}).click();
  await expect(page.locator("body")).toHaveAttribute("data-test-copy", generatedCaption);
  await page.getByLabel("Caption và hashtag").fill("Mẫu #thu");
  await page.getByRole("button",{name:"Chỉ mình tôi (Test)"}).click();
  await page.getByLabel("Gắn nhãn nội dung do AI tạo").check();
  await expect(page.getByText(/Chia phần.*Hẹn giờ/i)).toHaveCount(0);
  await page.getByRole("button", {name:"Thêm vào hàng đợi tự đăng"}).click();
  await expect(page.getByRole("button", {name:"Đã thêm vào hàng đợi"})).toBeDisabled();
  expect(enqueued).toBe(1);
  expect(posts).toBe(0);
  await page.getByRole("button",{name:"Đăng ngay lên TikTok"}).click();
  await expect(page.getByRole("button",{name:/65%/})).toBeDisabled();
  // Khi lần đọc trạng thái bị gián đoạn, dùng đúng tác vụ đang chạy trong lịch sử.
  const historyUrl = "**/api/tiktok/jobs/sample/direct-tasks";
  const taskUrl = "**/api/tiktok/direct-tasks/fake";
  await page.route(historyUrl, route => route.fulfill({json: [
    {...task, task_id:"older", status:"done", progress:100, message:"Đã xong"},
    task,
  ]}));
  await page.route(taskUrl, route => route.abort());
  await page.reload();
  await expect(page.getByRole("button", {name:/65% · Đang tải bản thử/})).toBeDisabled();
  await page.unroute(historyUrl);
  await page.unroute(taskUrl);
  await page.reload();
  await expect(page.getByRole("button",{name:/65%/})).toBeDisabled();
  finish=true;
  await expect(page.getByText("Đã nhận bản riêng tư")).toBeVisible({timeout:8000});
  await page.route("**/api/tiktok/jobs/sample/direct-tasks", route => route.fulfill({
    json: [{ ...task, status: "failed", message: "Không thể gửi bài", error: "Không thể gửi bài",
      diagnostic: {stage_label: "Gửi yêu cầu đăng", error_type: "PublishError", tiktok_code: 12345} }],
  }));
  await page.reload();
  await expect(page.getByText("Gửi yêu cầu đăng", {exact: true})).toBeVisible();
  await expect(page.getByText("TikTok 12345", {exact: true})).toBeVisible();
  expect(posts).toBe(1);
  expect(errors).toEqual([]);
});

test("Nguồn theo job và phiên bản, gửi cả khi đăng ngay hoặc xếp hàng với caption trống", async ({ page }) => {
  await page.route("**/api/**", async route => {
    const req = route.request();
    const { pathname, searchParams } = new URL(req.url());
    const send = (json: unknown) => route.fulfill({ json });
    if (pathname.endsWith("/web-session/status")) return send({ connected: true, available: true });
    if (pathname.endsWith("/auto-publish/queue")) return send({ items: [] });
    if (pathname.endsWith("/publish-direct")) return send({ task_id: "fake", status: "done" });
    if (req.method() !== "GET") return route.abort();
    const id = pathname.split("/")[3];
    const job = {
      id, filename: id + ".mp4", status: "done", current_version: 2, version_count: 2,
      config_summary: { dubbing_enabled: true, target_language: "vi" }, created_at: "2026-12-21T11:00:00Z",
    };
    if (pathname === "/api/jobs/" + id) return send(job);
    if (pathname.endsWith("/config")) {
      const version = Number(searchParams.get("version"));
      return send({
        ...job, available: true, active_version: 2, current_version: version, options: defaultOptions(),
        source_uploader: id === "legacy" ? null : "Channel " + version,
        versions: [1, 2].map(v => ({ ...job, version: v, changes: [], is_latest: v === 2, has_video: true })),
      });
    }
    if (pathname.endsWith("/files")) return send({
      videos: [{ name: "clip.vi.dubbed.mp4", size_bytes: 9000, language: "vi" }], subtitles: [],
    });
    if (pathname.includes("/files/")) return route.fulfill({ status: 204 });
    if (pathname.endsWith("/logs")) return send({ entries: [], stages: [] });
    if (pathname.endsWith("/quality")) return send({ available: false });
    if (pathname.endsWith("/status")) return send({ connected: false });
    return send([]);
  });

  await page.goto("/studio/jobs/sample?version=1");
  const credit = page.getByLabel("Nguồn (Cre:)");
  await expect(credit).toHaveValue("Channel 1");
  await credit.fill("Sửa bản 1");
  await page.getByRole("button", { name: /Quay lại mới nhất/ }).click();
  await expect(credit).toHaveValue("Channel 2");
  await credit.fill("Sửa bản 2");
  // Chuyển job trong cùng trang để không vô tình reset state bằng cách tải lại.
  await page.evaluate(() => {
    history.pushState(null, "", "/studio/jobs/legacy?version=2");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(page.getByRole("heading", { name: "legacy.mp4" })).toBeVisible();
  const publish = page.getByRole("button", { name: "Đăng công khai ngay lên TikTok" });
  await expect(publish).toBeEnabled();
  await expect(credit).toHaveValue("");
  await credit.fill("Mark Rober");
  await expect(page.getByLabel("Caption và hashtag")).toHaveValue("");
  const queued = page.waitForRequest("**/api/tiktok/auto-publish/queue");
  await page.getByRole("button", { name: "Thêm vào hàng đợi tự đăng" }).click();
  expect((await queued).postDataJSON().items[0]).toMatchObject({
    job_id: "legacy", version: 2, caption: "", credit: "Mark Rober",
  });
  const direct = page.waitForRequest("**/api/tiktok/jobs/legacy/publish-direct");
  await publish.click();
  expect((await direct).postDataJSON()).toMatchObject({ version: 2, title: "", credit: "Mark Rober" });
});

test("Chế độ Chrome riêng: đăng nhập QR và mặc định Công khai", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", err => errors.push(err.message));
  const job = {
    id: "sample", status: "done", filename: "sample.mp4", current_version: 1,
    version_count: 1, config_summary: { dubbing_enabled: true, target_language: "vi" },
    created_at: "2026-12-27T04:00:00Z",
  };
  let connected = false;
  await page.route("**/api/**", async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const send = (json: unknown) => route.fulfill({ json });
    if (path.endsWith("/web-session/open-login")) {
      connected = true;
      return send({
        provider: "host_chrome", auth_mode: "host_chrome", bridge_online: true,
        available: true, connected: true, account_name: "kenh_test",
      });
    }
    if (path.endsWith("/web-session/status")) {
      return send({
        provider: "host_chrome", auth_mode: "host_chrome", bridge_online: true,
        available: true, connected, account_name: connected ? "kenh_test" : null,
      });
    }
    if (path.endsWith("/direct-tasks")) return send([]);
    if (path.endsWith("/sample")) return send(job);
    if (path.endsWith("/config")) return send({
      ...job, available: true, active_version: 1, current_version: 1,
      source_file_exists: true, versions: [{ ...job, version: 1, changes: [], is_latest: true, has_video: true }],
      options: defaultOptions(),
    });
    if (path.endsWith("/files")) return send({
      videos: [{ name: "v1.vi.dubbed.mp4", size_bytes: 9000, language: "vi" }],
      subtitles: [{ language: "vi", files: [] }],
    });
    if (path.includes("/files/")) return route.fulfill({ status: 204 });
    if (path.endsWith("/logs")) return send({ entries: [], stages: [] });
    if (path.endsWith("/quality")) return send({ available: false });
    if (path.endsWith("/status")) return send({ connected: false });
    return send([]);
  });

  await page.goto("/admin");
  await expect(page.getByText("Chrome Bridge sẵn sàng")).toBeVisible();
  await page.getByRole("button", { name: "Đăng nhập bằng Chrome riêng (Quét mã QR)" }).click();
  await expect(page.getByText("kenh_test")).toBeVisible();

  await page.goto("/studio/jobs/sample?version=1");
  await expect(page.getByRole("button", { name: "Công khai", exact: true })).toHaveAttribute(
    "aria-pressed", "true",
  );
  await expect(page.getByRole("button", { name: "Chỉ mình tôi (Test)" })).toHaveAttribute(
    "aria-pressed", "false",
  );
  expect(errors).toEqual([]);
});

test("Xếp hàng khi đang render và quản lý trên dashboard", async ({ page }) => {
  await page.setViewportSize({ width: 412, height: 915 });
  const job = {
    id: "running-job", status: "running", filename: "Thí nghiệm.mp4", current_version: 1,
    version_count: 1, config_summary: { dubbing_enabled: true, target_language: "vi" },
    created_at: "2026-12-27T04:00:00Z",
  };
  let paused = false;
  let added = false;
  let gap = 5;
  let blocked = false;
  const errors: string[] = [];
  page.on("pageerror", err => errors.push(err.message));
  await page.route("**/api/**", async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const send = (json: unknown) => route.fulfill({ json });
    if (path.includes("/auto-publish/")) {
      if (path.endsWith("/queue") && req.method() === "POST") {
        const [item] = req.postDataJSON().items;
        expect(item).toMatchObject({job_id: job.id, version: 1, visibility:"public", caption: "Phần 1"});
        expect(item.filename).toBeUndefined();
        added = true;
      }
      if (path.endsWith("/items/item1/retry")) {
        expect(req.postDataJSON()).toEqual({ caption: "Đã duyệt" });
        blocked = paused = false;
      }
      if (path.endsWith("/pause")) paused = true;
      if (path.endsWith("/resume")) paused = false;
      if (path.endsWith("/config")) {
        expect(req.method()).toBe("PATCH");
        gap = req.postDataJSON().min_gap_minutes;
      }
      return send({
        paused, config:{ buffer_ahead: 1, min_gap_minutes:gap, tail_delay_minutes:5, pause_on_high_risk:true },
        items: blocked ? [{ item_id:"item1", job_id:job.id, job_filename:job.filename,
          visibility:"public", status:"blocked_safety", state:"blocked_safety", job_status:"done",
          caption:generatedCaption, error:"Cần duyệt", safety:{warnings:[{message:"Kiểm tra hashtag"}]}
        }] : added ? [{item_id:"item1", job_id:job.id, job_filename:job.filename,
          visibility:"public", status:"pending", state:"waiting_render", job_status:job.status,
          wait_reason:"Chờ render xong", version:1}] : [],
      });
    }
    if (req.method() !== "GET") {
      errors.push(path);
      return route.abort();
    }
    if (path.endsWith("/running-job")) return send(job);
    if (path.endsWith("/config")) return send({
      ...job, available: true, active_version: 1, source_file_exists:true,
      versions:[{...job,version:1,changes:[],is_latest:true,has_video:false}],options:defaultOptions()
    });
    if (path.endsWith("/logs")) return send({entries:[],stages:[]});
    if (path.endsWith("/status")) return send({connected:false});
    return send([]);
  });
  await page.goto("/studio/jobs/running-job");
  await page.getByLabel("Caption và hashtag").fill("Phần 1");
  await page.getByRole("button",{name:"Thêm vào hàng đợi tự đăng"}).click();
  await page.getByRole("link",{name:"Xem hàng đợi"}).click();
  const card = page.locator("#auto-publish");
  await expect(card.getByText("Chờ render xong")).toBeVisible();
  await expect(card.getByRole("button",{name:"Chép caption"})).toHaveCount(0);
  await card.getByRole("button",{name:"Tạm dừng tự đăng",exact:true}).click();
  await expect(card.getByText(/Đang tạm dừng/)).toBeVisible();
  await card.getByLabel("Cách nhau tối thiểu (phút)").fill("8");
  await card.getByRole("button",{name:"Lưu cài đặt"}).click();
  await expect.poll(() => gap).toBe(8);
  await card.getByRole("button",{name:"Tiếp tục tự đăng"}).click();
  await expect(card.getByText(/Đang hoạt động/)).toBeVisible();
  expect(await card.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  blocked = paused = true;
  await page.reload();
  await expect(card.getByText("Kiểm tra hashtag")).toBeVisible();
  const copy = card.getByRole("button",{name:"Chép caption",exact:true});
  await expect(copy).toHaveCount(2);
  await copy.first().click();
  await expect(page.locator("body")).toHaveAttribute("data-test-copy", generatedCaption);
  const editor = card.getByLabel("Sửa mô tả clip 1");
  const edited = "  Bản đang sửa\nCre: Kênh mới\n\n#Robot  ";
  await editor.fill(edited);
  await copy.last().click();
  await expect(page.locator("body")).toHaveAttribute("data-test-copy", edited);
  await editor.fill("Đã duyệt");
  await card.getByRole("button",{name:"Lưu caption & đăng tiếp"}).click();
  await expect(card.getByText(/Đang hoạt động/)).toBeVisible();
  expect(errors).toEqual([]);
});
