import { defineConfig, devices } from '@playwright/test'

// End-to-end tests run against a real backend and frontend (see docs/setup.md):
//   backend on :8000 with ALLOWED_REPO_ROOTS covering the fixture repo, `npm run dev` on :5173.
export default defineConfig({
  testDir: 'e2e',
  testMatch: '*.spec.ts',
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})