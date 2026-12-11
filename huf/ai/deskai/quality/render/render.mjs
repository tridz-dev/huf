// Usage: node render.mjs <base-url> <route> <out-dir> <storage-state.json>
// Renders the route at 1440 and 390 wide and prints JSON: {shots: [{width, path}], console: [], http_errors: []}.
import path from 'node:path';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

// Resolve playwright from the app's frontend install when it is not a sibling package.
async function loadChromium() {
  try {
    return (await import('playwright')).chromium;
  } catch {
    const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../../frontend/package.json');
    return createRequire(root)('playwright').chromium;
  }
}
const chromium = await loadChromium();

// HUF_RENDER_CHROME wins; else Playwright's own browser; else a system Chrome when one is installed.
function chromePath() {
  if (process.env.HUF_RENDER_CHROME) return process.env.HUF_RENDER_CHROME;
  try {
    if (fs.existsSync(chromium.executablePath())) return undefined;
  } catch {}
  return ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find((p) => fs.existsSync(p));
}

const [baseUrl, route, outDir, storageState] = process.argv.slice(2);
fs.mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch({ executablePath: chromePath() });
const result = { shots: [], console: [], http_errors: [], overflow: [] };
try {
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    const context = await browser.newContext({ viewport: { width, height }, storageState: storageState || undefined });
    const page = await context.newPage();
    page.on('console', (m) => m.type() === 'error' && result.console.push({ width, text: m.text() }));
    page.on('response', (r) => r.status() >= 400 && result.http_errors.push({ width, status: r.status(), url: r.url() }));
    await page.goto(new URL(route, baseUrl).toString(), { waitUntil: 'networkidle' });
    if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)) result.overflow.push({ width });
    const file = path.join(outDir, `shot-${width}.png`);
    await page.screenshot({ path: file, fullPage: true });
    result.shots.push({ width, path: file });
    await context.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
