import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  timeout: 45000,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:4179",
    channel: process.platform === "win32" ? "chrome" : undefined,
  },
  webServer: {
    command: "npm run preview -- --port 4179 --host 127.0.0.1 --strictPort",
    url: "http://127.0.0.1:4179",
  },
});
