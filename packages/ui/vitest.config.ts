import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    globals: true,
    environment: "jsdom",
    coverage: { include: ["src/**/*.{ts,tsx}"], exclude: ["**/*.test.*"], thresholds: { statements: 90, lines: 90 } },
  },
});
