import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    globals: true,
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    // Page tests mount lazily-loaded routes; the first import of each page compiles it.
    testTimeout: 30_000,
    // Journeys are covered end to end by Playwright; these page tests keep render logic honest.
    coverage: {
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/test/**", "src/main.tsx", "**/*.test.*"],
      thresholds: { statements: 70, lines: 70 },
    },
  },
});
