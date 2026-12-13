import fs from 'node:fs';
import { defineConfig, devices } from '@playwright/test';

// Use system Chrome when Playwright's bundled browsers are not installed (this host).
const CHANNEL = process.env.PW_CHANNEL ?? (fs.existsSync('/usr/bin/google-chrome') ? 'chrome' : undefined);

// Chat E2E harness: runs against a REAL Frappe site (seeded + mock LLM), no
// network mocking. Distinct from the offline suite in ../../playwright.config.ts.
//   PW_BASE_URL   site origin (default http://harness.localhost:8590)
//   PW_CHANNEL    e.g. "chrome" to use system Chrome
//   CHAT_E2E_SKIP_SEED=1  skip the reset+seed global setup
//   CHAT_E2E_BENCH_DIR    bench dir (default ~/frappe/benches/chate2e-main)
//   CHAT_E2E_SITE         site name (default harness.localhost)
export default defineConfig({
  testDir: '.',
  testMatch: /.*\.spec\.ts$/,
  globalSetup: './global-setup.ts',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: process.env.PW_BASE_URL || 'http://harness.localhost:8590',
    headless: true,
    ...(CHANNEL ? { channel: CHANNEL } : {}),
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  outputDir: '../../test-results-chat-e2e',
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
});
