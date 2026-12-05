/** Cross-engine smoke test (WebKit and Firefox): the core screens render and work. */
import { expect, test } from '@playwright/test';
import { mockApi } from './mock-api';

test('sign-in, chat and customization render in this engine', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await mockApi(page, { signedOut: true });
  await page.goto('/login');
  await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();

  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await mockApi(page);
  await page.goto('/chat/conv-1');
  await expect(page.getByRole('article', { name: 'Answer' })).toContainText('no physical collateral');

  await page.goto('/admin/customization?section=colors');
  await expect(page.getByRole('heading', { level: 1, name: 'Customization' })).toBeVisible();
  await expect(page.getByText('Every pair meets WCAG AA contrast.')).toBeVisible();

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  expect(errors).toEqual([]);
});
