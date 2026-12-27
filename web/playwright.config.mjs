import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  outputDir: "../.cache/browser-results",
  timeout: 90000,
  workers: 1,
  expect: { timeout: 10000 },
  use: {
    baseURL: "http://127.0.0.1:8010",
    ...(process.env.TWIGGY_WEBKIT === "1"
      ? { browserName: "webkit" }
      : { channel: process.env.PLAYWRIGHT_CHANNEL || "msedge" }),
    headless: true,
  },
});
