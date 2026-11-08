import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    // Generated types carry no runtime code; coverage is about the client runtime.
    coverage: {
      include: ["src/**/*.ts"],
      exclude: ["src/generated/**", "**/*.test.*"],
      thresholds: { statements: 90, lines: 90 },
    },
  },
});
