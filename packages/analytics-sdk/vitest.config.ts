import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    coverage: { include: ["src/**/*.ts"], exclude: ["**/*.test.*"], thresholds: { statements: 75, lines: 75 } },
  },
});
