/**
 * The owner's copy of the organization's data: the "Your data" page
 * downloads one ZIP, shows the server's reason when it refuses, and is
 * offered only to people who may export. The archive's contents and the
 * server's rules are pinned in backend/tests/test_tenant_lifecycle.py.
 */
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';

/** The sections: in the sidebar, or behind the menu button on smaller screens. */
async function sections(page: Page) {
  const open = page.getByRole('button', { name: 'Open navigation' });
  const nav = page.getByRole('navigation', { name: 'Sections', exact: true });
  // Wait for the app shell: before it renders, neither is there to decide by.
  await expect.poll(async () => (await open.isVisible()) || (await nav.first().isVisible()), { timeout: 30_000 }).toBe(true);
  if (await open.isVisible()) await open.click();
  return nav.last();
}

test('the owner downloads a copy of the organization’s data', async ({ page }) => {
  const state = await mockApi(page, { role: 'admin' });
  await page.goto('/admin');
  await (await sections(page)).getByRole('link', { name: 'Your data' }).click();
  await expect(page.getByRole('heading', { name: 'Your data', level: 1 })).toBeVisible();
  await expect(page.getByText('Every original file as it was uploaded, with its details and knowledge base.')).toBeVisible();
  await expect(page.getByText(/Never included: passwords/)).toBeVisible();

  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download your data' }).click();
  expect((await download).suggestedFilename()).toBe('novera-export-acme-lending-2026-11-20.zip');
  await expect(page.getByText('Saved novera-export-acme-lending-2026-11-20.zip')).toBeVisible();
  expect(state.exports).toBe(1);
  expect(state.unhandled).toEqual([]);
});

test('a refused download says why', async ({ page }) => {
  const state = await mockApi(page, { role: 'admin', exportsLeft: 0 });
  await page.goto('/admin/data');
  await page.getByRole('button', { name: 'Download your data' }).click();
  await expect(page.getByText('At most 5 exports a day; try again tomorrow')).toBeVisible();
  expect(state.exports).toBe(0);
  expect(state.unhandled).toEqual([]);
});

test('members are not offered the download', async ({ page }) => {
  await mockApi(page, { role: 'member' });
  await page.goto('/chat');
  const nav = await sections(page);
  await expect(nav.getByRole('link', { name: 'Chat' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Your data' })).toHaveCount(0);
});
