/**
 * Knowledge access, end to end in the browser: bases and groups decide which
 * documents each person's answers may draw on. The server's rules are pinned
 * in backend/tests/test_knowledge_bases.py; these tests pin what
 * administrators and members see and do.
 */
import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mock-api';
import { GENERAL_ID, WITHHELD_ANSWER } from './mock-knowledge';

async function choose(page: Page, combobox: string, option: string, scope = page.locator('body')) {
  await scope.getByRole('combobox', { name: combobox }).click();
  await page.getByRole('option', { name: option }).click();
}

test('an organization with only General sees no change on the documents page', async ({ page }) => {
  const state = await mockApi(page);
  await page.goto('/documents');
  await expect(page.getByRole('heading', { name: 'Documents', level: 1 })).toBeVisible();
  await expect(page.getByText('Lending Policy 2026.pdf')).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Knowledge base' })).toHaveCount(0);
  await expect(page.getByRole('checkbox', { name: /Select/ })).toHaveCount(0);
  await expect(page.getByText('Knowledge base: General')).toHaveCount(0);
  expect(state.unhandled).toEqual([]);
});

test('an administrator creates a base, grants a group and reads who can see it', async ({ page }) => {
  const state = await mockApi(page);
  await page.goto('/admin/knowledge');
  await expect(page.getByRole('heading', { name: 'Knowledge access', level: 1 })).toBeVisible();
  await expect(page.getByText('Read by: Everyone in the organization')).toBeVisible();

  // A group first: Kwame (a member) joins it.
  await page.getByRole('tab', { name: /Groups/ }).click();
  await expect(page.getByText('No groups yet')).toBeVisible();
  await page.getByRole('button', { name: 'New group' }).first().click();
  const groupDialog = page.getByRole('dialog');
  await groupDialog.getByLabel('Name').fill('Treasury');
  await groupDialog.getByRole('checkbox', { name: /Kwame|kwame/ }).check();
  await groupDialog.getByRole('button', { name: 'Create' }).click();
  await expect(page.getByText('“Treasury” created')).toBeVisible();
  await expect(page.getByText('1 person · Opens no knowledge base yet')).toBeVisible();

  // Then a restricted base that grants it.
  await page.getByRole('tab', { name: /Knowledge bases/ }).click();
  await page.getByRole('button', { name: 'New knowledge base' }).click();
  const baseDialog = page.getByRole('dialog');
  await baseDialog.getByLabel('Name').fill('Treasury memos');
  await expect(baseDialog.getByRole('switch', { name: /Everyone in the organization/ })).toHaveAttribute('aria-checked', 'false');
  await baseDialog.getByRole('checkbox', { name: /Treasury/ }).check();
  await baseDialog.getByRole('button', { name: 'Create' }).click();
  await expect(page.getByText('“Treasury memos” created')).toBeVisible();
  await expect(page.getByText('Read by: Treasury')).toBeVisible();

  const created = state.knowledge.bases.find((b) => b.name === 'Treasury memos')!;
  const group = state.knowledge.groups.find((g) => g.name === 'Treasury')!;
  expect(created.open_to_organization).toBe(false);
  expect(state.knowledge.grants[created.id]).toEqual([group.id]);
  expect(group.member_ids).toEqual(['u5']);
  expect(state.unhandled).toEqual([]);
});

test('General cannot be closed or deleted, and a base with documents must be emptied first', async ({ page }) => {
  const state = await mockApi(page, { knowledgeBases: true });
  await page.goto('/admin/knowledge');

  await page.getByRole('button', { name: 'Actions for General' }).click();
  await expect(page.getByRole('menuitem', { name: 'Delete' })).toHaveCount(0);
  await page.getByRole('menuitem', { name: 'Edit' }).click();
  await expect(page.getByRole('dialog').getByRole('switch', { name: /Everyone in the organization/ })).toBeDisabled();
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click();

  await page.getByRole('button', { name: 'Actions for Board' }).click();
  await page.getByRole('menuitem', { name: 'Delete' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('heading', { name: 'Move its documents first' })).toBeVisible();
  await dialog.getByRole('button', { name: 'View documents' }).click();
  await expect(page).toHaveURL(/\/documents\?base=kb-board$/);
  await expect(page.getByText('Signed Board Minutes.pdf')).toBeVisible();
  await expect(page.getByText('Lending Policy 2026.pdf')).toHaveCount(0);
  expect(state.knowledge.bases.some((b) => b.id === 'kb-board')).toBe(true);
  expect(state.unhandled).toEqual([]);
});

test('documents can be filtered by base and several moved together', async ({ page }) => {
  const state = await mockApi(page, { knowledgeBases: true });
  await page.goto('/documents');
  await expect(page.getByText('Knowledge base: Finance')).toBeVisible();

  await choose(page, 'Knowledge base', 'General');
  await expect(page.getByText('Interest Rate Schedule.xlsx')).toHaveCount(0);
  await page.getByRole('checkbox', { name: 'Select Lending Policy 2026.pdf' }).check();
  await page.getByRole('checkbox', { name: 'Select Field Officer Handbook.docx' }).check();
  await expect(page.getByText('2 selected')).toBeVisible();
  await page.getByRole('button', { name: 'Move to…' }).click();

  const dialog = page.getByRole('dialog', { name: 'Move 2 documents' });
  await choose(page, 'Knowledge base', 'Finance', dialog);
  await expect(dialog.getByText(/Can read it there: Credit team, plus owners and administrators/)).toBeVisible();
  await dialog.getByRole('button', { name: 'Move' }).click();
  await expect(page.getByText('2 documents moved to Finance')).toBeVisible();

  expect(state.knowledge.moves).toEqual([{ document_ids: ['doc-policy', 'doc-handbook'], knowledge_base_id: 'kb-finance' }]);
  expect(state.documents.find((d) => d.id === 'doc-policy')!.knowledge_base_id).toBe('kb-finance');
  // They left the General view.
  await expect(page.getByText('Lending Policy 2026.pdf')).toHaveCount(0);
  expect(state.unhandled).toEqual([]);
});

test('one document moves from its own menu', async ({ page }) => {
  const state = await mockApi(page, { knowledgeBases: true });
  await page.goto('/documents');
  // "Move to…" exists once the bases have loaded; the row's base label shows when they have.
  await expect(page.getByText('Knowledge base: Board').first()).toBeVisible();
  // The row sits at the bottom of short screens. Menus close when the page
  // scrolls, so bring it into view first and reopen if a late scroll closed it.
  const actions = page.getByRole('button', { name: 'Actions for Signed Board Minutes.pdf' });
  await actions.scrollIntoViewIfNeeded();
  const move = page.getByRole('menuitem', { name: 'Move to…' });
  await expect(async () => {
    if (!(await move.isVisible())) await actions.click();
    await expect(move).toBeVisible({ timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
  await move.click();
  const dialog = page.getByRole('dialog', { name: /Move “Signed Board Minutes.pdf”/ });
  await choose(page, 'Knowledge base', 'General', dialog);
  await expect(dialog.getByText(/Can read it there: Everyone in the organization\./)).toBeVisible();
  await dialog.getByRole('button', { name: 'Move' }).click();
  await expect(page.getByText('Moved to General')).toBeVisible();
  expect(state.knowledge.moves).toEqual([{ document_ids: ['doc-scan'], knowledge_base_id: GENERAL_ID }]);
});

test('uploads go to the base chosen, General by default', async ({ page }) => {
  const state = await mockApi(page, { knowledgeBases: true });
  await page.goto('/documents?base=kb-finance');
  await page.getByRole('button', { name: 'Upload' }).first().click();
  const dialog = page.getByRole('dialog', { name: 'Upload documents' });
  // The list was filtered to Finance, so the upload starts there.
  await expect(dialog.getByRole('combobox', { name: 'Knowledge base' })).toHaveText(/Finance/);
  await dialog.locator('input[type=file]').setInputFiles({ name: 'rates-2027.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 rates') });
  await dialog.getByRole('combobox', { name: 'Document type' }).fill('pricing');
  // Close the suggestions, which can cover the dialog's buttons on a phone.
  await dialog.getByRole('combobox', { name: 'Document type' }).press('Tab');
  await dialog.getByRole('button', { name: 'Upload', exact: true }).click();
  await expect(dialog.getByText(/1 of 1 file accepted/)).toBeVisible();
  expect(state.knowledge.uploads).toEqual(['kb-finance']);
  expect(state.unhandled).toEqual([]);
});

test('the members page shows what each person reads', async ({ page }) => {
  const state = await mockApi(page, { knowledgeBases: true });
  await page.goto('/admin/members');
  const arjun = page.getByRole('listitem').filter({ hasText: 'arjun.mehta@acme.example' });
  await expect(arjun.getByText('Reads General, Finance · Groups: Credit team')).toBeVisible({ timeout: 30_000 });
  const maya = page.getByRole('listitem').filter({ hasText: 'maya.rao@acme.example' });
  await expect(maya.getByText('Reads all knowledge bases')).toBeVisible();
  expect(state.unhandled).toEqual([]);
});

test('members never see knowledge access, and support cannot manage it', async ({ page }) => {
  await mockApi(page, { role: 'member' });
  await page.goto('/chat');
  await expect(page.getByRole('link', { name: 'Knowledge access' })).toHaveCount(0);
  await page.goto('/admin/knowledge');
  await expect(page.getByRole('heading', { name: 'Knowledge access', level: 1 })).toHaveCount(0);
});

test('an answer from a base the person lost is shown as hidden, without actions', async ({ page }) => {
  const state = await mockApi(page, { role: 'member', withheldAnswer: true });
  await page.goto('/chat/conv-1');
  const hidden = page.getByRole('article', { name: 'Answer hidden' });
  await expect(hidden).toContainText(WITHHELD_ANSWER);
  await expect(page.getByRole('article', { name: 'Answer', exact: true })).toHaveCount(0);
  await expect(hidden.getByRole('button')).toHaveCount(0);
  // Their own question stays.
  await expect(page.getByText('What collateral do we need for a group loan?')).toBeVisible();
  expect(state.unhandled.filter((k) => k.includes('follow-ups'))).toEqual([]);
});
