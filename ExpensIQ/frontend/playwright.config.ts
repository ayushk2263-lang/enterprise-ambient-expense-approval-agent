import { defineConfig, devices } from "@playwright/test";

import { existsSync } from "node:fs";

const backendUrl = "http://127.0.0.1:8000";
const frontendUrl = "http://127.0.0.1:5173";

const chromiumExecutable =
  process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH ||
  (existsSync(
    "/workspace/homes/1dd692fa359ed5bdd83b6770/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome",
  )
    ? "/workspace/homes/1dd692fa359ed5bdd83b6770/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome"
    : undefined);

// The font/DBUS settings below are only valid in the restricted container used
// for this repository's E2E runs. Playwright's bundled browser is used when the
// cached executable is unavailable, and the environment overrides are applied
// only when their paths exist.
const containerEnv = {
  LD_LIBRARY_PATH: "/tmp/chrome-libs/usr/lib/x86_64-linux-gnu",
  FONTCONFIG_FILE: "/tmp/minfonts.conf",
  DBUS_SYSTEM_BUS_ADDRESS: "unix:path=/tmp/dbus-run/system_bus_socket",
};
const launchEnv = Object.fromEntries(
  Object.entries(containerEnv).filter(([, value]) =>
    value.startsWith("unix:") || existsSync(value),
  ),
);

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  retries: 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: frontendUrl,
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    launchOptions: {
      executablePath: chromiumExecutable,
      args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
      env: {
        ...process.env,
        ...launchEnv,
      },
    },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "bash -lc 'cd ../backend && .venv/bin/python e2e_server.py'",
      url: `${backendUrl}/api/v1/health`,
      timeout: 180_000,
      reuseExistingServer: false,
      env: { EXPENSIQ_E2E_PORT: "8000" },
    },
    {
      command: "npm run dev",
      url: frontendUrl,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        VITE_PROXY_TARGET: backendUrl,
        VITE_API_BASE_URL: "/api/v1",
      },
    },
  ],
});
