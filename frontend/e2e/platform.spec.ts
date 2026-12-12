/**
 * The platform console. Novera's staff work only there: they hold no access
 * inside any organization, so organization pages send them to the console;
 * organization accounts are refused at /platform. Each staff role sees only
 * the pages its permissions allow.
 */
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';
import { ACME, GLOBEX } from './mock-platform';

/** The console's sections: in the sidebar, or behind the menu button on smaller screens. */
async function sections(page: Page) {
  // The shell renders once the session is restored; only then is it known
  // whether the navigation sits behind a menu button (smaller screens).
  await page.getByRole('main').waitFor();
  const open = page.getByRole('button', { name: 'Open navigation' });
  if (await open.isVisible()) await open.click();
  return page.getByRole('navigation', { name: 'Sections', exact: true }).last();
}

for (const path of ['/chat', '/documents', '/admin/members', '/admin/evaluation']) {
  test(`a platform account is sent from ${path} to the console`, async ({ page }) => {
    const state = await mockApi(page, { role: 'platform' });
    await page.goto(path);
    await expect(page).toHaveURL(/\/platform$/);
    await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Documents' })).toHaveCount(0);
    expect(state.unhandled.filter((key) => !key.startsWith('GET /platform'))).toEqual([]);
  });
}

test('a platform account’s profile lives in the console', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto('/profile');
  await expect(page).toHaveURL(/\/platform\/profile$/);
  await expect(page.getByText('Novera staff').first()).toBeVisible();
  await expect(page.getByText('Platform owner').first()).toBeVisible();
});

for (const role of ['admin', 'member'] as const) {
  test(`an organization ${role} is refused at the console`, async ({ page }) => {
    const state = await mockApi(page, { role });
    await page.goto('/platform/organizations');
    await expect(page.getByText('Novera staff only')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Back to chat' })).toBeVisible();
    expect(state.unhandled.filter((key) => key.includes('/platform'))).toEqual([]);
  });
}

test('the overview shows counts and what needs attention', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto('/platform');
  await expect(page.getByText('1 active · 1 suspended')).toBeVisible();
  await expect(page.getByText('1 organization has no active owner')).toBeVisible();
  await expect(page.getByRole('link', { name: /Globex Credit/ })).toBeVisible();
});

test('organizations can be searched and filtered', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto('/platform/organizations');
  await expect(page.getByRole('link', { name: /Acme Lending/ })).toBeVisible();
  await expect(page.getByRole('link', { name: /Globex Credit/ })).toBeVisible();

  await page.getByRole('radio', { name: 'Suspended' }).click();
  await expect(page.getByRole('link', { name: /Acme Lending/ })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Globex Credit/ })).toBeVisible();

  await page.getByRole('radio', { name: 'All' }).click();
  await page.getByLabel('Search organizations').fill('acme');
  await expect(page.getByRole('link', { name: /Globex Credit/ })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Acme Lending/ })).toBeVisible();
});

test('creating an organization with an owner shows the one-time invitation link', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto('/platform/organizations');
  await page.getByRole('button', { name: 'New organization' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Display name').fill('Initech Finance');
  await expect(dialog.getByLabel('Short name')).toHaveValue('initech-finance');
  await dialog.getByLabel(/Owner's email/).fill('owner@initech.example');
  await dialog.getByLabel('Members').fill('abc');
  await expect(dialog.getByRole('button', { name: 'Create' })).toBeDisabled();
  await dialog.getByLabel('Members').fill('10');
  await dialog.getByRole('button', { name: 'Create' }).click();

  await expect(page.getByText('Share this link with owner@initech.example')).toBeVisible();
  await expect(page.getByLabel('Owner invitation link')).toHaveValue(/accept-invite\?token=/);
  await expect(page.getByRole('link', { name: /Initech Finance/ })).toBeVisible();
  const created = state.platform.organizations.find((o) => o.name === 'initech-finance');
  expect(created?.limits.max_users).toBe(10);
  expect(created?.limits.max_documents).toBeNull();
});

test('an organization can be suspended with a reason and reactivated', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${ACME}`);
  await page.getByRole('button', { name: 'Suspend' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('button', { name: 'Suspend' })).toBeDisabled();
  await dialog.getByLabel('Reason').fill('Security review');
  await dialog.getByRole('button', { name: 'Suspend' }).click();
  await expect(page.getByText('Reason: Security review')).toBeVisible();
  expect(state.platform.organizations.find((o) => o.id === ACME)?.status).toBe('suspended');

  await page.getByRole('button', { name: 'Reactivate' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Reactivate' }).click();
  await expect(page.getByText('Reason: Security review')).toHaveCount(0);
  expect(state.platform.organizations.find((o) => o.id === ACME)?.status).toBe('active');
});

test('deleting an organization needs its exact short name', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${GLOBEX}`);
  await page.getByRole('button', { name: 'Delete' }).click();
  const dialog = page.getByRole('dialog');
  const confirm = dialog.getByRole('button', { name: 'Delete permanently' });
  await dialog.getByRole('textbox').fill('Globex Credit');
  await expect(confirm).toBeDisabled();
  await dialog.getByRole('textbox').fill('globex-credit');
  await confirm.click();
  await expect(page).toHaveURL(/\/platform\/organizations$/);
  expect(state.platform.organizations.some((o) => o.id === GLOBEX)).toBe(false);
});

test('plan limits and request limits can be changed', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${ACME}`);
  const details = page.locator('form').filter({ has: page.getByLabel('Display name') });
  await details.getByLabel('Documents').fill('');
  await details.getByRole('button', { name: 'Save' }).click();
  await expect.poll(() => state.platform.organizations.find((o) => o.id === ACME)?.limits.max_documents).toBeNull();

  await page.getByLabel('Questions per minute').fill('120');
  await page.locator('form').filter({ has: page.getByLabel('Questions per minute') }).getByRole('button', { name: 'Save' }).click();
  await expect.poll(() => state.platform.organizations.find((o) => o.id === ACME)?.overrides).toEqual({ chat_per_minute: 120 });
});

test('owners: the last one cannot be removed; a member can be appointed; an owner can be invited', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${ACME}`);
  await page.getByRole('tab', { name: /Owners/ }).click();

  const maya = page.getByRole('listitem').filter({ hasText: 'maya.rao@acme.example' });
  await expect(maya.getByRole('button', { name: 'Remove' })).toBeDisabled();

  await page.getByRole('listitem').filter({ hasText: 'li.wei@acme.example' }).getByRole('button', { name: 'Make owner' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Make owner' }).click();
  await expect(page.getByText('li.wei@acme.example · last seen', { exact: false })).toBeVisible();
  expect(state.platform.organizations.find((o) => o.id === ACME)?.members.find((m) => m.id === 'u3')?.role).toBe('org_admin');

  await page.getByPlaceholder('owner@company.com').fill('second.owner@acme.example');
  await page.getByRole('button', { name: 'Invite owner' }).click();
  await expect(page.getByText('Share this link with second.owner@acme.example')).toBeVisible();
  await expect(page.getByRole('listitem').filter({ hasText: 'second.owner@acme.example' })).toBeVisible();
});

test('an organization’s activity shows only events about it', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${GLOBEX}`);
  await page.getByRole('tab', { name: 'Activity' }).click();
  await expect(page.getByText(/suspended organization/i)).toBeVisible();

  await page.goto(`/platform/organizations/${ACME}`);
  await page.getByRole('tab', { name: 'Activity' }).click();
  await expect(page.getByText(/suspended organization/i)).toHaveCount(0);
});

test('the platform audit log names the organization each event concerns', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto('/platform/audit');
  await expect(page.getByRole('heading', { name: 'Audit log' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'globex-credit' })).toBeVisible();
});

test('staff roles can be changed for others but never for yourself', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto('/platform/staff');
  const self = page.getByRole('group', { name: 'Platform roles for ops@novera.example' });
  await expect(page.getByText('nobody can change their own')).toBeVisible();
  await expect(self.getByRole('checkbox', { name: /Platform owner/ })).toBeChecked();
  await expect(self.getByRole('checkbox', { name: /Platform owner/ })).toBeDisabled();

  const dana = page.getByRole('group', { name: 'Platform roles for dana.support@novera.example' });
  await dana.getByLabel('Auditor').check();
  await page.getByRole('button', { name: 'Save roles' }).click();
  await expect.poll(() => state.platform.staff.find((s) => s.id === 'staff-2')?.roles).toEqual(['platform_support', 'platform_auditor']);
});

test('each staff role sees only the pages it allows', async ({ page }) => {
  await mockApi(page, { role: 'platform', platformRoles: ['platform_support'] });
  await page.goto('/platform');
  const nav = await sections(page);
  await expect(nav.getByRole('link', { name: 'Organizations' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Staff & roles' })).toHaveCount(0);
  await expect(nav.getByRole('link', { name: 'Audit log' })).toHaveCount(0);

  await page.goto('/platform/staff');
  await expect(page.getByText('Not part of your role')).toBeVisible();

  // Support reads organizations but cannot change them.
  await page.goto(`/platform/organizations/${ACME}`);
  await expect(page.getByRole('heading', { name: 'Acme Lending' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Suspend' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'Activity' })).toHaveCount(0);
});

test('an auditor reads organizations and the audit log but cannot change anything', async ({ page }) => {
  await mockApi(page, { role: 'platform', platformRoles: ['platform_auditor'] });
  await page.goto('/chat');
  await expect(page).toHaveURL(/\/platform$/);
  // Wait for the console itself: the redirect remounts the layout and its menu button.
  await expect(page.getByRole('heading', { name: 'Overview', level: 1 })).toBeVisible();
  const nav = await sections(page);
  await expect(nav.getByRole('link', { name: 'Audit log' })).toBeVisible();
  await page.goto('/platform/organizations');
  await expect(page.getByRole('link', { name: /Acme Lending/ })).toBeVisible();
  await expect(page.getByRole('button', { name: 'New organization' })).toHaveCount(0);
});
