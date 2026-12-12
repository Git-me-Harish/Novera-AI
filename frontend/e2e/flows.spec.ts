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
    const second = sources.getByRole('listitem').nth(1);
    await expect(second).toContainText('Field Officer Handbook');
    await expect(second).not.toContainText('.docx');
    // The cited source opens to its passage and a link to the document.
    await expect(second).toContainText('A member absent twice in a row');
    await expect(second.getByRole('link', { name: /Open document/ })).toHaveAttribute('href', '/documents/doc-handbook/edit');
    // The other source stays compact until opened.
    const first = sources.getByRole('listitem').nth(0);
    await expect(first).not.toContainText('Joint liability group loans are sanctioned');
    await first.getByRole('button').click();
    await expect(first).toContainText('Joint liability group loans are sanctioned');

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
    await expect(answer.getByText('One statement was removed because the documents do not support it.')).toBeVisible();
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

  test('an outage notice is an error with a retry, not an answer with sources', async ({ page }) => {
    await mockApi(page, { chatReply: { answer: 'The assistant is temporarily unavailable. Please try again in a few minutes.', grounding: null, confidence: 'low', finishReason: 'provider_unavailable' } });
    await page.goto('/chat');
    await page.locator('#prompt').fill('What collateral do we need?');
    await page.locator('#prompt').press('Enter');
    const answer = page.getByRole('article', { name: 'Answer' });
    await expect(answer.getByText('Something went wrong')).toBeVisible();
    await expect(answer.getByRole('button', { name: /source|passage/i })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
  });

  test('starter questions are written from the organization’s documents', async ({ page }) => {
    await mockApi(page);
    await page.goto('/chat');
    await expect(page.getByRole('button', { name: /Who approves a group loan above the branch limit/ })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Try asking' }).locator('..').getByRole('button')).toHaveCount(2);
  });
});

test.describe('voice input', () => {
  /** A stand-in for the browser's speech recognition that "hears" two phrases. */
  const fakeRecognition = () => {
    class FakeRecognition {
      lang = '';
      continuous = false;
      interimResults = false;
      onresult: ((event: unknown) => void) | null = null;
      onerror: ((event: unknown) => void) | null = null;
      onend: (() => void) | null = null;
      start() {
        const result = (transcript: string, isFinal: boolean) => Object.assign([{ transcript }], { isFinal });
        setTimeout(() => this.onresult?.({ resultIndex: 0, results: [result('what documents are needed', false)] }), 50);
        setTimeout(() => this.onresult?.({ resultIndex: 0, results: [result('what documents are needed for kyc', true)] }), 120);
        (window as unknown as { __stopDictation: () => void }).__stopDictation = () => this.stop();
      }
      stop() {
        setTimeout(() => this.onend?.(), 10);
      }
      abort() {
        this.stop();
      }
    }
    const w = window as unknown as { SpeechRecognition: unknown; webkitSpeechRecognition: unknown };
    w.SpeechRecognition = FakeRecognition;
    w.webkitSpeechRecognition = FakeRecognition;
  };

  test('dictates into the composer, tidies the words, and waits for the user to send', async ({ page }) => {
    await page.addInitScript(fakeRecognition);
    await mockApi(page);
    await page.goto('/chat');
    const prompt = page.locator('#prompt');
    await prompt.fill('Quick one:');
    await page.getByRole('button', { name: 'Voice input' }).click();
    await expect(page.getByText(/Listening/)).toBeVisible();
    await expect(prompt).toHaveValue('Quick one: What documents are needed for kyc');
    await page.getByRole('button', { name: 'Stop voice input' }).click();
    await expect(prompt).toHaveValue('Quick one: What documents are needed for kyc?');
    await expect(page.getByRole('button', { name: 'Voice input' })).toHaveAttribute('aria-pressed', 'false');
    // Nothing was sent on its own.
    await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(0);
  });

  /** A microphone stand-in: a quiet tone, so recording works headless. */
  const fakeMicrophone = () => {
    navigator.mediaDevices.getUserMedia = async () => {
      const context = new AudioContext();
      const tone = context.createOscillator();
      const out = context.createMediaStreamDestination();
      tone.connect(out);
      tone.start();
      return out.stream;
    };
  };

  test('records and transcribes on the server where the browser cannot transcribe', async ({ page }) => {
    await page.addInitScript(() => {
      delete (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition;
      delete (window as unknown as { SpeechRecognition?: unknown }).SpeechRecognition;
    });
    await page.addInitScript(fakeMicrophone);
    await mockApi(page);
    await page.goto('/chat');
    const prompt = page.locator('#prompt');
    await page.getByRole('button', { name: 'Voice input' }).click();
    await expect(page.getByText(/Recording… press stop or Esc/)).toBeVisible();
    await page.waitForTimeout(400);
    const upload = page.waitForRequest((r) => r.url().endsWith('/chat/transcribe') && r.method() === 'POST');
    await prompt.press('Escape');
    const request = await upload;
    expect(request.headers()['content-type']).toContain('multipart/form-data');
    await expect(prompt).toHaveValue('What documents are needed for KYC?');
    await expect(page.getByRole('button', { name: 'Voice input' })).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(0);
  });

  test('falls back to recording when the speech service is unreachable', async ({ page }) => {
    await page.addInitScript(() => {
      class OfflineRecognition {
        lang = '';
        continuous = false;
        interimResults = false;
        onresult: unknown = null;
        onerror: ((event: unknown) => void) | null = null;
        onend: (() => void) | null = null;
        start() {
          setTimeout(() => this.onerror?.({ error: 'network' }), 30);
          setTimeout(() => this.onend?.(), 40);
        }
        stop() {}
        abort() {}
      }
      const w = window as unknown as { SpeechRecognition: unknown; webkitSpeechRecognition: unknown };
      w.SpeechRecognition = OfflineRecognition;
      w.webkitSpeechRecognition = OfflineRecognition;
    });
    await page.addInitScript(fakeMicrophone);
    await mockApi(page, { transcript: 'Who approves a group loan?' });
    await page.goto('/chat');
    await page.getByRole('button', { name: 'Voice input' }).click();
    // No "needs an internet connection" dead end: it keeps listening by recording.
    await expect(page.getByText(/Recording… press stop or Esc/)).toBeVisible();
    await page.getByRole('button', { name: 'Stop voice input' }).click();
    await expect(page.locator('#prompt')).toHaveValue('Who approves a group loan?');
  });

  test('explains when voice input is unavailable', async ({ page }) => {
    await page.addInitScript(() => {
      delete (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition;
      delete (window as unknown as { SpeechRecognition?: unknown }).SpeechRecognition;
    });
    await page.addInitScript(fakeMicrophone);
    await mockApi(page, { transcript: 'unavailable' });
    await page.goto('/chat');
    await page.getByRole('button', { name: 'Voice input' }).click();
    await page.getByRole('button', { name: 'Stop voice input' }).click();
    await expect(page.getByText('Voice input is not available right now. Please type your question.')).toBeVisible();
  });
});

test.describe('follow-up questions', () => {
  test('two follow-ups are written for a verified answer and sent on click', async ({ page }) => {
    const state = await mockApi(page);
    await page.goto('/chat');
    const prompt = page.locator('#prompt');
    await prompt.fill('What collateral do we need for a group loan?');
    await prompt.press('Enter');
    const followUps = page.getByRole('heading', { name: 'Follow up' }).locator('..').getByRole('listitem');
    await expect(followUps).toHaveCount(2);
    await expect(followUps.nth(1)).toHaveText('Who approves a group loan above the branch limit?');
    const sent = page.waitForRequest((r) => r.url().endsWith('/chat') && r.method() === 'POST');
    await followUps.nth(0).getByRole('button').click();
    expect((await sent).postDataJSON().query).toBe('What happens if a member misses two meetings?');
    expect(state.unhandled).toEqual([]);
  });

  test('an answer the documents could not support gets no follow-ups', async ({ page }) => {
    await mockApi(page, { chatReply: { answer: "I don't have enough information in the documents to answer that.", grounding: { verdict: 'abstained' }, finishReason: 'insufficient_context' } });
    let asked = false;
    page.on('request', (r) => { if (r.url().includes('/follow-ups')) asked = true; });
    await page.goto('/chat');
    await page.locator('#prompt').fill('What is the weather?');
    await page.locator('#prompt').press('Enter');
    await expect(page.getByRole('article', { name: 'Answer' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Follow up' })).toHaveCount(0);
    expect(asked).toBe(false);
  });

  test('a reopened conversation shows follow-ups for its last answer', async ({ page }) => {
    await mockApi(page);
    await page.goto('/chat/conv-1');
    await expect(page.getByRole('button', { name: 'What happens if a member misses two meetings?' })).toBeVisible();
  });
});

test.describe('members', () => {
  test('use chat and history only: no documents in navigation or search', async ({ page }) => {
    await mockApi(page, { role: 'member' });
    await page.goto('/chat');
    await expect(page.getByRole('heading', { level: 1, name: 'What would you like to know?' })).toBeVisible();
    // Starter questions still work for members (no document list needed).
    await expect(page.getByRole('button', { name: /Who approves a group loan above the branch limit/ })).toBeVisible();
    if (isPhone(page)) await page.getByRole('button', { name: /open navigation/i }).click();
    const nav = page.getByRole('navigation', { name: 'Sections', exact: true }).last();
    await expect(nav.getByRole('link', { name: 'Conversations' })).toBeVisible();
    await expect(nav.getByRole('link', { name: 'Documents' })).toHaveCount(0);
    await page.goto('/documents');
    await expect(page.getByText('Administrators only')).toBeVisible();
    await page.goto('/documents/doc-policy/edit');
    await expect(page.getByText('Administrators only')).toBeVisible();
  });

  test('see answers without citations or sources', async ({ page }) => {
    await mockApi(page, { role: 'member' });
    await page.goto('/chat');
    await page.locator('#prompt').fill('What collateral do we need for a group loan?');
    await page.locator('#prompt').press('Enter');
    const answer = page.getByRole('article', { name: 'Answer' });
    await expect(answer).toContainText('no physical collateral');
    await expect(answer.getByRole('button', { name: /^Source \d/ })).toHaveCount(0);
    await expect(answer).not.toContainText(/\[\d\]/);
    await expect(answer.getByRole('button', { name: /sources?$|passages?$/i })).toHaveCount(0);
    await expect(answer.getByText('Checked against your documents')).toBeVisible();
    await expect(page.getByText('Confirm important details with your team before acting on them.')).toBeVisible();
    // Reopened from history: still no sources.
    await page.goto('/chat/conv-1');
    await expect(page.getByRole('article', { name: 'Answer' }).getByRole('button', { name: /^Source \d/ })).toHaveCount(0);
  });
});

test.describe('form controls', () => {
  test('select: opens in the page style, works from the keyboard, and filters the audit log', async ({ page }) => {
    const state = await mockApi(page);
    await page.goto('/admin/audit');
    const activity = page.getByRole('combobox', { name: 'Activity' });
    await expect(activity).toHaveText(/All activity/);
    await activity.click();
    const list = page.getByRole('listbox', { name: 'Activity' });
    await expect(list).toBeVisible();
    await list.getByRole('option', { name: 'Documents' }).click();
    await expect(list).toBeHidden();
    await expect(activity).toHaveText(/Documents/);
    await expect(activity).toBeFocused();

    // Keyboard: open, move, choose; Escape closes without changing.
    await activity.press('Enter');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await expect(activity).toHaveText(/Chunk edits/);
    await activity.press('Enter');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Escape');
    await expect(page.getByRole('listbox')).toHaveCount(0);
    await expect(activity).toHaveText(/Chunk edits/);
    expect(state.unhandled).toEqual([]);
  });

  test('date picker: calendar in the page style, keyboard, bounds and clear', async ({ page }) => {
    await mockApi(page);
    await page.goto('/admin/audit');
    const from = page.getByRole('button', { name: 'From' });
    await expect(from).toHaveText(/Any time/);
    await from.click();
    const calendar = page.getByRole('dialog');
    await expect(calendar).toBeVisible();
    await expect(calendar.locator('[aria-current="date"]')).toBeFocused();
    await page.keyboard.press('ArrowLeft');
    await page.keyboard.press('Enter');
    await expect(calendar).toBeHidden();
    const yesterday = new Date(Date.now() - 86_400_000);
    await expect(from).toContainText(String(yesterday.getDate()));

    // "To" cannot be earlier than "From".
    await page.getByRole('button', { name: 'To' }).click();
    const dayBefore = new Date(yesterday.getTime() - 86_400_000);
    const label = dayBefore.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).replace(',', '');
    await expect(page.getByRole('dialog').getByRole('button', { name: label })).toBeDisabled();
    await page.keyboard.press('Escape');

    await page.getByRole('button', { name: 'Clear date' }).click();
    await expect(from).toHaveText(/Any time/);
  });

  test('find models: the list opens in the page style and filters as you type', async ({ page }) => {
    await mockApi(page);
    await page.goto('/admin/ai');
    await page.getByRole('radio', { name: /Choose a model/ }).click();
    await page.getByRole('combobox', { name: 'Provider' }).click();
    await page.getByRole('option', { name: 'Anthropic' }).click();
    await page.getByRole('button', { name: 'Find models' }).click();
    const list = page.getByRole('listbox', { name: /4 models from Anthropic/ });
    await expect(list).toBeVisible();
    const model = page.getByRole('combobox', { name: 'Model' });
    await model.fill('opus');
    await expect(list.getByRole('option')).toHaveCount(1);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await expect(model).toHaveValue('claude-opus-5-5');
    await expect(list).toBeHidden();
  });

  test('audit log shows 20 events a page', async ({ page }) => {
    await mockApi(page, { auditEvents: 45 });
    await page.goto('/admin/audit');
    const pager = page.getByRole('navigation', { name: 'Audit log pages' });
    await expect(pager).toContainText('1–20');
    await expect(page.getByRole('main').locator('ol > li')).toHaveCount(20);
    await pager.getByRole('button', { name: 'Next page' }).click();
    await expect(pager).toContainText('21–40');
    await pager.getByRole('button', { name: 'Next page' }).click();
    await expect(pager).toContainText('41–45');
    await expect(pager.getByRole('button', { name: 'Next page' })).toBeDisabled();
    await pager.getByRole('button', { name: 'Previous page' }).click();
    await expect(pager).toContainText('21–40');
  });

  test('chunks show 10 a page and search starts again from the first page', async ({ page }) => {
    await mockApi(page, { chunkCount: 23 });
    await page.goto('/documents/doc-policy/edit');
    const pager = page.getByRole('navigation', { name: 'Chunk pages' });
    await expect(pager).toContainText('1–10 of 23');
    await pager.getByRole('button', { name: 'Page 3' }).or(pager.getByRole('button', { name: 'Next page' })).first().click();
    await expect(pager).not.toContainText('1–10 of 23');
    await page.getByRole('textbox', { name: 'Search chunks' }).fill('Section');
    await expect(pager).toContainText('1–10 of');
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
