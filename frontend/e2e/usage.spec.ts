/**
 * Usage metering (phase 6h): an organization's admins see their model tokens
 * and requests, with a cost only for calls made with their own provider keys;
 * platform staff see every organization's usage with every estimated cost.
 */
import { expect, test } from '@playwright/test';
import { mockApi } from './mock-api';
import { ACME } from './mock-platform';

test('an admin sees consumption by feature, with cost only for their own keys', async ({ page }) => {
  await mockApi(page, { role: 'admin' });
  await page.goto('/admin/usage');
  await expect(page.getByRole('heading', { name: 'Consumption' })).toBeVisible();
  await expect(page.getByText('Own-key cost')).toBeVisible();
  await expect(page.getByText('508 calls with your keys')).toBeVisible();
  // Novera's own models show no cost to the tenant.
  const answers = page.getByRole('row', { name: /Answers/ });
  await expect(answers.getByRole('cell').last()).toHaveText('—');
  await expect(page.getByRole('row', { name: /Document indexing/ }).getByRole('cell').last()).toHaveText('$0.03');
  // The new rate limit is listed with the others.
  await expect(page.getByText('Answers at once · across the organization')).toBeVisible();
});

test('the period changes what is asked for, and the chart has a table view', async ({ page }) => {
  await mockApi(page, { role: 'admin' });
  await page.goto('/admin/usage');
  await expect(page.getByRole('heading', { name: 'Consumption' })).toBeVisible();
  const asked = page.waitForRequest((r) => r.url().includes('/organization/usage') && r.url().includes('days=7'));
  await page.getByRole('radio', { name: '7 days' }).click();
  await asked;
  await expect(page.getByRole('list', { name: 'Tokens per day' }).getByRole('listitem')).toHaveCount(7);

  await page.getByRole('button', { name: 'Show as table' }).click();
  await expect(page.getByRole('columnheader', { name: 'Day' })).toBeVisible();
  await expect(page.getByRole('row', { name: /Fri 20 Nov/ })).toBeVisible();
});

test('the platform overview ranks organizations by usage and links to each', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto('/platform');
  const row = page.getByRole('row', { name: /Acme Lending/ });
  await expect(row).toBeVisible();
  await expect(row.getByRole('cell').nth(1)).toHaveText('$1.94');
  await expect(page.getByText(/412 calls used a model without a configured price/)).toBeVisible();
  await row.getByRole('link', { name: 'Acme Lending' }).click();
  await expect(page).toHaveURL(new RegExp(`/platform/organizations/${ACME}$`));
});

test('platform staff see an organization’s consumption with every cost', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${ACME}`);
  await page.getByRole('tab', { name: 'Consumption' }).click();
  await expect(page.getByText('Estimated cost')).toBeVisible();
  await expect(page.getByRole('row', { name: /Answers/ }).getByRole('cell').last()).toHaveText('$1.84');
  await expect(page.getByText(/412 calls used a model without a configured price/)).toBeVisible();
});

test('the concurrent-answers limit can be set per organization', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${ACME}`);
  const box = page.getByLabel('Answers at once across all servers');
  await expect(box).toBeVisible();
  await box.fill('4');
  await page.locator('form').filter({ has: box }).getByRole('button', { name: 'Save' }).click();
  await expect.poll(() => state.platform.organizations.find((o) => o.id === ACME)?.overrides).toEqual({ chat_concurrent: 4 });
});
