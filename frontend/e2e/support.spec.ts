/**
 * Support access, end to end in the browser: staff ask from the console, the
 * owner decides the level and duration, staff open a session that shows only
 * what the level allows, and the owner can see and revoke it. The server's
 * rules are pinned in backend/tests/test_support_access.py; these tests pin
 * what each side sees.
 */
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';
import { ACME, GLOBEX } from './mock-platform';

/** The sections: in the sidebar, or behind the menu button on smaller screens. */
async function sections(page: Page) {
  const open = page.getByRole('button', { name: 'Open navigation' });
  if (await open.isVisible()) await open.click();
  return page.getByRole('navigation', { name: 'Sections', exact: true }).last();
}

test('the owner approves a request at the level and for the time they choose', async ({ page }) => {
  const state = await mockApi(page, { role: 'admin' });
  await page.goto('/admin/support');
  await expect(page.getByRole('heading', { name: 'Support access', level: 1 })).toBeVisible();
  await expect(page.getByText(/Never: chat, members’ conversations/)).toBeVisible();

  await expect(page.getByText('Ticket 4821: answers about group loans cite the wrong policy page.')).toBeVisible();
  // Asked for Edit; the owner grants View only.
  await page.getByRole('radio', { name: 'View' }).first().click();
  await page.getByRole('button', { name: 'Approve' }).click();
  await expect(page.getByText(/dana\.support@novera\.example has view access for 8 hours/)).toBeVisible();

  const dana = state.platform.grants.find((g) => g.id === 'grant-dana')!;
  expect(dana.status).toBe('approved');
  expect(dana.level).toBe('view');
  expect(dana.decided_by_email).toBe('maya.rao@acme.example');
  expect(state.unhandled).toEqual([]);
});

test('the owner can decline a request and revoke access at any time', async ({ page }) => {
  const state = await mockApi(page, { role: 'admin' });
  await page.goto('/admin/support');
  await page.getByRole('button', { name: 'Decline' }).click();
  await expect(page.getByText('Request declined')).toBeVisible();
  expect(state.platform.grants.find((g) => g.id === 'grant-dana')!.status).toBe('denied');

  await page.getByRole('button', { name: 'Revoke now' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Revoke' }).click();
  await expect(page.getByText('ops@novera.example no longer has access')).toBeVisible();
  expect(state.platform.grants.find((g) => g.id === 'grant-ops')!.status).toBe('revoked');
  expect(state.unhandled).toEqual([]);
});

test('administrators are told whenever Novera support has access', async ({ page }) => {
  await mockApi(page, { role: 'admin' });
  await page.goto('/admin');
  await expect(page.getByText('Novera support has access')).toBeVisible();
  await expect(page.getByText(/ops@novera\.example \(View, until/)).toBeVisible();
  await page.getByRole('link', { name: 'Manage' }).click();
  await expect(page).toHaveURL(/\/admin\/support$/);
});

test('members never see support access', async ({ page }) => {
  const state = await mockApi(page, { role: 'member' });
  await page.goto('/chat');
  await expect(page.getByText('Novera support has access')).toHaveCount(0);
  expect(state.unhandled.filter((key) => key.includes('support'))).toEqual([]);
});

test('staff ask an organization’s owners for access from its Support tab', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform', platformRoles: ['platform_support'] });
  await page.goto(`/platform/organizations/${ACME}`);
  await page.getByRole('tab', { name: 'Support' }).click();
  // This person already has access here, so a second request is not offered.
  await expect(page.getByText('You already have access here.')).toBeVisible();
  // Support staff cannot use emergency access.
  await expect(page.getByRole('button', { name: 'Emergency access' })).toHaveCount(0);

  state.platform.grants = state.platform.grants.filter((g) => g.id !== 'grant-ops');
  await page.reload();
  await page.getByRole('tab', { name: 'Support' }).click();
  const send = page.getByRole('button', { name: 'Send request' });
  await page.getByLabel('Why you need access').fill('Short');
  await expect(send).toBeDisabled();
  await page.getByLabel('Why you need access').fill('Ticket 4900: the policy PDF will not reprocess.');
  await page.getByRole('radio', { name: 'Edit' }).click();
  await send.click();
  await expect(page.getByText('Request sent. The owner was emailed')).toBeVisible();
  const created = state.platform.grants[0];
  expect(created).toMatchObject({ status: 'pending', requested_level: 'edit', requested_hours: 4, organization_id: ACME });
  await expect(page.getByText('Your request is waiting for the owner.')).toBeVisible();
});

test('a suspended organization cannot be asked for access', async ({ page }) => {
  await mockApi(page, { role: 'platform' });
  await page.goto(`/platform/organizations/${GLOBEX}`);
  await page.getByRole('tab', { name: 'Support' }).click();
  await expect(page.getByText('A suspended organization cannot grant support access.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Emergency access' })).toHaveCount(0);
});

test('a View session sees the organization read-only and nothing beyond it', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto('/platform/support');
  await expect(page.getByText('Ticket 4702: check the branding import.')).toBeVisible();
  await page.getByRole('button', { name: 'Open session' }).click();

  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByText('Support session · Acme Lending')).toBeVisible();
  await expect(page.getByText(/View access until .* changes are refused/)).toBeVisible();

  const nav = await sections(page);
  await expect(nav.getByRole('link', { name: 'Documents' })).toBeVisible();
  for (const hidden of ['Chat', 'Conversations', 'Support access']) {
    await expect(nav.getByRole('link', { name: hidden, exact: true })).toHaveCount(0);
  }
  await page.keyboard.press('Escape');

  // The pages that are open show no way to change anything.
  await page.goto('/admin/members');
  await expect(page.getByText('maya.rao@acme.example').first()).toBeVisible();
  await expect(page.getByRole('button', { name: /Invite/ })).toHaveCount(0);
  await page.goto('/documents');
  await expect(page.getByRole('button', { name: /Upload/ })).toHaveCount(0);

  // Chat, conversations and the console are out of reach while the session lasts.
  for (const path of ['/chat', '/conversations', '/platform/organizations']) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/admin$/);
  }
  expect(state.unhandled.filter((key) => key.startsWith('POST'))).toEqual([]);

  // Ending the session returns to the console as staff.
  await page.getByRole('button', { name: 'End session' }).click();
  await expect(page).toHaveURL(/\/platform\/support$/);
  await expect(page.getByText('Support session · Acme Lending')).toHaveCount(0);
});

test('a revoked session ends at the next request', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  await page.goto('/platform/support');
  await page.getByRole('button', { name: 'Open session' }).click();
  await expect(page.getByText('Support session · Acme Lending')).toBeVisible();

  state.platform.grants.find((g) => g.id === 'grant-ops')!.status = 'revoked';
  await page.goto('/admin/audit');
  await expect(page).toHaveURL(/\/platform/);
  await expect(page.getByText('Support session · Acme Lending')).toHaveCount(0);
});

test('a platform owner can use emergency access, view only, with the owners told', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  state.platform.grants = state.platform.grants.filter((g) => g.id !== 'grant-ops');
  await page.goto(`/platform/organizations/${ACME}`);
  await page.getByRole('tab', { name: 'Support' }).click();
  await page.getByRole('button', { name: 'Emergency access' }).click();

  const dialog = page.getByRole('dialog');
  const grant = dialog.getByRole('button', { name: 'Grant emergency access' });
  await dialog.getByLabel('The incident').fill('Outage');
  await expect(grant).toBeDisabled();
  await dialog.getByLabel('The incident').fill('Incident 77: every answer fails for this organization.');
  await grant.click();

  await expect(page).toHaveURL(/\/platform\/support$/);
  await expect(page.getByText('Emergency access granted. The owner was emailed')).toBeVisible();
  expect(state.platform.grants[0]).toMatchObject({ status: 'approved', break_glass: true, level: 'view' });
  await expect(page.getByText('Emergency').first()).toBeVisible();
});

test('an Edit session can correct documents and settings, still without chat or people', async ({ page }) => {
  const state = await mockApi(page, { role: 'platform' });
  state.platform.grants.find((g) => g.id === 'grant-ops')!.level = 'edit';
  await page.goto('/platform/support');
  await page.getByRole('button', { name: 'Open session' }).click();
  await expect(page.getByText(/Edit access until/)).toBeVisible();

  await page.goto('/documents');
  await expect(page.getByRole('button', { name: /Upload/ }).first()).toBeVisible();
  await page.goto('/admin/members');
  await expect(page.getByText('maya.rao@acme.example').first()).toBeVisible();
  await expect(page.getByRole('button', { name: /Invite/ })).toHaveCount(0);
  await page.goto('/chat');
  await expect(page).toHaveURL(/\/admin$/);
});
