import { fileURLToPath, URL } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/**
 * Unit/component test configuration.
 *
 * Kept separate from `vite.config.ts` so the application build configuration is
 * untouched. Aliases must match the app's `@` -> `src` mapping.
 */
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    exclude: ["e2e/**", "node_modules/**", "dist/**"],
    restoreMocks: true,
    clearMocks: true,
    env: {
      VITE_API_BASE_URL: "/api/v1",
      VITE_APP_NAME: "ExpensIQ",
    },
  },
});
