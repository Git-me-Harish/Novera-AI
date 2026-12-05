/**
 * Behaviour: the flows people depend on, driven the way people use them.
 * Runs on every device project, so phone layouts are exercised too.
 */
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';
import { PRESETS } from '../src/theme/tokens';

/** Choose an option card by clicking its label, as people do (the radio itself is visually hidden). */
const pick = (page: Page, name: RegExp) => page.getByRole('radio', { name }).locator('xpath=ancestor::label[1]').click();

const isPhone = (page: Page) => (page.viewportSize()?.width ?? 1200) < 1024;

test.describe('sign-in', () => {
  test('validates on submit, then signs in and lands in chat', async ({ page }) => {
    await mockApi(page, { signedOut: true });
    await page.goto('/login');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByText('Enter your email.')).toBeVisible();
    await expect(page.getByText('Enter your password.')).toBeVisible();

    await page.getByLabel('Email').fill('maya.rao@acme.example');
    await page.getByLabel('Password', { exact: true }).fill('wrong-password');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByRole('alert')).toContainText(/incorrect/i);

    await page.getByLabel('Password', { exact: true }).fill('correct horse');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByRole('heading', { level: 1, name: 'What would you like to know?' })).toBeVisible();
  });
});

test.describe('chat', () => {
  test('asks a question, shows the working state, cites sources', async ({ page }) => {
    const state = await mockApi(page, { chatDelayMs: 2000 });
    await page.goto('/chat');
    const prompt = page.locator('#prompt');
    await prompt.fill('What collateral do we need for a group loan?');
    await prompt.press('Enter');

    await expect(page.getByRole('status').filter({ hasText: /searching your documents/i })).toBeVisible();
    const answer = page.getByRole('article', { name: 'Answer' });
    await expect(answer).toContainText('no physical collateral');
    await expect(page).toHaveURL(/\/chat\/conv-new$/);

    // A citation chip opens the matching source card.
    await answer.getByRole('button', { name: /^Source 2:/ }).first().click();
    const sources = page.getByRole('list', { name: 'Sources for this answer' });
    await expect(sources).toBeVisible();
    await expect(sources.getByRole('listitem').nth(1)).toContainText('Field Officer Handbook.docx');

    await expect(page.getByRole('button', { name: /what happens if a member misses two meetings/i })).toBeVisible();
    expect(state.unhandled).toEqual([]);
  });

  test('a verified answer says it was checked against its sources', async ({ page }) => {
    await mockApi(page);
    await page.goto('/chat/conv-1');
    const answer = page.getByRole('article', { name: 'Answer' });
    await expect(answer.getByText('Checked against 2 sources')).toBeVisible();
    await expect(answer.getByText(/statements? (was|were) removed/)).toHaveCount(0);
  });

  test('a corrected answer says what was removed', async ({ page }) => {
    await mockApi(page, {
      chatReply: {
        confidence: 'medium',
        grounding: { verdict: 'repaired', facts: 3, supported: 2, doubtful: 0, removed: 1, partial: false, sources_checked: 1 },
      },
    });
    await page.goto('/chat');
    await page.locator('#prompt').fill('What collateral do we need for a group loan?');
    await page.locator('#prompt').press('Enter');
    const answer = page.getByRole('article', { name: 'Answer' });
    await expect(answer.getByText('One statement was removed because the sources do not support it.')).toBeVisible();
    await expect(answer.getByText('Checked against 1 source')).toBeVisible();
  });

  test('a withdrawn answer is shown as not found, without a verification mark', async ({ page }) => {
    await mockApi(page, {
      chatReply: {
        answer: "I don't have enough information in the available company documents to answer that.",
        confidence: 'low',
        grounding: { verdict: 'ungrounded', facts: 2, supported: 0, removed: 2 },
      },
    });
    await page.goto('/chat');
    await page.locator('#prompt').fill('What is the interest rate on emergency loans?');
    await page.locator('#prompt').press('Enter');
    const answer = page.getByRole('article', { name: 'Answer' });
    await expect(answer.getByText('Not found in your documents')).toBeVisible();
    await expect(answer.getByText(/Checked against/)).toHaveCount(0);
  });

  test('starter prompts come from the organization’s documents', async ({ page }) => {
    await mockApi(page);
    await page.goto('/chat');
    await expect(page.getByRole('button', { name: /Lending Policy 2026/ })).toBeVisible();
  });
});

test.describe('navigation', () => {
  test('phone and tablet use a drawer; it traps and returns focus', async ({ page }) => {
    test.skip(!isPhone(page), 'drawer only below the large breakpoint');
    await mockApi(page);
    await page.goto('/chat');
    const open = page.getByRole('button', { name: 'Open navigation' });
    await open.click();
    const drawer = page.getByRole('dialog', { name: 'Navigation' });
    await expect(drawer).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await expect(open).toBeFocused();

    await open.click();
    await drawer.getByRole('link', { name: 'Documents' }).click();
    await expect(page).toHaveURL(/\/documents$/);
    await expect(drawer).toBeHidden();
  });

  test('account menu works from the keyboard', async ({ page }) => {
    test.skip(isPhone(page), 'account menu lives in the drawer on small screens');
    await mockApi(page);
    await page.goto('/chat');
    const trigger = page.getByRole('button', { name: /^Account:/ });
    await trigger.focus();
    await page.keyboard.press('Enter');
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(menu).toBeHidden();
    await expect(trigger).toBeFocused();
  });

  test('members cannot open administration', async ({ page }) => {
    await mockApi(page, { role: 'member' });
    await page.goto('/admin/customization');
    await expect(page.getByText(/administrators/i).first()).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Customization' })).toHaveCount(0);
  });
});

test.describe('customization', () => {
  test('a preset previews live, saves, and applies to the whole app', async ({ page }) => {
    const state = await mockApi(page);
    await page.goto('/admin/customization?section=colors');
    const navy = PRESETS.find((p) => p.id === 'navy')!;
    await pick(page, /^Navy/);
    await expect(page.getByText('You have unsaved changes.')).toBeVisible();

    if (!isPhone(page)) {
      const preview = page.getByTestId('theme-preview');
      await expect(preview).toHaveCSS('--c-band', '7 24 41');
    }
    // The rest of the app keeps the saved theme until Save.
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--c-band').trim())).toBe('0 60 51');

    await page.getByRole('button', { name: 'Save changes' }).click();
    await expect(page.getByText('All changes saved.')).toBeVisible();
    expect((state.savedThemes.at(-1) as { colors: { band: string } }).colors.band).toBe(navy.colors.band);
    await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--c-band').trim())).toBe('7 24 41');
  });

  test('unreadable colours block saving until fixed automatically', async ({ page }) => {
    await mockApi(page);
    await page.goto('/admin/customization?section=colors');
    const textHex = page.getByRole('textbox', { name: 'Text', exact: true });
    await textHex.fill('#eeeeee');
    await expect(page.getByText(/below the WCAG AA minimum/)).toBeVisible();
    await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled();

    await page.getByRole('button', { name: 'Fix automatically' }).click();
    await expect(page.getByText('Every pair meets WCAG AA contrast.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Save changes' })).toBeEnabled();
  });

  test('undo, redo and discard', async ({ page }) => {
    await mockApi(page);
    await page.goto('/admin/customization?section=layout');
    await pick(page, /^Round/);
    await pick(page, /^Compact/);
    await page.getByRole('button', { name: 'Undo' }).click();
    await expect(page.getByRole('radio', { name: /^Comfortable/ })).toBeChecked();
    await page.getByRole('button', { name: 'Redo' }).click();
    await expect(page.getByRole('radio', { name: /^Compact/ })).toBeChecked();
    await page.getByRole('button', { name: 'Discard' }).click();
    await expect(page.getByRole('radio', { name: /^Balanced/ })).toBeChecked();
    await expect(page.getByText('All changes saved.')).toBeVisible();
  });

  test('dark mode is off by default and becomes a member choice when enabled', async ({ page }) => {
    const state = await mockApi(page);
    await page.goto('/admin/customization?section=dark');
    expect(await page.evaluate(() => document.documentElement.dataset.mode)).toBe('light');
    await page.getByRole('switch', { name: /offer dark mode/i }).click();
    await page.getByRole('button', { name: 'Save changes' }).click();
    await expect(page.getByText('All changes saved.')).toBeVisible();
    expect((state.savedThemes.at(-1) as { dark: { enabled: boolean } }).dark.enabled).toBe(true);

    await page.goto('/profile');
    const appearance = page.getByRole('radiogroup', { name: 'Appearance' });
    await appearance.getByRole('radio', { name: /Dark/ }).click();
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.mode)).toBe('dark');
  });

  test('profile hides appearance while dark mode is not offered', async ({ page }) => {
    await mockApi(page);
    await page.goto('/profile');
    await expect(page.getByRole('heading', { name: 'Details' })).toBeVisible();
    await expect(page.getByRole('radiogroup', { name: 'Appearance' })).toHaveCount(0);
  });

  test('sign-in page copy is customizable', async ({ page }) => {
    const state = await mockApi(page);
    await page.goto('/admin/customization?section=sign-in');
    await page.getByLabel(/^Headline/).fill('Every policy answer, sourced.');
    await page.getByRole('button', { name: 'Save changes' }).click();
    await expect(page.getByText('All changes saved.')).toBeVisible();
    expect((state.savedThemes.at(-1) as { sign_in: { headline: string } }).sign_in.headline).toBe('Every policy answer, sourced.');
  });
});

test('a saved custom theme is painted before React loads', async ({ page }) => {
  const navy = PRESETS.find((p) => p.id === 'navy')!;
  await mockApi(page, { theme: { version: 2, colors: navy.colors } });
  await page.goto('/chat');
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--c-band').trim())).toBe('7 24 41');
  // Reload: the cached appearance applies at first paint.
  await page.reload({ waitUntil: 'commit' });
  const early = await page.evaluate(() => document.documentElement.style.getPropertyValue('--c-band').trim());
  expect(early).toBe('7 24 41');
});
