/* Diagnostic, not shipped: does the full Desk reload-loop, and does the Huf bundle matter?
 *   HARNESS_MODULES=/path/to/frontend VR_WEB=8110 VR_SITE=dt1.localhost VR_ASSETS=<sites/assets> node desk-load-probe.mjs
 * Loads /desk in headless Chrome for each combination of {assets served by the proxy or not} x {Huf bundle
 * allowed or aborted} and reports main-frame navigations, failed requests and 404s per run.
 */
import { createRequire } from 'node:module';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(`${process.env.HARNESS_MODULES || path.join(here, '..')}/`);
const { chromium } = require('playwright-core');
const BENCH = Number(process.env.VR_WEB || 8110);
const SITE = process.env.VR_SITE || 'dt1.localhost';
const ASSETS = process.env.VR_ASSETS;
const PWD = process.env.VR_PWD || 'admin';
const MIME = { '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.woff2': 'font/woff2' };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function proxy(serveAssets) {
  const s = http.createServer((req, res) => {
    if (serveAssets && req.url.startsWith('/assets/')) {
      const f = path.join(ASSETS, decodeURIComponent(req.url.slice(8).split('?')[0]));
      if (f.startsWith(ASSETS) && fs.existsSync(f) && fs.statSync(f).isFile()) {
        res.writeHead(200, { 'content-type': MIME[path.extname(f)] || 'application/octet-stream' });
        return fs.createReadStream(f).pipe(res);
      }
    }
    const up = http.request({ host: '127.0.0.1', port: BENCH, method: req.method, path: req.url, headers: { ...req.headers, host: SITE } }, (r) => {
      res.writeHead(r.statusCode, r.headers);
      r.pipe(res);
    });
    up.on('error', () => { res.statusCode = 502; res.end(); });
    req.pipe(up);
  });
  return new Promise((ok) => s.listen(0, '127.0.0.1', () => ok(s)));
}

async function run(serveAssets, blockHuf, browser) {
  const srv = await proxy(serveAssets);
  const base = `http://127.0.0.1:${srv.address().port}`;
  const ctx = await browser.newContext();
  const login = await ctx.request.post(`${base}/api/method/login`, { form: { usr: process.env.VR_USER || 'Administrator', pwd: PWD } });
  const page = await ctx.newPage();
  const navs = [], bad = [], consoleErrors = [];
  page.on('framenavigated', (f) => { if (f === page.mainFrame()) navs.push(f.url().replace(base, '')); });
  page.on('response', (r) => { if (r.status() >= 400) bad.push(`${r.status()} ${r.url().replace(base, '').slice(0, 90)}`); });
  page.on('requestfailed', (r) => bad.push(`FAILED ${r.url().replace(base, '').slice(0, 90)}`));
  page.on('pageerror', (e) => consoleErrors.push(String(e).slice(0, 120)));
  if (blockHuf) await page.route('**/huf_deskai.bundle.*', (r) => r.abort());
  await page.goto(`${base}/desk`, { waitUntil: 'domcontentloaded' }).catch(() => {});
  await sleep(25000);
  const out = { serveAssets, blockHuf, login: login.status(), navigations: navs.length, navs: navs.slice(0, 8), bad: [...new Set(bad)].slice(0, 12), pageerrors: consoleErrors.slice(0, 5), hasLauncher: await page.locator('.huf-deskai-launcher').count().catch(() => -1) };
  await ctx.close();
  srv.close();
  return out;
}

const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
for (const serve of [false, true]) for (const block of [false, true]) {
  if (serve && !ASSETS) continue;
  console.log(JSON.stringify(await run(serve, block, browser)));
}
await browser.close();
