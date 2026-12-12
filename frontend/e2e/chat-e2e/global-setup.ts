import { execSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

// Resets all chat data and re-seeds the deterministic fixtures before the run.
export default async function globalSetup() {
  if (process.env.CHAT_E2E_SKIP_SEED) return;
  const bench = process.env.CHAT_E2E_BENCH_DIR || path.join(os.homedir(), 'frappe/benches/chate2e-main');
  const site = process.env.CHAT_E2E_SITE || 'harness.localhost';
  for (const fn of ['reset', 'seed']) {
    execSync(`bench --site ${site} execute huf.testing.chat_e2e.seed.${fn}`, {
      cwd: bench,
      stdio: 'inherit',
      timeout: 300_000,
    });
  }
}
