// @ts-check
// R3-20: local end-to-end + accessibility checks. NOT run by vitest (vite.config.js test.include is src/** only) and
// NOT part of CI. See e2e/README.md. Uses its own ports (backend 8011, vite 5183) and a throw-away database.
import { defineConfig, devices } from "@playwright/test";
import { fileURLToPath } from "node:url";

const WEB = process.env.E2E_BASE_URL || "http://127.0.0.1:5183";

export default defineConfig({
  testDir: fileURLToPath(new URL(".", import.meta.url)),
  testMatch: /.*\.(e2e|spec)\.js$/,
  outputDir: fileURLToPath(new URL("../test-results/e2e", import.meta.url)),
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: { baseURL: WEB, trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // No webServer: you start the backend and vite yourself (README), so this never touches the :8001 / :5173 dev servers.
});
