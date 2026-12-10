import { defineConfig, devices } from "@playwright/test";

export function createConfig(useMocks = false) {
  if (useMocks && process.env.CI) {
    throw new Error("CI must test the real Docker stack; frontend mocks are for local checks only.");
  }
  const baseURL = process.env.E2E_BASE_URL ??
    (useMocks ? "http://127.0.0.1:4173" : "http://localhost:5173");

  return defineConfig({
    testDir: "./tests",
    timeout: 420_000,
    expect: { timeout: 15_000 },
    forbidOnly: Boolean(process.env.CI),
    workers: 1,
    retries: process.env.CI ? 1 : 0,
    metadata: { mode: useMocks ? "frontend-mocks" : "docker-stack" },
    reporter: [
      ["html", { open: "never" }],
      ["list"],
      ["json", { outputFile: "test-results/results.json" }],
    ],
    use: {
      baseURL,
      actionTimeout: 15_000,
      trace: "retain-on-failure",
      screenshot: "only-on-failure",
    },
    projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
    webServer: useMocks ? {
      command: `npm --prefix ../frontend run dev -- --host 127.0.0.1 --port ${new URL(baseURL).port} --strictPort`,
      url: baseURL,
      env: { VITE_USE_MOCKS: "true" },
      reuseExistingServer: false,
      timeout: 120_000,
    } : undefined,
  });
}

export default createConfig();
