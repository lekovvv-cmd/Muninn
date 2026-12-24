import { defineConfig } from "@playwright/test";
const slow = process.env.MUNINN_SLOW_QA === "1";
export default defineConfig({
  testDir: "tests",
  timeout: slow ? 300000 : 90000,
  expect: { timeout: slow ? 60000 : 15000 },
  use: {
    actionTimeout: slow ? 60000 : 15000,
    baseURL: process.env.MUNINN_URL || "http://127.0.0.1:8080",
    reducedMotion: "reduce",
    launchOptions: { args: ["--enable-unsafe-swiftshader"] },
  },
});
