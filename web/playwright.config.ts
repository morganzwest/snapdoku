import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  // The first test in each worker downloads 21 MB, all of them at once.
  timeout: 120_000,
  expect: { timeout: 60_000 },
  fullyParallel: true,
  workers: process.env.CI ? 2 : 4,
  retries: process.env.CI ? 1 : 0, // the CDN is outside our control
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  webServer: {
    command: "npx vite preview --port 4173 --strictPort",
    url: "http://localhost:4173/Sudoku-Solver/",
    reuseExistingServer: !process.env.CI,
  },
});
