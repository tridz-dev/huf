import { test as setup, expect } from '@playwright/test';
import { SITE_ORIGIN } from './helpers';

setup('login', async ({ request }) => {
  const res = await request.post(`${SITE_ORIGIN}/api/method/login`, {
    data: { usr: process.env.HUF_E2E_USER || 'Administrator', pwd: process.env.HUF_E2E_PASS || '' },
  });
  expect(res.status(), 'login failed: set HUF_E2E_USER / HUF_E2E_PASS').toBe(200);
  await request.storageState({ path: '.auth/decision-user.json' });
});
