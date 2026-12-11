import { test, expect } from '@playwright/test';
import { goto, waitForContent, mockOfflineApis } from './helpers';

test.describe('Integrations, Knowledge & MCP', () => {
  test.beforeEach(async ({ page }) => {
    await mockOfflineApis(page);
  });

  test('integrations page renders', async ({ page }) => {
    await goto(page, '/integrations');
    await waitForContent(page);
    // IntegrationSettingsListingPage has no PageFrame title/subtitle band —
    // its filter bar's search input is the reliable, unambiguous marker
    // that this page (kind: 'integrations') rendered.
    await expect(page.getByPlaceholder('Search integrations...')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'No integrations' })).toBeVisible();
  });

  test('integration services page renders', async ({ page }) => {
    await goto(page, '/integration-services');
    await waitForContent(page);
    await expect(page.getByPlaceholder('Search services...')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'No integration services' })).toBeVisible();
  });

  test('knowledge sources page renders', async ({ page }) => {
    // The library list reads a { items, total, has_more, summary } payload;
    // the generic `message: []` method mock has no `items`, which crashed the page.
    await page.route('**/api/method/huf.ai.knowledge.api.library.get_library**', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          message: {
            items: [],
            total: 0,
            has_more: false,
            summary: { total: 0, ready: 0, updating: 0, attention: 0, empty: 0, broken: 0, paused: 0 },
          },
        }),
      }),
    );
    await goto(page, '/knowledge');
    await waitForContent(page);
    await expect(page.getByPlaceholder('Search knowledge sources...')).toBeVisible();
    await expect(page.getByText('Teach your agents with your own documents.')).toBeVisible();
  });

  test('mcp servers page renders', async ({ page }) => {
    await goto(page, '/mcp');
    await waitForContent(page);
    // "MCP servers" (page title, exact) and "No MCP servers" (empty-state
    // heading) both match a loose heading query — pin the page title.
    await expect(page.getByRole('heading', { name: 'MCP servers', exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'No MCP servers', exact: true })).toBeVisible();
  });
});
