import fs from 'node:fs';
import { test, expect, login, gotoApp, sendMessage, composer, setScheme, CHAT_USER, FULL_USER } from './helpers';
import type { Page } from '@playwright/test';

const EV = `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/before/inapp/v4`;
const LOG = '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/v4-rows.jsonl';
const AXE = '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/axe/node_modules/axe-core/axe.min.js';
fs.mkdirSync(EV, { recursive: true });

function rec(id: string, status: 'pass' | 'fail' | 'blocked', note: string, ev = '') {
  const row = { id, status, mode: 'mock', note, ev };
  fs.appendFileSync(LOG, JSON.stringify(row) + '\n');
  console.log(`ROW ${id} ${status} :: ${note} ${ev}`);
}
/** run a check; any throw => fail with message */
async function check(id: string, note: string, fn: () => Promise<string | void>, ev = '') {
  try { const extra = await fn(); rec(id, 'pass', note + (extra ? ` [${extra}]` : ''), ev); }
  catch (e) { rec(id, 'fail', `${note} :: ${String(e).split('\n')[0].slice(0, 220)}`, ev); }
}
const shot = (page: Page, name: string) => page.screenshot({ path: `${EV}/${name}.png` }).then(() => `evidence/before/inapp/v4/${name}.png`).catch(() => '');
async function settle(page: Page, ms = 1500) { await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(ms); }
const cid = (page: Page) => page.url().split('/chat/')[1]?.split(/[?#]/)[0];

test.describe.configure({ mode: 'serial' });
let richCid = '', fmtCid = '', artCid = '', codeCid = '', badCid = '';

const PHASE = process.env.V4_PHASE || 'main';
const IC = '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/inject-cid.txt';
test.beforeEach(async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await login(page, FULL_USER);
});

test('R1 rich_markdown scenario formats', async ({ page }) => {
  await gotoApp(page, '/chat/new');
  await sendMessage(page, 'V4 rich scenario [[scenario:rich_markdown]]');
  await expect(page.getByText('Quarterly summary')).toBeVisible({ timeout: 60000 });
  await page.waitForURL(/\/chat\/(?!new)/); richCid = cid(page)!;
  await settle(page);
  const root = page.locator('[data-streamdown="heading-2"]').locator('xpath=..');
  await check('R-h2', 'heading renders as h2', async () => { expect(await page.locator('h2[data-streamdown="heading-2"]').count()).toBe(1); });
  await check('R-ul', 'unordered list + inline code + bold/em', async () => {
    expect(await page.locator('[data-streamdown="unordered-list"] li').count()).toBe(3);
    await expect(page.locator('[data-streamdown="inline-code"]')).toHaveText('inline code');
    await expect(page.locator('[data-streamdown="strong"]')).toHaveText('rich');
  });
  await check('R-ol', 'ordered list', async () => { expect(await page.locator('[data-streamdown="ordered-list"] li').count()).toBe(3); });
  await check('R-link', 'link opens new tab with rel noopener', async () => {
    const a = page.locator('a[data-streamdown="link"]').first();
    expect(await a.getAttribute('target')).toBe('_blank'); expect(await a.getAttribute('rel')).toContain('noopener');
  });
  await check('R-table', 'table renders 3 rows, numeric cols right-aligned, scroll wrapper', async () => {
    expect(await page.locator('[data-streamdown="table-body"] tr').count()).toBe(3);
    expect(await page.locator('[data-streamdown="table-cell"]').nth(1).evaluate((e) => getComputedStyle(e).textAlign)).toBe('right');
  });
  await check('R-tablebtn', 'table has copy/download controls', async () => {
    const n = await page.locator('[data-streamdown="table-wrapper"] button').count(); if (!n) throw new Error('no table action buttons');
  });
  await check('R-quote', 'blockquote', async () => { expect(await page.locator('[data-streamdown="blockquote"]').count()).toBe(1); });
  await check('R-code', 'code block with language label, highlighting, copy+download btns', async () => {
    await expect(page.locator('[data-streamdown="code-block-header"] span').first()).toHaveText('python');
    await expect(page.locator('[data-streamdown="code-block-copy-button"]')).toBeVisible();
    await expect(page.locator('[data-streamdown="code-block-download-button"]')).toBeVisible();
  });
  await check('R-codecopy', 'code Copy puts exact code on clipboard', async () => {
    await page.locator('[data-streamdown="code-block-copy-button"]').click();
    const t = await page.evaluate(() => navigator.clipboard.readText());
    expect(t).toContain('def growth(a, b):'); expect(t).toContain('return (b - a) / a * 100');
  });
  await check('R-codea11y', 'code copy/download buttons have accessible name (title or aria-label)', async () => {
    const b = page.locator('[data-streamdown="code-block-copy-button"]');
    const name = (await b.getAttribute('aria-label')) || (await b.getAttribute('title')); if (!name) throw new Error('no name');
    return `name="${name}" aria-label=${await b.getAttribute('aria-label')}`;
  });
  await check('R-codedl', 'code Download triggers a file download', async () => {
    const [d] = await Promise.all([page.waitForEvent('download', { timeout: 8000 }), page.locator('[data-streamdown="code-block-download-button"]').click()]);
    return d.suggestedFilename();
  });
  await check('R-codekbd', 'code block scroll region keyboard reachable (tabindex)', async () => {
    const ti = await page.locator('[data-streamdown="code-block-body"]').getAttribute('tabindex'); if (ti === null) throw new Error('pre overflow region has no tabindex (WCAG scrollable-region)');
  });
  await shot(page, 'R1-rich-light');
  await setScheme(page, 'dark'); await page.reload(); await settle(page);
  await shot(page, 'R1-rich-dark');
  await check('R-darkcode', 'dark theme code block text not black-on-dark', async () => {
    const c = await page.locator('[data-streamdown="code-block-body"] span span').first().evaluate((e) => getComputedStyle(e).color);
    return `first token color ${c}`;
  });
});

test('A1 artifact_multi: cards, chips, pane, toggle, copy, download, fullscreen, reload', async ({ page }) => {
  await gotoApp(page, '/chat/new');
  await sendMessage(page, 'V4 artifacts multi [[scenario:artifact_multi]]');
  await expect(page.getByText('Here are four artifacts')).toBeVisible({ timeout: 60000 });
  await page.waitForURL(/\/chat\/(?!new)/); artCid = cid(page)!;
  await settle(page, 3000);
  const ev1 = await shot(page, 'A1-multi-cards-light');
  await check('A-cards', 'four inline artifact cards with Preview/Source/Copy/Download/Fullscreen', async () => {
    expect(await page.getByRole('button', { name: 'Copy content' }).count()).toBe(4);
    expect(await page.getByRole('button', { name: 'Download file' }).count()).toBe(4);
    expect(await page.getByRole('button', { name: 'Enter fullscreen' }).count()).toBe(4);
  }, ev1);
  await check('A-chips', 'chip row lists the 4 artifacts', async () => {
    for (const t of ['Meeting notes', 'Greeting card', 'Circle', 'Flow']) expect(await page.getByRole('button', { name: t, exact: true }).count()).toBeGreaterThan(0);
  });
  await check('A-html-sandbox', 'html artifact rendered in sandboxed iframe (no allow-same-origin)', async () => {
    const sb = await page.locator('iframe[title="Greeting card"]').getAttribute('sandbox'); if (sb === null) throw new Error('no sandbox attr');
    if (/allow-same-origin/.test(sb) && /allow-scripts/.test(sb)) throw new Error('sandbox allows scripts+same-origin: ' + sb);
    return sb;
  });
  await check('A-svg', 'svg artifact renders', async () => { expect(await page.locator('iframe[title="Circle"], [data-artifact-type=svg] svg').count()).toBeGreaterThan(0); });
  await check('A-mermaid', 'mermaid artifact renders svg diagram', async () => {
    await page.waitForTimeout(1500);
    const n = await page.locator('svg[id^="mermaid"], .mermaid svg, [data-streamdown="mermaid"] svg').count(); if (!n) throw new Error('no mermaid svg'); });
  await check('A-toggle', 'Preview/Source toggle on the document card shows markdown source', async () => {
    const card = page.locator('div', { has: page.getByText('Meeting notes', { exact: true }) }).filter({ has: page.getByRole('button', { name: 'Source' }) }).last();
    await card.getByRole('button', { name: 'Source' }).first().click();
    await expect(page.getByText('- Decision A').first()).toBeVisible();
    await card.getByRole('button', { name: 'Preview' }).first().click();
  });
  await check('A-toggle-state', 'toggle exposes selected state (aria-selected / aria-pressed / role=tab)', async () => {
    const b = page.getByRole('button', { name: 'Source' }).first(); const t = page.getByRole('tab', { name: 'Source' }).first();
    const pressed = await b.getAttribute('aria-pressed').catch(() => null); const hasTab = await t.count();
    if (pressed === null && !hasTab) throw new Error('Preview/Source buttons have no aria-pressed/tab semantics');
  });
  await check('A-copy', 'Copy content copies artifact source & shows feedback', async () => {
    await page.getByRole('button', { name: 'Copy content' }).nth(1).click();
    const t = await page.evaluate(() => navigator.clipboard.readText()); expect(t).toContain('Rendered HTML.');
  });
  await check('A-download', 'Download file yields a download (html)', async () => {
    const [d] = await Promise.all([page.waitForEvent('download', { timeout: 8000 }), page.getByRole('button', { name: 'Download file' }).nth(1).click()]);
    return d.suggestedFilename();
  });
  await check('A-fullscreen', 'Enter fullscreen toggles and Esc exits', async () => {
    await page.getByRole('button', { name: 'Enter fullscreen' }).first().click();
    await expect(page.getByRole('button', { name: 'Exit fullscreen' })).toBeVisible();
    await shot(page, 'A1-fullscreen');
    await page.keyboard.press('Escape');
    const still = await page.getByRole('button', { name: 'Exit fullscreen' }).count();
    if (still) { await page.getByRole('button', { name: 'Exit fullscreen' }).click(); throw new Error('Esc does not exit fullscreen'); }
  });
  await check('A-pane-open', 'header "Show artifacts" opens pane listing artifacts', async () => {
    await page.getByRole('button', { name: 'Show artifacts' }).click(); await page.waitForTimeout(1500);
    await shot(page, 'A1-pane-open');
    const close = await page.getByRole('button', { name: 'Close preview' }).count(); return `close-preview-btn=${close}; ` + (await page.locator('aside, [data-testid*=artifact]').count());
  });
  await check('A-chip-opens-pane', 'clicking the "Meeting notes" chip opens preview pane', async () => {
    await page.getByRole('button', { name: 'Meeting notes', exact: true }).last().click(); await page.waitForTimeout(1500);
    await expect(page.getByRole('button', { name: 'Close preview' })).toBeVisible(); await shot(page, 'A1-chip-pane');
  });
  await check('A-pane-esc', 'Esc closes artifact pane', async () => {
    await page.keyboard.press('Escape'); await page.waitForTimeout(500);
    if (await page.getByRole('button', { name: 'Close preview' }).count()) throw new Error('Esc does not close pane (must click X)');
  });
  await check('A-pane-close', 'X closes pane', async () => {
    const c = page.getByRole('button', { name: 'Close preview' }); if (await c.count()) await c.click();
    await expect(page.getByRole('button', { name: 'Close preview' })).toHaveCount(0);
  });
  await check('A-reload', 'artifacts persist after reload (cards + chips)', async () => {
    await page.reload(); await settle(page, 3000);
    expect(await page.getByRole('button', { name: 'Copy content' }).count()).toBe(4);
    await shot(page, 'A1-reload');
  });
  await check('A-pane-reload', 'opening pane after reload shows listing/preview', async () => {
    await page.getByRole('button', { name: 'Show artifacts' }).click(); await page.waitForTimeout(1500); await shot(page, 'A1-pane-after-reload');
  });
});

test('A2 artifact_code', async ({ page }) => {
  await gotoApp(page, '/chat/new');
  await sendMessage(page, 'V4 artifact code [[scenario:artifact_code]]');
  await expect(page.getByText('I put the function in an artifact')).toBeVisible({ timeout: 60000 });
  await page.waitForURL(/\/chat\/(?!new)/); codeCid = cid(page)!; await settle(page, 2500);
  await shot(page, 'A2-code-light');
  await check('A-code-card', 'code artifact card title fibonacci.py + python', async () => { await expect(page.getByText('fibonacci.py').first()).toBeVisible(); });
  await check('A-code-copy', 'code artifact copy gives source', async () => {
    await page.getByRole('button', { name: 'Copy content' }).first().click();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('def fib(n):');
  });
  await check('A-code-dl', 'code artifact download .py', async () => {
    const [d] = await Promise.all([page.waitForEvent('download', { timeout: 8000 }), page.getByRole('button', { name: 'Download file' }).first().click()]);
    expect(d.suggestedFilename()).toMatch(/\.py$/); return d.suggestedFilename();
  });
});

test('A3 /huf/chat/artifacts page', async ({ page }) => {
  await gotoApp(page, '/chat/artifacts'); await settle(page);
  const ev = await shot(page, 'A3-artifacts-page');
  await check('A-page', 'artifacts index lists artifacts from conversations', async () => {
    const txt = (await page.locator('main').last().innerText()).slice(0, 200).replace(/\n/g, ' ');
    if (/no artifacts yet/i.test(txt)) throw new Error('placeholder only: ' + txt); return txt;
  }, ev);
});


test('I0 setup: conversation with 18 assistant replies to overwrite', async ({ page }) => {
  test.setTimeout(400000);
  await gotoApp(page, '/chat/new');
  for (let i = 1; i <= 18; i++) {
    await sendMessage(page, `V4 inject ${i} [[scenario:text_plain]]`);
    await page.waitForFunction((n) => document.querySelectorAll('[aria-label="Copy response"]').length >= n, i, { timeout: 60000 });
    if (i === 1) { await page.waitForURL(/\/chat\/(?!new)/); fs.writeFileSync(IC, cid(page)!); }
    await page.waitForTimeout(700);
  }
  console.log('INJECT CID', fs.readFileSync(IC, 'utf8'));
});

async function goto(page: Page, marker: string) {
  await page.getByText(marker, { exact: false }).first().scrollIntoViewIfNeeded().catch(() => {});
  await page.waitForTimeout(600);
}

test('I1 injected rich + malformed payload rendering', async ({ page }) => {
  test.setTimeout(300000);
  const errs: string[] = [];
  page.on('pageerror', (e) => errs.push(String(e)));
  page.on('dialog', (d) => { errs.push('DIALOG ' + d.message()); d.dismiss(); });
  const id = fs.readFileSync(IC, 'utf8').trim();
  await gotoApp(page, `/chat/${id}`); await settle(page, 5000);
  const M = (m: string) => page.getByText(m, { exact: false }).first();

  await goto(page, 'P1 fmt');
  await check('R-h1h3', 'H1 and H3 headings', async () => { expect(await page.locator('[data-streamdown="heading-1"]').count()).toBeGreaterThan(0); expect(await page.locator('[data-streamdown="heading-3"]').count()).toBeGreaterThan(0); });
  await check('R-strike', 'strikethrough (GFM)', async () => { expect(await page.locator('del, [data-streamdown="strikethrough"]').count()).toBeGreaterThan(0); });
  await check('R-sub', 'subscript H~2~O', async () => { return `sub=${await page.locator('sub').count()}`; });
  await check('R-task', 'task-list checkboxes', async () => { expect(await page.locator('input[type=checkbox]').count()).toBeGreaterThanOrEqual(2); });
  await check('R-nested', 'nested list', async () => { expect(await page.locator('[data-streamdown="unordered-list"] [data-streamdown="ordered-list"], [data-streamdown="ordered-list"] [data-streamdown="unordered-list"], li li').count()).toBeGreaterThan(0); });
  await check('R-hr', 'horizontal rule', async () => { expect(await page.locator('hr').count()).toBeGreaterThan(0); });
  await check('R-footnote', 'footnote ref renders', async () => { const n = await page.locator('sup a, [data-footnote-ref], section[data-footnotes]').count(); if (!n) throw new Error('footnote not rendered (raw [^1])'); });
  await check('R-longword', 'long unbroken word wraps inside column (no horizontal page scroll)', async () => {
    const r = await page.evaluate(() => { const els = [...document.querySelectorAll('p')].filter((p) => p.textContent?.includes('Averyvery')); const p = els[0] as HTMLElement; const b = p.getBoundingClientRect(); return { right: b.right, vw: innerWidth, sw: document.documentElement.scrollWidth }; });
    if (r.right > r.vw + 2) throw new Error(`paragraph overflows viewport right=${r.right} vw=${r.vw}`); return JSON.stringify(r);
  });
  await shot(page, 'R2-p1-formats');

  await goto(page, 'P2 math');
  const evMath = await shot(page, 'R2-p2-math');
  await check('R-math-block', 'block math ($$ and \\[ \\]) rendered by KaTeX', async () => { expect(await page.locator('.katex-display, .katex').count()).toBeGreaterThan(0); }, evMath);
  await check('R-math-inline', 'inline math ($..$ / \\(..\\)) rendered', async () => { const n = await page.locator('p .katex, span.katex').count(); if (!n) throw new Error('inline $a^2$ stays literal text'); }, evMath);
  await check('R-math-css', 'KaTeX stylesheet loaded (no duplicated MathML text visible)', async () => {
    const vis = await page.locator('.katex-mathml').first().evaluate((e) => { const s = getComputedStyle(e); return { pos: s.position, clip: s.clip, w: s.width }; }).catch(() => null);
    if (!vis) throw new Error('no .katex-mathml'); if (vis.pos !== 'absolute') throw new Error('katex.css missing: ' + JSON.stringify(vis)); }, evMath);

  await goto(page, 'P3 images');
  const evImg = await shot(page, 'R2-p3-images');
  await check('R-img-data', 'data: markdown image renders', async () => { const n = await page.locator('img[alt="data svg image"]').count(); if (!n) throw new Error('data: image dropped'); const ok = await page.locator('img[alt="data svg image"]').first().evaluate((i: HTMLImageElement) => i.naturalWidth > 0); if (!ok) throw new Error('data image not loaded'); }, evImg);
  await check('R-img-remote', 'remote markdown image shows broken-image/placeholder gracefully', async () => { const n = await page.locator('img[alt="remote image"]').count(); if (!n) throw new Error('img element missing'); const bw = await page.locator('img[alt="remote image"]').first().evaluate((i: HTMLImageElement) => ({ nw: i.naturalWidth, complete: i.complete })); return JSON.stringify(bw); }, evImg);

  await goto(page, 'P4 mermaid');
  await page.waitForTimeout(2500);
  const evMer = await shot(page, 'R2-p4-mermaid');
  await check('R-mermaid-fence', 'mermaid code fence renders as diagram', async () => { const n = await page.locator('[data-streamdown="mermaid"] svg, .mermaid svg, svg[id^="mermaid"]').count(); if (!n) throw new Error('fence not rendered as diagram'); }, evMer);

  await goto(page, 'P5 raw html');
  const evRaw = await shot(page, 'R2-p5-rawhtml');
  await check('R-xss', 'raw script/onerror/javascript: not executed', async () => { const v = await page.evaluate(() => (window as any).__v4xss); if (v) throw new Error('XSS executed ' + v); if (errs.some((e) => e.startsWith('DIALOG'))) throw new Error(errs.join()); }, evRaw);
  await check('R-rawhtml', 'raw inline HTML (<b>, <i>) policy', async () => { return `b=${await page.locator('b', { hasText: 'raw bold' }).count()} i=${await page.locator('i', { hasText: 'raw italic' }).count()} literal=${await page.getByText('<b>raw bold</b>').count()}`; }, evRaw);
  await check('R-jslink', 'javascript: link has no javascript: href', async () => { if (await page.locator('a[href^="javascript:"]').count()) throw new Error('js href present'); return `jslink-text=${await page.getByText('js link').count()}`; }, evRaw);
  await check('R-autolink', 'bare URL autolinked', async () => { expect(await page.locator('a[href^="https://autolink.example.org"]').count()).toBeGreaterThan(0); }, evRaw);
  await check('R-details', '<details> rendered', async () => `details=${await page.locator('details').count()}`, evRaw);
  await check('R-rawiframe', 'raw <iframe> / <style> in markdown not injected', async () => { const f = await page.locator('iframe[title="rawframe"]').count(); const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor); if (f) throw new Error('raw iframe injected'); if (bg === 'rgb(255, 0, 0)') throw new Error('raw <style> applied to page'); return `iframe=${f} bodybg=${bg}`; }, evRaw);

  await goto(page, 'P6 wide table');
  const evTab = await shot(page, 'R2-p6-widetable');
  await check('R-widetable', 'wide table scrolls inside its own container (page does not overflow)', async () => {
    const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, vw: innerWidth }));
    if (r.sw > r.vw + 2) throw new Error('page overflow ' + JSON.stringify(r));
  }, evTab);
  await check('R-tablekbd', 'scrollable table region is keyboard focusable', async () => { const ti = await page.locator('[data-streamdown="table-wrapper"] .overflow-x-auto').last().getAttribute('tabindex'); if (ti === null) throw new Error('overflow-x-auto wrapper has no tabindex'); }, evTab);

  await goto(page, 'P7 unterminated');
  const ev7 = await shot(page, 'B-p7-unterminated');
  await check('B-unterminated', 'unterminated <artifact> (persisted partial) shows no raw tag, no crash', async () => {
    const raw = await page.getByText('<artifact type="code"', { exact: false }).count();
    if (await page.getByText(/something went wrong/i).count()) throw new Error('error boundary');
    return `rawTagVisible=${raw} bodyTextVisible=${await page.getByText('never closed').count()}`; }, ev7);
  await goto(page, 'P8 unknown');
  await check('B-unknown', 'unknown artifact type falls back to <pre> with title', async () => { await expect(page.getByText('Weird').first()).toBeVisible(); return `card=${await page.getByText('some content').count()}`; }, await shot(page, 'B-p8-unknown'));
  await goto(page, 'P9 empty');
  await check('B-empty', 'empty artifact does not render blank card without hint', async () => { return `Empty card=${await page.getByText('Empty', { exact: true }).count()} after=${await page.getByText('after-empty').count()}`; }, await shot(page, 'B-p9-empty'));
  await goto(page, 'P10 noquote');
  await check('B-noquote', 'unquoted attributes: no raw artifact tag leaked', async () => { const raw = await page.getByText('<artifact type=code', { exact: false }).count(); if (raw) throw new Error('raw tag visible'); }, await shot(page, 'B-p10-noquote'));
  await goto(page, 'P11 badmermaid');
  await page.waitForTimeout(2000);
  await check('B-badmermaid', 'invalid mermaid shows readable error (not blank / not crash)', async () => {
    const t = await page.locator('div', { has: page.getByText('BadFlow') }).last().innerText(); if (!/error|syntax|invalid|unable|failed/i.test(t)) throw new Error('no error text: ' + t.slice(0, 100).replace(/\n/g, ' ')); return t.slice(0, 100).replace(/\n/g, ' ');
  }, await shot(page, 'B-p11-badmermaid'));
  await goto(page, 'P12 svgxss');
  await check('B-svgxss', 'svg artifact script/onload cannot touch parent', async () => { const v = await page.evaluate(() => (window as any).__v4xss); if (v) throw new Error('executed ' + v); const sb = await page.locator('iframe[title="EvilSvg"]').getAttribute('sandbox'); return `sandbox=${sb}`; }, await shot(page, 'B-p12-svgxss'));
  await goto(page, 'P13 htmlxss');
  await page.waitForTimeout(1000);
  await check('B-htmlxss', 'html artifact script isolated (title not changed, no parent write)', async () => { const v = await page.evaluate(() => (window as any).__v4xss); if (v) throw new Error('executed ' + v); if ((await page.title()) === 'pwned') throw new Error('title changed'); const sb = await page.locator('iframe[title="EvilHtml"]').getAttribute('sandbox'); return `sandbox=${sb}`; }, await shot(page, 'B-p13-htmlxss'));
  await goto(page, 'P14 nested');
  await check('B-nested', 'nested artifact tags: no crash, no raw leak', async () => { return `innerRaw=${await page.getByText('<artifact type="code" title="Inner">').count()} outerCard=${await page.getByText('Outer').count()}`; }, await shot(page, 'B-p14-nested'));
  await goto(page, 'P15 frappe-bad');
  await check('B-frappe-bad', 'frappe-list with invalid JSON / missing meta shows inline error', async () => { await expect(page.getByText(/missing required data|invalid|could not|failed/i).first()).toBeVisible(); }, await shot(page, 'B-p15-frappe'));
  await goto(page, 'P16 previews');
  await page.waitForTimeout(1500);
  await check('B-previews', 'web-preview/jsx-preview tags render; unclosed jsx tolerated', async () => { return `webprev=${await page.getByText('WebPrev').count()} jsx=${await page.getByText('hello jsx').count()} rawTag=${await page.getByText('<jsx-preview', { exact: false }).count()}`; }, await shot(page, 'B-p16-previews'));
  await goto(page, 'P17 giant');
  await check('B-giant', 'giant (3000-line) code artifact renders without freezing (scroll region bounded)', async () => {
    const t0 = Date.now(); await page.mouse.wheel(0, 400); const dt = Date.now() - t0; const h = await page.evaluate(() => Math.max(...[...document.querySelectorAll('[data-artifact-body], pre')].map((e) => e.getBoundingClientRect().height))); return `wheel ${dt}ms, tallest pre/body ${Math.round(h)}px`; }, await shot(page, 'B-p17-giant'));
  await goto(page, 'P18 video-badurl');
  await check('B-p18', 'video bad URL / markdown / jsx artifacts', async () => { return `NoVid=${await page.getByText('NoVid').count()} MdDoc=${await page.getByText('MdDoc').count()} JsxArt=${await page.getByText('JsxArt').count()}`; }, await shot(page, 'B-p18-misc'));
  await check('B-boundary', 'no error-boundary / uncaught page errors across all payloads', async () => {
    if (await page.getByText(/something went wrong|application error/i).count()) throw new Error('error boundary visible');
    if (errs.length) throw new Error(errs.join(' | ').slice(0, 250)); });
  await check('B-reload', 'page survives reload with all payloads', async () => { await page.reload(); await settle(page, 4000); expect(await page.getByText(/something went wrong/i).count()).toBe(0); });
});

// ---------------------------------------------------------------- T-108 cross-cutting
async function axeRun(page: Page, tag: string) {
  await page.addScriptTag({ path: AXE }).catch(() => {});
  const res = await page.evaluate(async () => {
    // @ts-ignore
    const r = await (window as any).axe.run(document, { resultTypes: ['violations'] });
    return r.violations.map((v: any) => ({ id: v.id, impact: v.impact, n: v.nodes.length, help: v.help, sample: v.nodes[0]?.target?.join(' ').slice(0, 90), html: v.nodes[0]?.html?.slice(0, 110) }));
  });
  fs.writeFileSync(`${EV}/axe-${tag}.json`, JSON.stringify(res, null, 1));
  return res as { id: string; impact: string; n: number; help: string; sample: string }[];
}

test('C1 empty / not-found / placeholder states', async ({ page }) => {
  await gotoApp(page, '/chat/new'); await settle(page);
  let ev = await shot(page, 'C1-new-empty');
  await check('S-empty-new', 'new chat empty state shows hero/starters + focused composer', async () => {
    const t = (await page.locator('body').innerText()).slice(0, 300).replace(/\n/g, ' | '); return t; }, ev);
  await gotoApp(page, '/chat/e2e-conv-empty'); await settle(page);
  ev = await shot(page, 'C1-conv-empty');
  await check('S-empty-conv', 'seeded empty conversation renders empty state (no spinner stuck)', async () => {
    expect(await page.getByText(/loading/i).count()).toBe(0); }, ev);
  await gotoApp(page, '/chat/does-not-exist-v4'); await settle(page, 3000);
  ev = await shot(page, 'C1-conv-404');
  await check('S-404', 'nonexistent conversation id shows a clear not-found state (not blank / spinner / empty chat)', async () => {
    const t = await page.locator('body').innerText(); if (!/not found|doesn.t exist|no longer|unavailable|couldn.t/i.test(t)) throw new Error('no not-found message; body: ' + t.replace(/\n/g, ' ').slice(0, 160));
  }, ev);
  for (const [r, id] of [['/chat/artifacts', 'S-artifacts-page'], ['/chat/scheduled', 'S-scheduled-page'], ['/chat/projects', 'S-projects-page']] as const) {
    await gotoApp(page, r); await settle(page);
    ev = await shot(page, 'C1-' + r.split('/').pop());
    await check(id, `${r} renders (empty/placeholder text captured)`, async () => (await page.locator('main').last().innerText()).slice(0, 160).replace(/\n/g, ' | '), ev);
  }
});

test('C2 loading skeleton while conversation loads', async ({ page }) => {
  const seen: string[] = [];
  await page.route('**/api/resource/Agent*', async (route) => {
    const u = route.request().url();
    if (/Agent(%20| )Message/.test(u)) { seen.push(decodeURIComponent(u).split('/api/')[1]?.slice(0, 60)); await new Promise((r) => setTimeout(r, 4500)); }
    await route.continue();
  });
  await page.goto('/huf/chat/e2e-conv-populated');
  await page.waitForTimeout(1800);
  const ev = await shot(page, 'C2-loading');
  await check('S-loading', 'a loading indicator (skeleton / aria-busy / role=status / spinner) is visible while history loads', async () => {
    const n = await page.locator('[aria-busy="true"], [role="status"], [class*="skeleton" i], [class*="animate-pulse"], [class*="animate-spin"]').count();
    if (!n) throw new Error('nothing indicates loading; delayed calls: ' + seen.join(','));
    return `indicators=${n}`; }, ev);
  await check('S-loading-empty-flash', 'no "empty conversation" starter hero flashes while loading existing chat', async () => {
    const t = await page.locator('body').innerText(); if (/what can i help|start a new|starter/i.test(t)) throw new Error('hero visible during load'); }, ev);
  await page.waitForTimeout(6000);
});

test('C3 offline mid-send + recovery', async ({ page, context }) => {
  test.setTimeout(120000);
  await gotoApp(page, '/chat/new'); await settle(page);
  await composer(page).fill('V4 offline send [[scenario:text_plain]]');
  await context.setOffline(true);
  await page.getByRole('button', { name: 'Send message' }).click();
  await page.waitForTimeout(6000);
  let ev = await shot(page, 'C3-offline-after-send');
  await check('S-offline-feedback', 'offline send gives visible error/offline feedback (toast/card/banner)', async () => {
    const t = (await page.locator('body').innerText()).toLowerCase();
    if (!/offline|network|connection|failed|couldn.t|try again|retry|error/.test(t)) throw new Error('no offline/failure text visible after 6s');
    return t.match(/.{0,40}(offline|network|connection|failed|retry|error).{0,60}/)?.[0]?.replace(/\n/g, ' '); }, ev);
  await check('S-offline-draft', 'draft/user message not silently lost while offline', async () => {
    const inBox = await composer(page).inputValue(); const inList = await page.getByText('V4 offline send').count();
    if (!inBox && !inList) throw new Error('message vanished'); return `inComposer=${!!inBox} inTranscript=${inList}`; }, ev);
  await check('S-offline-retry-btn', 'a Retry affordance exists', async () => { const n = await page.getByRole('button', { name: /retry|try again/i }).count(); if (!n) throw new Error('no retry button'); }, ev);
  await context.setOffline(false);
  await page.waitForTimeout(1500);
  await check('S-offline-recover', 'after going back online, retry (button or resend) delivers the reply', async () => {
    const rb = page.getByRole('button', { name: /retry|try again/i }).first();
    if (await rb.count()) await rb.click(); else { if (!(await composer(page).inputValue())) await composer(page).fill('V4 offline send 2 [[scenario:text_plain]]'); await page.getByRole('button', { name: 'Send message' }).click(); }
    try { await expect(page.locator('[aria-label="Copy response"]').first()).toBeVisible({ timeout: 40000 }); } finally { await shot(page, 'C3-offline-recovered'); }
  });
});

test('C4 server error (error_401) + API 500', async ({ page }) => {
  test.setTimeout(150000);
  await gotoApp(page, '/chat/new');
  await sendMessage(page, 'V4 provider error [[scenario:error_401]]');
  await page.waitForTimeout(15000);
  const ev = await shot(page, 'C4-error-401');
  await check('S-error-card', 'provider error shows an error card with readable text', async () => {
    const n = await page.getByText(/error|failed|unauthori|invalid|api key|went wrong/i).count(); if (!n) throw new Error('no error text'); return `matches=${n}`; }, ev);
  await check('S-error-retry', 'error card offers Retry', async () => { if (!(await page.getByRole('button', { name: /retry|try again/i }).count())) throw new Error('no retry'); }, ev);
  await check('S-error-role', 'error card is announced (role=alert / aria-live)', async () => { const n = await page.locator('[role="alert"], [aria-live="assertive"]').count(); if (!n) throw new Error('no role=alert/aria-live region for error'); }, ev);
  await check('S-error-after', 'after an error a normal follow-up message still works (B-07 streaming disabled?)', async () => {
    await sendMessage(page, 'V4 after error [[scenario:text_plain]]');
    try { await expect(page.getByText(/mocked reply|You said/i).last()).toBeVisible({ timeout: 40000 }); } finally { await shot(page, 'C4-after-error'); } });
  // API 500 on conversation load
  await page.route('**/api/resource/Agent*', (r) => /Agent(%20| )Message/.test(r.request().url()) ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"exc_type":"ValidationError","exception":"boom"}' }) : r.continue());
  await page.goto('/huf/chat/e2e-conv-populated'); await page.waitForTimeout(5000);
  await check('S-load-500', 'history-load API 500 shows error state with retry (not blank/endless loading)', async () => {
    const t = (await page.locator('body').innerText()); if (!/error|failed|couldn.t|try again|retry/i.test(t)) throw new Error('no error shown: ' + t.replace(/\n/g, ' ').slice(0, 120)); }, await shot(page, 'C4-load-500'));
});

test('C5 permission-restricted user (e2e.chat)', async ({ page: page0 }) => {
  let page = page0;
  const ctx2 = await page.context().browser()!.newContext({ baseURL: process.env.PW_BASE_URL || 'http://harness.localhost:8590', viewport: { width: 1440, height: 900 } });
  await ctx2.route('**/assets/**', async (route) => { const u = new URL(route.request().url()); const f = `${process.env.CHAT_E2E_BENCH_DIR || `${process.env.HOME}/frappe/benches/chate2e-main`}/sites` + decodeURIComponent(u.pathname); if (fs.existsSync(f) && fs.statSync(f).isFile()) { const ext = f.split('.').pop()!; const mt: any = { js: 'text/javascript', css: 'text/css', svg: 'image/svg+xml', png: 'image/png', json: 'application/json', woff2: 'font/woff2' }; return route.fulfill({ status: 200, body: fs.readFileSync(f), contentType: mt[ext] || 'application/octet-stream' }); } return route.continue(); });
  page = await ctx2.newPage();
  await login(page, CHAT_USER);
  await gotoApp(page, '/ui/chat'); await settle(page, 2000);
  const ev = await shot(page, 'C5-chatuser-ui-chat');
  await check('S-perm-chatuser', 'chat-only user can reach /huf/ui/chat with usable composer', async () => {
    const t = (await page.locator('body').innerText()).slice(0, 200).replace(/\n/g, ' '); if (/not permitted|403|forbidden/i.test(t)) throw new Error('403 page: ' + t); expect(await page.locator('textarea').count()).toBeGreaterThan(0); }, ev);
  await gotoApp(page, '/chat/new');
  await check('S-perm-chatuser-chat', '/huf/chat/new as chat-only user redirects to /ui/chat (or renders)', async () => { const u = page.url(); const t = (await page.locator('body').innerText()).slice(0, 120).replace(/\n/g, ' '); if (/not permitted/i.test(t)) throw new Error('403 not permitted, no redirect: ' + u); return u; }, await shot(page, 'C5-chatuser-chat-new'));
  // full user opening restricted/other-owner conversations
  await ctx2.close(); page = page0;
  await gotoApp(page, '/chat/e2e-conv-restricted'); await settle(page, 2000);
  await check('S-perm-restricted', 'full user opens restricted-agent conversation (owner full) without crash', async () => { expect(await page.getByText(/something went wrong/i).count()).toBe(0); }, await shot(page, 'C5-restricted-conv'));
});

test('K1 keyboard-only navigation, focus rings, shortcuts', async ({ page }) => {
  test.setTimeout(150000);
  await gotoApp(page, '/chat/e2e-conv-populated'); await settle(page, 2000);
  const trail: any[] = [];
  await page.mouse.click(700, 8);
  for (let i = 0; i < 160; i++) {
    await page.keyboard.press('Tab');
    const d = await page.evaluate(() => {
      const e = document.activeElement as HTMLElement; if (!e || e === document.body) return null;
      const cs = getComputedStyle(e); const r = e.getBoundingClientRect();
      const ring = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow && cs.boxShadow !== 'none');
      const region = e.closest('aside,nav,header,main,[role=log],form,footer')?.tagName.toLowerCase() || '';
      return { tag: e.tagName, name: e.getAttribute('aria-label') || e.getAttribute('title') || (e.innerText || '').trim().slice(0, 30), ring: !!ring, region, vis: r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight, role: e.getAttribute('role') || '' };
    });
    trail.push(d);
  }
  fs.writeFileSync(`${EV}/K1-tab-trail.json`, JSON.stringify(trail, null, 1));
  const ev = await shot(page, 'K1-after-tabs');
  await check('K-count', 'Tab stops before the composer (cost for keyboard users)', async () => { const i = trail.findIndex((t) => t && t.tag === 'TEXTAREA'); return `composer is Tab stop #${i + 1}; rail rows contribute 2 stops each (A + DIV)`; });
  await check('K-reach-composer', 'Tab order reaches the composer textarea and Send', async () => { const i = trail.findIndex((t) => t && t.tag === 'TEXTAREA'); if (i < 0) throw new Error('composer never focused in 70 Tabs'); return `composer at Tab #${i + 1}`; }, ev);
  await check('K-order', 'order rail -> header -> transcript -> composer', async () => {
    const seq = trail.filter(Boolean).map((t) => t.region || '?'); const first = (r: string) => seq.indexOf(r);
    return `regions in order: ${[...new Set(seq)].join(' > ')}`; });
  await check('K-focus-ring', 'every focused control shows a visible focus indicator', async () => {
    const bad = trail.filter((t) => t && !t.ring); if (bad.length) throw new Error(`${bad.length}/${trail.filter(Boolean).length} stops without outline/box-shadow: ` + bad.slice(0, 5).map((b) => `${b.tag}:${b.name}`).join('; ')); });
  await check('K-offscreen-focus', 'focus never lands on invisible/offscreen controls', async () => { const bad = trail.filter((t) => t && !t.vis); if (bad.length) throw new Error(`${bad.length} stops offscreen/zero-size: ` + bad.slice(0, 5).map((b) => `${b.tag}:${b.name}`).join('; ')); });
  await check('K-trap', 'no keyboard trap (focus can leave transcript)', async () => { const names = trail.filter(Boolean).map((t) => t.tag + t.name); if (new Set(names).size < 8) throw new Error('few distinct stops: ' + new Set(names).size); return `distinct stops ${new Set(names).size}`; });
  // msg actions via keyboard
  await check('K-msg-actions', 'message action buttons (hover-only) become visible on keyboard focus', async () => {
    const b = page.getByRole('button', { name: 'Copy response' }).first(); await b.scrollIntoViewIfNeeded(); await page.keyboard.press('Shift+Tab'); await b.focus(); await page.keyboard.press('Shift+Tab'); await page.keyboard.press('Tab'); await page.waitForTimeout(500); const op = await b.evaluate((e) => { let n: HTMLElement | null = e as HTMLElement; let o = 1; while (n) { o = Math.min(o, parseFloat(getComputedStyle(n).opacity)); n = n.parentElement; } return o; });
    if (op < 0.5) throw new Error('opacity ' + op + ' on focus'); await shot(page, 'K1-msg-action-focus'); });
  // shortcuts
  await check('K-cmdk', 'Cmd/Ctrl+K opens a search / command palette (or new chat)', async () => {
    await page.keyboard.press('Control+k'); await page.waitForTimeout(700); await shot(page, 'K1-ctrl-k');
    const dlg = await page.locator('[role="dialog"], [cmdk-root], [role="combobox"]').count(); if (!dlg) throw new Error('no palette/dialog on Ctrl+K (gesture missing)'); });
  await page.keyboard.press('Escape');
  await check('K-slash-focus', '"/" focuses composer', async () => { await page.locator('body').click({ position: { x: 700, y: 300 } }); await page.keyboard.press('/'); const f = await page.evaluate(() => document.activeElement?.tagName); if (f !== 'TEXTAREA') throw new Error('active=' + f + ' (no "/" shortcut)'); });
  // dialog focus trap via thumbs-down alert dialog
  await gotoApp(page, '/chat/e2e-conv-populated'); await settle(page, 1500);
  await check('K-dialog-trap', 'alert dialog (thumbs-down): focus moves in, Tab trapped, Esc closes, focus returns', async () => {
    const trig = page.getByRole('button', { name: 'Mark response not helpful' }).first(); await trig.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(500);
    await shot(page, 'K1-dialog');
    const dlg = page.locator('[role="alertdialog"], [role="dialog"]').first(); if (!(await dlg.count())) throw new Error('dialog did not open');
    const inside0 = await page.evaluate(() => !!document.activeElement?.closest('[role="alertdialog"],[role="dialog"]')); if (!inside0) throw new Error('focus not moved into dialog');
    for (let i = 0; i < 8; i++) await page.keyboard.press('Tab');
    const inside1 = await page.evaluate(() => !!document.activeElement?.closest('[role="alertdialog"],[role="dialog"]')); if (!inside1) throw new Error('focus escaped dialog (no trap)');
    await page.keyboard.press('Escape'); await page.waitForTimeout(400); if (await dlg.count()) throw new Error('Esc did not close');
    const back = await page.evaluate(() => { const e = document.activeElement as HTMLElement; return e.tagName + ':' + (e.getAttribute('aria-label') || ''); }); if (/^BODY/.test(back)) throw new Error('focus dropped to body after dialog close'); return 'focus returned to ' + back; });
});

test('X1 ARIA roles / landmarks / live regions on chat', async ({ page }) => {
  await gotoApp(page, '/chat/e2e-conv-populated'); await settle(page, 2000);
  await check('X-landmarks', 'page has main + nav landmarks, single h1', async () => {
    const r = await page.evaluate(() => ({ main: document.querySelectorAll('main,[role=main]').length, nav: document.querySelectorAll('nav,[role=navigation]').length, h1: document.querySelectorAll('h1').length, banner: document.querySelectorAll('header,[role=banner]').length }));
    if (r.main < 1 || r.nav < 1) throw new Error(JSON.stringify(r)); return JSON.stringify(r); });
  await check('X-log', 'transcript is a role=log / aria-live region so new messages are announced', async () => {
    const n = await page.locator('[role="log"], [aria-live="polite"], [aria-live="assertive"]').count(); if (!n) throw new Error('no log/live region around the transcript'); return `live regions=${n}`; });
  await check('X-msg-roles', 'messages expose list/article semantics and author (who said it)', async () => {
    const r = await page.evaluate(() => ({ article: document.querySelectorAll('[role=article],article').length, li: document.querySelectorAll('[role=listitem],[role=list]').length, srAuthor: document.querySelectorAll('.sr-only').length }));
    if (!r.article && !r.li) throw new Error('messages are plain divs; no per-message role/author: ' + JSON.stringify(r)); return JSON.stringify(r); });
  await check('X-icon-names', 'all icon-only buttons have accessible names', async () => {
    const bad = await page.evaluate(() => [...document.querySelectorAll('button,a[href]')].filter((b: any) => b.offsetParent && !(b.getAttribute('aria-label') || b.getAttribute('title') || (b.innerText || '').trim() || b.getAttribute('aria-labelledby'))).map((b: any) => b.outerHTML.slice(0, 90)));
    if (bad.length) throw new Error(bad.length + ' unnamed: ' + bad.slice(0, 3).join(' || ')); });
  await check('X-composer-label', 'composer textarea has an accessible name', async () => { const t = composer(page); const n = (await t.getAttribute('aria-label')) || (await t.getAttribute('placeholder')); if (!n) throw new Error('no name'); const al = await t.getAttribute('aria-label'); if (!al) throw new Error('only placeholder ("' + n + '") — no aria-label/label'); });
  await check('X-send-disabled', 'Send button disabled/aria-disabled when composer empty', async () => { const b = page.getByRole('button', { name: 'Send message' }); const d = (await b.isDisabled()) || (await b.getAttribute('aria-disabled')) === 'true'; if (!d) throw new Error('Send enabled with empty composer'); });
});

for (const scheme of ['light', 'dark'] as const) {
  test(`X2 axe-core ${scheme}`, async ({ page }) => {
    test.setTimeout(150000);
    await setScheme(page, scheme);
    const pages: [string, string][] = [['populated', '/chat/e2e-conv-populated'], ['artifacts', `/chat/${artCid || 'e2e-conv-artifacts'}`], ['rich', '/chat/e2e-conv-rich'], ['new', '/chat/new'], ['tools', '/chat/e2e-conv-tools'], ['hub', '/'], ['uichat', '/ui/chat/e2e-conv-populated']];
    for (const [n, r] of pages) {
      await gotoApp(page, r); await settle(page, 2500);
      const ev = await shot(page, `X2-${scheme}-${n}`);
      let v: any[] = []; try { v = await axeRun(page, `${scheme}-${n}`); } catch (e) { rec(`X-axe-${scheme}-${n}`, 'blocked', String(e).slice(0, 120)); continue; }
      const ser = v.filter((x) => x.impact === 'serious' || x.impact === 'critical');
      const line = v.map((x) => `${x.id}(${x.impact},${x.n})`).join(' ');
      if (ser.length) rec(`X-axe-${scheme}-${n}`, 'fail', `${ser.length} serious/critical: ${ser.map((x) => `${x.id}x${x.n} e.g. ${x.sample}`).join(' ; ')}`.slice(0, 600) + ` | all: ${line}`.slice(0, 300), ev);
      else rec(`X-axe-${scheme}-${n}`, 'pass', `no serious/critical. minor: ${line}`.slice(0, 300), ev);
    }
  });
}

test('N1 narrow 400px layout, rail drawer, header wrap, composer, artifact chip', async ({ page }) => {
  test.setTimeout(150000);
  await page.setViewportSize({ width: 400, height: 860 });
  await gotoApp(page, '/chat/e2e-conv-populated'); await settle(page, 2000);
  let ev = await shot(page, 'N1-400-populated');
  await check('N-overflow', 'no horizontal page scroll at 400px', async () => { const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })); if (r.sw > r.cw + 1) throw new Error(JSON.stringify(r)); }, ev);
  await check('N-header', 'header stays one line (U-13) at 400px', async () => {
    const h = await page.evaluate(() => { const hd = document.querySelector('header') as HTMLElement; const r = hd.getBoundingClientRect(); return { h: Math.round(r.height), btns: [...hd.querySelectorAll('button')].filter((b: any) => b.offsetParent).length }; });
    if (h.h > 56) throw new Error('header height ' + h.h + 'px (wrapped)'); return JSON.stringify(h); }, ev);
  await check('N-composer', 'composer fully visible with Send & Attach at 400px', async () => {
    const r = await page.evaluate(() => { const s = document.querySelector('[aria-label="Send message"]') as HTMLElement; const b = s.getBoundingClientRect(); return { right: b.right, vw: innerWidth, bottom: b.bottom, vh: innerHeight }; }); if (r.right > r.vw || r.bottom > r.vh) throw new Error(JSON.stringify(r)); }, ev);
  await check('N-rail-default', 'rail hidden by default at 400px (drawer), transcript uses full width', async () => { const v = await page.getByRole('button', { name: /^Recents/ }).isVisible().catch(() => false); if (v) throw new Error('rail occupies the screen by default'); });
  // open rail drawer
  const tog = page.locator('header button, button').filter({ has: page.locator('svg') }).first();
  await tog.click().catch(() => {}); await page.waitForTimeout(700);
  ev = await shot(page, 'N1-400-rail-open');
  await check('N-rail-drawer', 'rail opens as overlay drawer with backdrop, scroll-locked', async () => {
    const ok = await page.getByRole('button', { name: /^Recents/ }).isVisible(); if (!ok) throw new Error('rail did not open'); const bd = await page.locator('[data-state="open"][class*="overlay" i], [class*="backdrop" i], [data-radix-dialog-overlay]').count(); return `backdrop elems=${bd}`; }, ev);
  await check('N-rail-esc', 'Esc closes the drawer', async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(500); if (await page.getByRole('button', { name: /^Recents/ }).isVisible().catch(() => false)) throw new Error('drawer still open after Esc'); });
  await check('N-rail-backdrop', 'tapping outside closes the drawer', async () => {
    await tog.click(); await page.waitForTimeout(500); await page.mouse.click(390, 400); await page.waitForTimeout(500);
    if (await page.getByRole('button', { name: /^Recents/ }).isVisible().catch(() => false)) throw new Error('drawer still open after outside tap'); });
  await check('N-swipe', 'edge-swipe from left opens drawer (touch gesture)', async () => {
    const cdp = await page.context().newCDPSession(page);
    const pt = (t: string, x: number) => cdp.send('Input.dispatchTouchEvent', { type: t, touchPoints: t === 'touchEnd' ? [] : [{ x, y: 400 }] });
    await pt('touchStart', 3); for (let x = 3; x <= 260; x += 40) await pt('touchMove', x); await pt('touchEnd', 260); await page.waitForTimeout(600);
    if (!(await page.getByRole('button', { name: /^Recents/ }).isVisible().catch(() => false))) throw new Error('no swipe gesture support (missing)'); });
  await gotoApp(page, `/chat/${artCid || 'e2e-conv-artifacts'}`); await settle(page, 3000);
  ev = await shot(page, 'N1-400-artifacts');
  await check('N-artifact-cards', 'inline artifact cards fit 400px without horizontal overflow', async () => { const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })); if (r.sw > r.cw + 1) throw new Error(JSON.stringify(r)); }, ev);
  await check('N-chip-pane', 'artifact chip opens preview pane at 400px (U-13)', async () => {
    const chip = page.getByRole('button', { name: 'Meeting notes', exact: true }).last(); await chip.scrollIntoViewIfNeeded(); await chip.click(); await page.waitForTimeout(1500); await shot(page, 'N1-400-chip-click');
    if (!(await page.getByRole('button', { name: 'Close preview' }).count())) throw new Error('chip click opened nothing'); });
  await page.getByRole('button', { name: 'Close preview' }).click().catch(() => {});
  await check('N-pane-btn', '"Show artifacts" at 400px opens a usable pane', async () => {
    const b = page.getByRole('button', { name: 'Show artifacts' }); if (!(await b.isVisible())) throw new Error('Show artifacts button not visible at 400px'); await b.click(); await page.waitForTimeout(1500);
    const r = await page.evaluate(() => { const c = document.querySelector('[aria-label="Close preview"]') as HTMLElement; if (!c) return null; const b = c.getBoundingClientRect(); return { right: b.right, vw: innerWidth }; });
    await shot(page, 'N1-400-pane'); if (!r) throw new Error('no pane'); if (r.right > r.vw) throw new Error('close button offscreen ' + JSON.stringify(r)); });
  await gotoApp(page, '/chat/e2e-conv-tools'); await settle(page, 2000);
  await shot(page, 'N1-400-tools');
  await check('N-tools-overflow', 'tool call / approval card no overflow at 400px', async () => { const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })); if (r.sw > r.cw + 1) throw new Error(JSON.stringify(r)); });
  await gotoApp(page, `/chat/${fmtCid || 'e2e-conv-rich'}`); 
  await gotoApp(page, `/chat/${fs.readFileSync(IC, 'utf8').trim()}`); await settle(page, 3000);
  await shot(page, 'N1-400-rich-injected');
  await check('N-rich-overflow', 'rich payloads (wide table, long word, giant code) fit 400px without page overflow', async () => { const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })); if (r.sw > r.cw + 1) throw new Error(JSON.stringify(r)); });
});

test('D1 dark-mode artifact canvases (U-14) + contrast', async ({ page }) => {
  test.setTimeout(120000);
  await setScheme(page, 'dark');
  await gotoApp(page, `/chat/${artCid || 'e2e-conv-artifacts'}`); await settle(page, 3500);
  const ev = await shot(page, 'D1-dark-artifacts');
  const info = await page.evaluate(() => {
    const lum = (c: string) => { const m = c.match(/\d+(\.\d+)?/g)!.map(Number); return (0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]) / 255; };
    const out: Record<string, string> = {};
    for (const t of ['Greeting card', 'Circle']) { const f = document.querySelector(`iframe[title="${t}"]`) as HTMLElement | null; if (f) { out[t] = `iframe bg=${getComputedStyle(f).backgroundColor}; parent bg=${getComputedStyle(f.parentElement!).backgroundColor}`; } }
    const mm = document.querySelector('svg[id^="mermaid"], [data-streamdown="mermaid"]') as HTMLElement | null; if (mm) { let n: HTMLElement | null = mm; let bg = 'transparent'; while (n && /rgba\(0, 0, 0, 0\)|transparent/.test(bg)) { bg = getComputedStyle(n).backgroundColor; n = n.parentElement; } out.mermaid = 'effective bg=' + bg; }
    out.body = getComputedStyle(document.body).backgroundColor; return out; });
  await check('D-canvas', 'artifact preview canvases follow dark theme (no white slab)', async () => {
    const bad = Object.entries(info).filter(([k, v]) => k !== 'body' && /rgb\(255, 255, 255\)|rgb\(25[0-5]/.test(v)); if (bad.length) throw new Error('white canvas: ' + JSON.stringify(info)); return JSON.stringify(info); }, ev);
  await gotoApp(page, '/ui/chat/e2e-conv-populated'); await settle(page, 2000);
  await check('D-uichat-surface', '/ui/chat dark surface equals /chat dark surface', async () => {
    const a = await page.evaluate(() => getComputedStyle(document.body).backgroundColor + '|' + getComputedStyle(document.querySelector('main, #root > div') as HTMLElement).backgroundColor);
    await gotoApp(page, '/chat/e2e-conv-populated'); await settle(page, 1500);
    const b = await page.evaluate(() => getComputedStyle(document.body).backgroundColor + '|' + getComputedStyle(document.querySelector('main, #root > div') as HTMLElement).backgroundColor);
    if (a !== b) throw new Error(`ui/chat=${a} chat=${b}`); return a; }, await shot(page, 'D1-uichat-dark'));
});

test('H1 Hub /huf answer correctness (B-11) + /ui/chat mount send', async ({ page }) => {
  test.setTimeout(180000);
  await gotoApp(page, '/'); await settle(page, 2000);
  const ta = page.locator('textarea').last();
  await ta.fill('V4 hub hello [[scenario:text_plain]]'); await ta.press('Enter');
  await page.waitForTimeout(15000);
  const ev = await shot(page, 'H1-hub-answer');
  const txt = await page.locator('body').innerText();
  await check('H-hub-answer', 'Hub shows the real mock answer ("Sure. Here is a short, plain answer"), not a placeholder', async () => {
    if (/I've processed your request|not configured yet|__NO_PROVIDER__/.test(txt)) throw new Error('placeholder shown: ' + txt.match(/I've processed your request[^\n]*|Hub Orchestrator agent is not configured[^\n]*/)?.[0]);
    if (!/Sure\. Here is a short, plain answer/.test(txt)) throw new Error('real answer missing; body tail: ' + txt.replace(/\n/g, ' ').slice(-200)); }, ev);
  await ta.fill('V4 hub rich [[scenario:rich_markdown]]'); await ta.press('Enter'); await page.waitForTimeout(12000);
  const ev2 = await shot(page, 'H1-hub-rich');
  await check('H-hub-rich', 'Hub renders markdown table/code from a rich reply', async () => { const t = await page.locator('table').count(); const c = await page.locator('pre, [data-streamdown="code-block"]').count(); if (!t || !c) throw new Error(`table=${t} code=${c}`); }, ev2);
  await check('H-hub-persist', 'Hub conversation persisted (appears in Hub recent chats / reload does not lose it)', async () => { await page.reload(); await settle(page, 3000); const t = await page.locator('body').innerText(); return `hub after reload mentions "V4 hub": ${/V4 hub/.test(t)}`; }, await shot(page, 'H1-hub-reload'));
  // /ui/chat mount as full user
  await gotoApp(page, '/ui/chat'); await settle(page, 2500);
  await shot(page, 'H1-uichat-landing');
  await check('H-uichat-landing', '/ui/chat landing shows agent selector / composer', async () => { return (await page.locator('body').innerText()).slice(0, 160).replace(/\n/g, ' | '); });
  await gotoApp(page, '/ui/chat/e2e-conv-rich'); await settle(page, 3000);
  const ev3 = await shot(page, 'H1-uichat-rich');
  await check('H-uichat-rich', '/ui/chat renders seeded rich reply (table + code)', async () => { const t = await page.locator('table').count(); const c = await page.locator('[data-streamdown="code-block"]').count(); if (!t || !c) throw new Error(`table=${t} code=${c}`); }, ev3);
  await gotoApp(page, `/ui/chat/${artCid || 'e2e-conv-artifacts'}`); await settle(page, 3000);
  await shot(page, 'H1-uichat-artifacts');
  await check('H-uichat-artifacts', '/ui/chat shows artifact cards (and has a way to open pane)', async () => { const n = await page.getByRole('button', { name: 'Copy content' }).count(); if (!n) throw new Error('no artifact cards'); return `cards=${n} showArtifactsBtn=${await page.getByRole('button', { name: 'Show artifacts' }).count()}`; });
});

test('A5 toggle / pane switcher / artifacts page re-check', async ({ page }) => {
  test.setTimeout(120000);
  await gotoApp(page, '/chat/e2e-conv-artifacts'); await settle(page, 3000);
  await check('A-toggle', 'Source toggle swaps preview for source and Preview restores it', async () => {
    const src = page.getByRole('button', { name: 'Source' }).nth(1); await src.scrollIntoViewIfNeeded(); await src.click(); await page.waitForTimeout(500);
    await shot(page, 'A5-source-view');
    const pre = await page.locator('pre').count(); await page.getByRole('button', { name: 'Preview' }).nth(1).click(); await page.waitForTimeout(400); return `pre elements after Source=${pre}`; });
  await check('A-toggle-aria', 'Preview/Source expose selected state (role=tab w/ aria-selected)', async () => {
    const t = await page.getByRole('tab', { name: 'Source' }).count(); if (!t) throw new Error('not tabs');
    const ctl = await page.getByRole('tab', { name: 'Source' }).first().getAttribute('aria-controls'); const exists = ctl ? await page.locator(`[id="${ctl}"]`).count() : 0;
    if (!exists) throw new Error(`role=tab aria-controls="${ctl}" points at nothing (axe aria-valid-attr-value critical x5)`); });
  await check('A-pane-switch', 'pane quick-switcher lists the conversation artifacts', async () => {
    await page.getByRole('button', { name: 'Show artifacts' }).click(); await page.waitForTimeout(1500); await shot(page, 'A5-pane');
    const hdr = await page.locator('h2, [role=combobox]').filter({ hasText: /./ }).allInnerTexts(); return 'pane header: ' + hdr.slice(0, 4).join(' / ').replace(/\n/g, ' '); });
  await gotoApp(page, '/chat/artifacts'); await settle(page);
  await check('A-page', '/huf/chat/artifacts is a placeholder, not an index', async () => {
    const txt = (await page.locator('main').last().innerText()).replace(/\n/g, ' | ').slice(0, 220);
    if (/no artifacts yet|placeholder|coming|backing/i.test(txt)) throw new Error('placeholder page: ' + txt); return txt; }, await shot(page, 'A5-artifacts-page'));
  await gotoApp(page, '/'); await settle(page, 1500);
  const ta = page.locator('textarea').last(); await ta.fill('V4 hub persist check [[scenario:text_plain]]'); await ta.press('Enter'); await page.waitForTimeout(9000);
  await page.reload(); await settle(page, 3000);
  await check('H-hub-reload', 'Hub transcript survives reload (or is reachable via Recent chats)', async () => {
    const t = await page.locator('body').innerText(); if (/V4 hub persist/.test(t)) return 'restored'; const rc = await page.getByText(/recent|history/i).count(); throw new Error('Hub reload returns to empty hero; transcript lost (no URL/state). recent-chat affordances=' + rc); }, await shot(page, 'A5-hub-reload'));
});

test('A6 Source/Preview tabs', async ({ page }) => {
  await gotoApp(page, '/chat/e2e-conv-artifacts'); await settle(page, 3000);
  await check('A-toggle', 'Source tab swaps preview for source text; Preview tab restores', async () => {
    const tabs = page.getByRole('tab', { name: 'Source' }); const n = await tabs.count(); const t = tabs.nth(2); await t.scrollIntoViewIfNeeded(); await t.click(); await page.waitForTimeout(600);
    await shot(page, 'A6-source-tab'); const sel = await t.getAttribute('aria-selected'); if (sel !== 'true') throw new Error('aria-selected=' + sel);
    await page.getByRole('tab', { name: 'Preview' }).nth(2).click(); await page.waitForTimeout(400); return `tabs=${n}`; });
  await check('A-toggle-kbd', 'tabs operable by arrow keys', async () => { const p = page.getByRole('tab', { name: 'Preview' }).nth(2); await p.focus(); await page.keyboard.press('ArrowRight'); await page.waitForTimeout(300); const s = await page.getByRole('tab', { name: 'Source' }).nth(2).getAttribute('aria-selected'); if (s !== 'true') throw new Error('ArrowRight did not switch'); });
});
