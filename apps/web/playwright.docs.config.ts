import { defineConfig, devices } from "@playwright/test";

/**
 * Captures the screenshots used by docs/manual (`make docs-screenshots`). Separate from the
 * journeys so it never slows them; it reuses their sign-in states (`e2e/.auth`), so run a journey
 * (or `make e2e`) first. Synthetic data only.
 */
export default defineConfig({
  testDir: "./e2e-docs",
  timeout: 90_000,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8000",
    locale: "en-IN",
    timezoneId: "Asia/Kolkata",
    viewport: { width: 1280, height: 800 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } }],
});
