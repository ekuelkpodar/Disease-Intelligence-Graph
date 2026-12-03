import { defineConfig, devices } from "@playwright/test";

// End-to-end tests run against the production build served with gzip (scripts/serve.mjs).
// PW_CHROMIUM_PATH: use an already-installed Chromium when the pinned @playwright/test cannot find its own
// browser revision (sandboxes without download access). Unset = Playwright's default browser, as before.
const executablePath = process.env.PW_CHROMIUM_PATH;

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  reporter: [["list"]],
  use: { baseURL: "http://localhost:4174/", trace: "retain-on-failure", ...(executablePath ? { launchOptions: { executablePath } } : {}) },
  webServer: { command: "node scripts/serve.mjs 4174", url: "http://localhost:4174/", reuseExistingServer: true },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } }, grepInvert: /@mobile/ },
    { name: "mobile", use: { ...devices["Pixel 7"], viewport: { width: 390, height: 844 } }, grep: /@mobile/ },
  ],
});
