/**
 * Platform accounts run Novera itself and hold no access inside any
 * organization: every organization page shows an explanation instead.
 */
import { expect, test } from '@playwright/test';
import { mockApi } from './mock-api';

for (const path of ['/chat', '/documents', '/admin/users', '/admin/evaluation']) {
  test(`a platform account sees no organization data at ${path}`, async ({ page }) => {
    await mockApi(page, { role: 'platform' });
    await page.goto(path);
    await expect(page.getByText('Platform account', { exact: true })).toBeVisible();
    await expect(page.getByText(/no access to any organization/i)).toBeVisible();
    await expect(page.getByRole('link', { name: 'Documents' })).toHaveCount(0);
  });
}

test('a platform account can still open its profile', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto('/profile');
  await expect(page.getByText('Platform account', { exact: true })).toHaveCount(0);
  await expect(page.getByText('Platform administrator').first()).toBeVisible();
});
