import { defineConfig, devices } from '@playwright/test';

// Decision Runtime E2E. Runs against a LIVE Frappe site (no network mocks).
//   HUF_E2E_BASE_URL   site origin + /huf/ (default http://127.0.0.1:8000/huf/)
//   HUF_E2E_USER/PASS  desk user with Huf Manager role (default Administrator)
//   HUF_E2E_PHASE      "s0" tolerates stub pages and HTTP 501; "full" (default) does not
//   HUF_E2E_QA_DIR     evidence output dir (screenshots, traces, json report)
const baseURL = process.env.HUF_E2E_BASE_URL || 'http://127.0.0.1:8000/huf/';
const qaDir = process.env.HUF_E2E_QA_DIR || 'e2e-decision-results';

export default defineConfig({
  testDir: '.',
  testMatch: /\.(setup|spec)\.ts$/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90000,
  outputDir: `${qaDir}/artifacts`,
  reporter: [['list'], ['json', { outputFile: `${qaDir}/report.json` }]],
  use: {
    baseURL,
    headless: true,
    screenshot: 'on',
    trace: 'retain-on-failure',
    ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
  },
  projects: [
    { name: 'setup', testMatch: /auth\.setup\.ts/ },
    {
      name: 'desktop-light',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 }, storageState: '.auth/decision-user.json' },
      dependencies: ['setup'],
    },
  ],
});
