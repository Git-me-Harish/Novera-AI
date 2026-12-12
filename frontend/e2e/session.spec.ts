/**
 * The session in the browser: no token is kept where page scripts can read
 * it across loads. The access token lives in memory; the refresh token is an
 * HttpOnly cookie (implied by the mock) exchanged on every page load. The
 * server's rules are pinned in backend/tests/test_sessions.py.
 */
import { expect, test, type Page } from '@playwright/test';
import { FAKE_TOKEN, mockApi } from './mock-api';

const CHAT_HEADING = { level: 1, name: 'What would you like to know?' } as const;

/** Everything page scripts could read from storage. */
const storedValues = (page: Page) =>
  page.evaluate(() => [localStorage, sessionStorage].flatMap((store) =>
    Object.keys(store).map((key) => `${key}=${store.getItem(key)}`)));

async function accountMenu(page: Page) {
  // The shell renders once the session is restored; only then is it known
  // whether the navigation sits behind a menu button (smaller screens).
  await page.getByRole('main').waitFor();
  const open = page.getByRole('button', { name: 'Open navigation' });
  if (await open.isVisible()) await open.click();
  await page.getByRole('button', { name: /^Account: / }).last().click();
  return page.getByRole('menu');
}

test('signing in keeps no token in page storage', async ({ page }) => {
  await mockApi(page, { signedOut: true });
  await page.goto('/login');
  await page.getByLabel('Email').fill('maya.rao@acme.example');
  await page.getByLabel('Password', { exact: true }).fill('correct horse');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', CHAT_HEADING)).toBeVisible();

  const stored = await storedValues(page);
  expect(stored.filter((entry) => entry.includes(FAKE_TOKEN) || /token/i.test(entry.split('=')[0]))).toEqual([]);
});

test('a page load stays signed in by exchanging the session for a fresh token', async ({ page }) => {
  const state = await mockApi(page, { role: 'member' });
  await page.goto('/chat');
  await expect(page.getByRole('heading', CHAT_HEADING)).toBeVisible();
  const before = state.refreshes;
  expect(before).toBeGreaterThan(0);
  await page.reload();
  await expect(page.getByRole('heading', CHAT_HEADING)).toBeVisible();
  expect(state.refreshes).toBeGreaterThan(before);
  expect(state.unhandled).toEqual([]);
});

test('tokens left in storage by an older version are removed', async ({ page }) => {
  await mockApi(page, { role: 'member' });
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('seeded')) {
      sessionStorage.setItem('seeded', '1');
      localStorage.setItem('access_token', 'old-access');
      localStorage.setItem('refresh_token', 'old-refresh');
    }
  });
  await page.goto('/chat');
  await expect(page.getByRole('heading', CHAT_HEADING)).toBeVisible();
  expect(await page.evaluate(() => [localStorage.getItem('access_token'), localStorage.getItem('refresh_token')]))
    .toEqual([null, null]);
});

test('without a session a page load goes to sign-in', async ({ page }) => {
  const state = await mockApi(page, { role: 'member' });
  await page.goto('/chat');
  await expect(page.getByRole('heading', CHAT_HEADING)).toBeVisible();
  state.signedIn = false; // the session expired or was ended elsewhere
  await page.goto('/conversations');
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();
});

test('signing out in one tab signs out the others', async ({ context }) => {
  const first = await context.newPage();
  const second = await context.newPage();
  const firstState = await mockApi(first, { role: 'member' });
  await mockApi(second, { role: 'member' });
  await first.goto('/chat');
  await second.goto('/conversations');
  await expect(first.getByRole('heading', CHAT_HEADING)).toBeVisible();
  await expect(second.getByRole('heading', { level: 1 })).toBeVisible();

  const menu = await accountMenu(first);
  await menu.getByRole('menuitem', { name: 'Sign out' }).click();
  await expect(first).toHaveURL(/\/login/);
  expect(firstState.signedIn).toBe(false);
  await expect(second).toHaveURL(/\/login/);
  await expect(second.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();
});
