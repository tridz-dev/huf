import { test, expect } from '@playwright/test';
import { openPage, shot } from './helpers';

// Screenshot matrix: every decision page at 1440 and 400 px, light and midnight.
const PAGES = ['/decision-models', '/decision-models/setup', '/decisions', '/decisions/new',
  '/decision-policies', '/decision-evals'];
const VIEWPORTS = [{ w: 1440, h: 900 }, { w: 400, h: 860 }];
const THEMES = ['light', 'midnight'];

for (const vp of VIEWPORTS) {
  for (const theme of THEMES) {
    test(`screens ${vp.w}px ${theme}`, async ({ page }, info) => {
      await page.setViewportSize({ width: vp.w, height: vp.h });
      await page.addInitScript((t) => {
        try { localStorage.setItem('theme', t); } catch { /* ignore */ }
        document.documentElement.setAttribute('data-theme', t);
      }, theme);
      for (const p of PAGES) {
        await openPage(page, p);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
        expect(overflow, `horizontal overflow on ${p} at ${vp.w}px`).toBeFalsy();
        await shot(page, info, `${p.replace(/\W+/g, '_')}-${vp.w}-${theme}`);
      }
    });
  }
}
