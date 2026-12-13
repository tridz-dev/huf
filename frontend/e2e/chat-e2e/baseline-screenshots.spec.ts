import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test, expect, login, gotoApp, setScheme, type Scheme } from './helpers';
import type { Page } from '@playwright/test';

// Baseline screenshot capture (not an assertion suite): light+dark x 1440x900 + 400x860.
// Output: CHAT_E2E_SHOT_DIR (default: Track evidence/before/inapp). Files: NN-state-theme-width.png
const OUT = process.env.CHAT_E2E_SHOT_DIR ||
  `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/before/inapp`;
const FILES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../huf/testing/fixtures/files');
const SIZES = [{ w: 1440, h: 900 }, { w: 400, h: 860 }];
const SCHEMES: Scheme[] = ['light', 'dark'];

const LONG_DRAFT = [
  'Here is a long multi-line draft that I have not sent yet.',
  '', '1. First, summarise the attached image.', '2. Then compare it with the regional report.',
  '3. List any risks, with owners and dates, as a table.', '',
  'Please keep the answer under 300 words, and call out anything that looks wrong.',
  'Also: double check the totals, the units, and the date range.',
  'And finally, propose three follow-up questions I should ask the team.',
].join('\n');

async function settle(page: Page, ms = 1200) {
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForTimeout(ms);
}

async function openRailIfHidden(page: Page) {
  if (await page.getByRole('button', { name: /^Recents/ }).isVisible().catch(() => false)) return;
  const toggles = [
    page.getByRole('button', { name: /expand conversation rail|open conversation rail|toggle sidebar|open sidebar/i }),
    page.locator('[data-sidebar="trigger"]'),
  ];
  for (const t of toggles) {
    if (await t.first().isVisible().catch(() => false)) { await t.first().click(); await page.waitForTimeout(600); return; }
  }
  // first button in the page header area (the sidebar-panel icon)
  await page.locator('button').first().click().catch(() => {});
  await page.waitForTimeout(600);
}

for (const scheme of SCHEMES) {
  for (const size of SIZES) {
    test(`baseline ${scheme} ${size.w}px`, async ({ page }) => {
      test.setTimeout(420_000);
      fs.mkdirSync(OUT, { recursive: true });
      await page.setViewportSize({ width: size.w, height: size.h });
      await setScheme(page, scheme);
      await login(page);
      const failures: string[] = [];
      const shot = async (nn: string, state: string, fn: () => Promise<void>) => {
        const name = `${nn}-${state}-${scheme}-${size.w}.png`;
        try {
          await fn();
          await page.screenshot({ path: path.join(OUT, name) });
        } catch (e) {
          failures.push(`${name}: ${String(e).split('\n')[0]}`);
          await page.screenshot({ path: path.join(OUT, `FAILED-${name}`) }).catch(() => {});
        }
      };
      const open = async (route: string) => { await gotoApp(page, route); await settle(page); };

      await shot('01', 'chat-home-empty', async () => { await open('/chat/new'); });
      await shot('02', 'rail-recents-pins', async () => {
        await open('/chat/e2e-conv-pinned-1');
        await openRailIfHidden(page);
        await expect(page.getByRole('button', { name: /^Recents/ })).toBeVisible();
      });
      await shot('03', 'populated-conversation', async () => { await open('/chat/e2e-conv-populated'); });
      await shot('04', 'long-conversation-scrolled', async () => {
        await open('/chat/e2e-conv-long');
        await page.evaluate(() => {
          const els = Array.from(document.querySelectorAll<HTMLElement>('*')).filter(
            (el) => el.scrollHeight > el.clientHeight + 400 && /auto|scroll/.test(getComputedStyle(el).overflowY));
          els.forEach((el) => { el.scrollTop = Math.floor(el.scrollHeight / 2); });
        });
        await settle(page, 800);
      });
      await shot('05', 'tool-call-collapsed', async () => { await open('/chat/e2e-conv-tools'); await expect(page.getByText(/Ran 2 tools/)).toBeVisible(); });
      await shot('06', 'tool-call-expanded', async () => {
        await open('/chat/e2e-conv-tools');
        await page.getByText(/Ran 2 tools/).click();
        await expect(page.getByText('test_deterministic_add').first()).toBeVisible();
        await settle(page, 500);
      });
      await shot('07', 'approval-pending', async () => {
        await open('/chat/e2e-conv-tools');
        const card = page.getByTestId('tool-confirmation-card');
        await expect(card).toBeVisible();
        await card.scrollIntoViewIfNeeded();
      });
      await shot('08', 'failed-run', async () => { await open('/chat/e2e-conv-failed'); });
      await shot('09', 'rich-markdown-reply', async () => { await open('/chat/e2e-conv-rich'); });
      await shot('10', 'artifact-open-pane', async () => {
        await open('/chat/e2e-conv-artifacts');
        const chip = page.getByRole('button', { name: 'fibonacci.py' }).last();
        await chip.scrollIntoViewIfNeeded();
        await chip.click();
        await settle(page, 1500);
        // Mermaid loads lazily and re-renders on a theme flip: wait for it instead of a fixed delay.
        await page.getByText('Rendering diagram').first().waitFor({ state: 'detached', timeout: 20_000 }).catch(() => {});
        await settle(page, 300);
      });
      await shot('11', 'composer-long-draft-attachment', async () => {
        await open('/chat/e2e-conv-populated');
        await page.locator('input[type="file"]').first().setInputFiles(path.join(FILES, 'e2e-image.png'));
        await page.waitForTimeout(1500);
        await page.locator('textarea').last().fill(LONG_DRAFT);
        await settle(page, 500);
      });
      await shot('12', 'hub-page', async () => { await open('/'); });
      await shot('13', 'ui-chat-mount', async () => { await open('/ui/chat/e2e-conv-populated'); });
      await shot('14', 'project-view', async () => {
        await open('/chat/projects');
        await page.getByText('E2E Alpha Project').first().click();
        await expect(page).toHaveURL(/\/chat\/projects\/.+/);
        await settle(page);
      });
      await shot('15', 'agent-picker-open', async () => {
        await open('/chat/e2e-conv-populated');
        // header agent switcher (ChatAgentPicker is not mounted anywhere at this baseline)
        await page.getByRole('button', { name: /E2E Assistant/ }).first().click();
        await expect(page.getByPlaceholder('Search agents')).toBeVisible();
        await page.waitForTimeout(400);
      });
      await shot('16', 'message-hover-actions', async () => {
        await open('/chat/e2e-conv-populated');
        const copy = page.getByRole('button', { name: 'Copy response' }).nth(1);
        await copy.scrollIntoViewIfNeeded();
        const turn = copy.locator('xpath=ancestor::*[contains(@class,"group")][1]');
        const box = await (await turn.count() ? turn.first() : copy).boundingBox();
        if (box) await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
        await page.waitForTimeout(500);
      });

      expect(failures, failures.join('\n')).toEqual([]);
    });
  }
}
