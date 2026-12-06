/**
 * Answer keys: drafting, reviewing (evidence chosen from passage text),
 * freezing and downloading, on every device project.
 */
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';

const isPhone = (page: Page) => (page.viewportSize()?.width ?? 1200) < 1024;

/** Select text inside the page the way a mouse drag would, then release. */
async function selectText(page: Page, needle: string) {
  await page.evaluate((text) => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const at = node.textContent?.indexOf(text) ?? -1;
      if (at < 0) continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + text.length);
      const selection = window.getSelection()!;
      selection.removeAllRanges();
      selection.addRange(range);
      node.parentElement!.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
      return;
    }
    throw new Error(`text not found: ${text}`);
  }, needle);
}

async function openFirstQuestion(page: Page) {
  if (isPhone(page)) await page.getByRole('navigation', { name: 'Questions' }).getByRole('button').first().click();
}

test.describe('answer keys', () => {
  test('members can neither see nor open them', async ({ page }) => {
    await mockApi(page, { role: 'member' });
    await page.goto('/admin/evaluation');
    await expect(page.getByText(/administrators only/i)).toBeVisible();
    await expect(page.getByRole('link', { name: 'Answer quality' })).toHaveCount(0);
  });

  test('an administrator creates the first one', async ({ page }) => {
    await mockApi(page, { evaluationEmpty: true });
    await page.goto('/admin/evaluation');
    await expect(page.getByRole('heading', { level: 1, name: 'Answer quality' })).toBeVisible();
    await expect(page.getByText('No answer key yet')).toBeVisible();
    await page.getByRole('button', { name: 'Create the first one' }).click();
    const dialog = page.getByRole('dialog', { name: 'New answer key' });
    await dialog.getByLabel('Name').fill('Lending policies, December');
    await dialog.getByRole('button', { name: 'Create' }).click();
    await expect(page).toHaveURL(/\/admin\/evaluation\/set-1$/);
    await expect(page.getByRole('heading', { level: 1, name: 'Lending policies, December' })).toBeVisible();
    await expect(page.getByText('Draft questions from your documents to start reviewing.')).toBeVisible();
  });

  test('review: approve, mark evidence from a passage, confirm an abstention, freeze, download', async ({ page }) => {
    const state = await mockApi(page);
    await page.goto('/admin/evaluation/set-1');
    await expect(page.getByRole('heading', { level: 1, name: 'Lending policies' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Freeze' })).toBeDisabled();
    await expect(page.getByRole('tab', { name: /To review/ })).toContainText('3');

    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
    expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')).toEqual([]);

    // 1. A good draft: its evidence is highlighted in the passage. Approve.
    await openFirstQuestion(page);
    await expect(page.locator('mark', { hasText: 'sanctioned without physical collateral' })).toBeVisible();
    await page.getByRole('button', { name: 'Approve', exact: true }).click();

    // 2. A conversation draft without evidence: approval is refused until a sentence is marked.
    await expect(page.getByText('Earlier in the conversation')).toBeVisible();
    await expect(page.getByLabel('They asked')).toHaveValue('How often does the group meet?');
    await page.getByRole('button', { name: 'Approve', exact: true }).click();
    await expect(page.getByText('Mark the sentence in a passage that states the answer.')).toBeVisible();
    await selectText(page, 'A member absent twice in a row is visited at home before the next disbursement');
    await page.getByRole('button', { name: 'Add selected text as evidence' }).click();
    await expect(page.locator('mark', { hasText: 'A member absent twice in a row' })).toBeVisible();
    await page.getByRole('button', { name: 'Save and approve' }).click();

    // 3. An abstention needs no evidence; approve from the keyboard.
    await expect(page.getByRole('switch', { name: /do not answer this/ })).toBeChecked();
    await expect(page.getByText(/Confirm the documents do not answer this/)).toBeVisible();
    await page.locator('body').click({ position: { x: 1, y: 1 } });
    await page.keyboard.press('a');
    await expect(page.getByText('Nothing to review')).toBeVisible();
    expect(state.evaluation.cases['set-1'].map((c) => c.status)).toEqual(['approved', 'approved', 'approved']);
    expect(state.evaluation.cases['set-1'][1].evidence[0].quote).toContain('A member absent twice in a row');

    // Freeze, then everything is read-only.
    await page.getByRole('button', { name: 'Freeze' }).click();
    const dialog = page.getByRole('dialog', { name: 'Freeze this answer key?' });
    await expect(dialog.getByText(/Only 3 of the 150 planned questions/)).toBeVisible();
    await dialog.getByRole('button', { name: 'Freeze' }).click();
    await expect(page.getByText('Frozen', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: /Draft (more|questions)/ })).toHaveCount(0);
    await page.getByRole('tab', { name: /Approved/ }).click();
    await openFirstQuestion(page);
    await expect(page.getByRole('main').locator('textarea').first()).toHaveAttribute('readonly', '');
    await expect(page.getByRole('main').locator('textarea:not([readonly])')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Approve', exact: true })).toHaveCount(0);

    // The menu closes on scroll; bring the header into view first.
    await page.evaluate(() => {
      for (const el of [document.scrollingElement, ...document.querySelectorAll('*')]) {
        if (el && el.scrollTop > 0) el.scrollTo({ top: 0, behavior: 'instant' });
      }
    });
    await expect(page.getByRole('button', { name: 'More actions' })).toBeInViewport();
    const download = page.waitForEvent('download');
    await page.getByRole('button', { name: 'More actions' }).click();
    await page.getByRole('menuitem', { name: 'Download (.jsonl)' }).click();
    expect((await download).suggestedFilename()).toBe('golden-set-v1.jsonl');
  });

  test('drafting shows progress, then the new drafts', async ({ page }) => {
    await mockApi(page);
    await page.goto('/admin/evaluation/set-1');
    await page.getByRole('button', { name: 'Draft more' }).click();
    await expect(page.getByText('Drafting questions from your documents…')).toBeVisible();
    await expect(page.getByText('1 question drafted. Ready for review.')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole('navigation', { name: 'Questions' })).toContainText('What is recorded at a centre meeting?');
  });

  test('coverage shows each kind of question and each document', async ({ page }) => {
    await mockApi(page);
    await page.goto('/admin/evaluation/set-1');
    await expect(page.getByText('Kinds of question')).toBeVisible();
    for (const label of ['Single facts', 'Conversations', 'Not in the documents', 'Messy phrasing']) {
      await expect(page.getByRole('main').getByText(label, { exact: true }).first()).toBeVisible();
    }
    await expect(page.getByText('Field Officer Handbook.docx')).toBeVisible();
  });
});
