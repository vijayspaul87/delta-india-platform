import { defineConfig, devices } from "@playwright/test";
// e2e against the REAL API + Risk/Execution/Reconciliation agents (fake exchange), started by
// api/tests/e2e_server.py on a throwaway database. Needs DELTA_TEST_PG_DSN and
// DELTA_TEST_REDIS_URL, and a built app (npm run build).
const PORT = Number(process.env.E2E_PORT ?? 8765);
export default defineConfig({
    testDir: "e2e",
    timeout: 60_000,
    expect: { timeout: 10_000 },
    workers: 1, // one server and database: tests run one after another
    fullyParallel: false,
    forbidOnly: !!process.env.CI,
    reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
    use: {
        baseURL: `http://localhost:${PORT}`,
        trace: "off",
        screenshot: "only-on-failure",
    },
    projects: [
        { name: "desktop", use: { ...devices["Desktop Chrome"] }, testIgnore: /mobile/ },
        { name: "android", use: { ...devices["Pixel 7"] }, testMatch: /mobile/ },
        // WebKit is not installed in CI/cloud: iPhone viewport + UA on Chromium. The real iPhone
        // check is manual (docs/phase5-acceptance.md).
        { name: "iphone", use: { ...devices["iPhone 14"], browserName: "chromium" }, testMatch: /mobile/ },
    ],
    webServer: {
        command: "uv run python -m api.tests.e2e_server",
        cwd: "..",
        url: `http://localhost:${PORT}/health`,
        timeout: 120_000,
        reuseExistingServer: !process.env.CI,
        env: { E2E_PORT: String(PORT) },
        stdout: "pipe",
    },
});
