/**
 * One account in several organizations, in the browser: switching between
 * them, losing access to one mid-session, and accepting an invitation to an
 * existing account. The server's rules are pinned in
 * backend/tests/test_memberships.py; these tests pin what the person sees.
 */
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';
import { OTHER_ORG_ID } from './fixtures';

/** The account menu: in the sidebar, or behind the menu button on smaller screens. */
async function accountMenu(page: Page) {
  // The shell renders once the session is restored; only then is it known
  // whether the navigation sits behind a menu button (smaller screens).
  await page.getByRole('main').waitFor();
  const open = page.getByRole('button', { name: 'Open navigation' });
  if (await open.isVisible()) await open.click();
  await page.getByRole('button', { name: /^Account: / }).last().click();
  return page.getByRole('menu');
}

test('someone in two organizations switches between them from the account menu', async ({ page }) => {
  const state = await mockApi(page, { role: 'admin', twoOrganizations: true });
  await page.goto('/conversations');
  const menu = await accountMenu(page);
  await expect(menu.getByRole('menuitemradio', { name: 'Acme Lending' })).toHaveAttribute('aria-checked', 'true');
  await menu.getByRole('menuitemradio', { name: 'Riverside Credit' }).click();

  // A full page load into the other organization, acting as its member.
  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.getByRole('heading', { name: 'What would you like to know?' })).toBeVisible();
  await expect.poll(() => state.acting).toBe(OTHER_ORG_ID);
  await expect.poll(() => page.evaluate(() => localStorage.getItem('novera:organization'))).toBe(OTHER_ORG_ID);
  const again = await accountMenu(page);
  await expect(again.getByRole('menuitemradio', { name: 'Riverside Credit' })).toHaveAttribute('aria-checked', 'true');
  expect(state.unhandled).toEqual([]);
});

test('someone in one organization sees no switcher', async ({ page }) => {
  await mockApi(page, { role: 'member' });
  await page.goto('/chat');
  const menu = await accountMenu(page);
  await expect(menu.getByRole('menuitemradio', { name: 'Acme Lending' })).toHaveCount(0);
  await expect(menu.getByRole('menuitem', { name: 'Profile & security' })).toBeVisible();
});

test('a membership that ends mid-session closes the workspace and offers the other organization', async ({ page }) => {
  const state = await mockApi(page, { role: 'admin', twoOrganizations: true });
  await page.goto('/conversations');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();

  state.membershipEnded = true;
  await page.goto('/conversations');
  await expect(page.getByRole('heading', { name: 'This organization is not available' })).toBeVisible();
  await expect(page.getByText('Your access to Acme Lending was deactivated')).toBeVisible();

  await page.getByRole('button', { name: 'Continue in Riverside Credit' }).click();
  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.getByRole('heading', { name: 'This organization is not available' })).toHaveCount(0);
  expect(state.acting).toBe(OTHER_ORG_ID);
  expect(state.unhandled).toEqual([]);
});

test('with no other organization, the only way on is to sign out', async ({ page }) => {
  await mockApi(page, { role: 'member', membershipEnded: true });
  await page.goto('/chat');
  await expect(page.getByRole('heading', { name: 'This organization is not available' })).toBeVisible();
  await expect(page.getByRole('button', { name: /Continue in/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page).toHaveURL(/\/login$/);
});

test('an invitation to an existing account is accepted signed in, without a new password', async ({ page }) => {
  const state = await mockApi(page, { role: 'member', invitationToExistingAccount: true });
  await page.goto('/accept-invite?token=invitation-token-for-arjun-0000000000');
  await expect(page.getByRole('heading', { name: 'Join Riverside Credit' })).toBeVisible();
  await expect(page.getByText(/Your access ends on/)).toBeVisible();
  await expect(page.getByLabel('Password', { exact: true })).toHaveCount(0);

  await page.getByRole('button', { name: 'Join Riverside Credit' }).click();
  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.getByText('You joined Riverside Credit.')).toBeVisible();
  expect(state.acting).toBe(OTHER_ORG_ID);
  expect(state.joined).toEqual([OTHER_ORG_ID]);
  expect(state.unhandled).toEqual([]);
});

test('signed out, an invitation to an existing account asks to sign in first and comes back', async ({ page }) => {
  await mockApi(page, { role: 'member', signedOut: true, invitationToExistingAccount: true });
  await page.goto('/accept-invite?token=invitation-token-for-arjun-0000000000');
  await page.getByRole('button', { name: 'Sign in to accept' }).click();
  await expect(page).toHaveURL(/\/login$/);
  // Signing in returns to the invitation (the mock now answers as signed in).
  await page.getByLabel('Email').fill('arjun.mehta@acme.example');
  await page.getByLabel('Password', { exact: true }).fill('a-correct-password');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/accept-invite\?token=invitation-token-for-arjun/);
  await expect(page.getByRole('button', { name: 'Join Riverside Credit' })).toBeVisible();
});
