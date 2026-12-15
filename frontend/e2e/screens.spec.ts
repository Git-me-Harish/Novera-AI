/**
 * Every screen, on every device class: renders without errors, never scrolls
 * sideways, passes automated accessibility checks, and is captured for
 * visual review (e2e/.shots/<device>/<screen>.png).
 */
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { mockApi, type MockOptions } from './mock-api';

interface Screen {
  name: string;
  path: string;
  ready: (page: Page) => Promise<void>;
  options?: MockOptions;
}

const h1 = (name?: string | RegExp) => (p: Page) => expect(name ? p.getByRole('heading', { level: 1, name }) : p.locator('h1').first()).toBeVisible();
const signedOut: MockOptions = { signedOut: true };

export const SCREENS: Screen[] = [
  { name: 'sign-in', path: '/login', options: signedOut, ready: h1('Sign in') },
  { name: 'register', path: '/register', options: { ...signedOut, registrationMode: 'self_serve' }, ready: h1() },
  { name: 'forgot-password', path: '/forgot-password', options: signedOut, ready: h1() },
  { name: 'reset-password', path: '/reset-password?token=test-token', options: signedOut, ready: h1() },
  { name: 'accept-invite', path: '/accept-invite?token=test-token', options: signedOut, ready: h1() },
  { name: 'verify-email', path: '/verify-email?token=test-token', options: signedOut, ready: h1() },
  { name: 'chat-new', path: '/chat', ready: h1('What would you like to know?') },
  { name: 'chat-empty-org', path: '/chat', options: { empty: true }, ready: (p) => expect(p.getByText('No documents yet')).toBeVisible() },
  { name: 'chat-thread', path: '/chat/conv-1', ready: (p) => expect(p.getByRole('article', { name: 'Answer' })).toBeVisible() },
  { name: 'conversations', path: '/conversations', ready: h1() },
  { name: 'documents', path: '/documents', ready: h1() },
  { name: 'document-editor', path: '/documents/doc-policy/edit', ready: h1() },
  { name: 'profile', path: '/profile', ready: h1('Profile') },
  { name: 'admin-overview', path: '/admin', ready: h1() },
  { name: 'admin-members', path: '/admin/members', ready: h1() },
  { name: 'admin-members-access', path: '/admin/members', options: { knowledgeBases: true }, ready: (p) => expect(p.getByText('Reads all knowledge bases').first()).toBeVisible() },
  { name: 'admin-knowledge-bases', path: '/admin/knowledge', options: { knowledgeBases: true }, ready: (p) => expect(p.getByText('Read by: Credit team')).toBeVisible() },
  { name: 'admin-knowledge-groups', path: '/admin/knowledge?tab=groups', options: { knowledgeBases: true }, ready: (p) => expect(p.getByText('Credit team')).toBeVisible() },
  { name: 'documents-knowledge-bases', path: '/documents', options: { knowledgeBases: true }, ready: (p) => expect(p.getByText('Knowledge base: Finance')).toBeVisible() },
  { name: 'chat-withheld', path: '/chat/conv-1', options: { role: 'member', withheldAnswer: true }, ready: (p) => expect(p.getByRole('article', { name: 'Answer hidden' })).toBeVisible() },
  { name: 'admin-usage', path: '/admin/usage', ready: h1() },
  { name: 'admin-audit', path: '/admin/audit', ready: h1() },
  { name: 'admin-ai', path: '/admin/ai', ready: h1() },
  { name: 'customization-brand', path: '/admin/customization', ready: h1('Customization') },
  { name: 'customization-colors', path: '/admin/customization?section=colors', ready: h1('Customization') },
  { name: 'customization-type', path: '/admin/customization?section=type', ready: h1('Customization') },
  { name: 'customization-layout', path: '/admin/customization?section=layout', ready: h1('Customization') },
  { name: 'customization-sign-in', path: '/admin/customization?section=sign-in', ready: h1('Customization') },
  { name: 'customization-dark', path: '/admin/customization?section=dark', ready: h1('Customization') },
  { name: 'member-admin-denied', path: '/admin/members', options: { role: 'member' }, ready: (p) => expect(p.getByText(/administrators/i).first()).toBeVisible() },
];

async function settle(page: Page) {
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.fonts.ready);
}

for (const screen of SCREENS) {
  test(`${screen.name} renders cleanly`, async ({ page }, info) => {
    const errors: string[] = [];
    page.on('console', (msg) => msg.type() === 'error' && errors.push(msg.text()));
    page.on('pageerror', (err) => errors.push(err.message));
    const state = await mockApi(page, screen.options);

    await page.goto(screen.path);
    // First visits compile lazy chunks on the dev server; allow for it once, then use normal timeouts.
    await expect(async () => screen.ready(page)).toPass({ timeout: 25_000 });
    await settle(page);

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, 'page scrolls horizontally').toBeLessThanOrEqual(0);

    // The app scrolls inside <main>; let the document grow so the capture shows the whole screen.
    await page.addStyleTag({ content: '.h-dvh{height:auto!important;min-height:100dvh;overflow:visible!important}#main{overflow:visible!important}' });
    await page.screenshot({ path: `e2e/.shots/${info.project.name}/${screen.name}.png`, fullPage: true, animations: 'disabled' });

    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
    const serious = axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    expect(serious.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join(' | ')}`), 'accessibility').toEqual([]);

    expect(state.unhandled, 'unmocked API calls').toEqual([]);
    expect(errors, 'console errors').toEqual([]);
  });
}
