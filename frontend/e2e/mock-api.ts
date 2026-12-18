/**
 * In-browser API for end-to-end tests: every /api/v1 request is answered from
 * fixtures held in per-test state, so flows (save a theme, rename a chat,
 * send a question) behave like the real server. Requests the mock does not
 * know are recorded in ``unhandled`` so a test can fail on them.
 */
import type { Page, Route } from '@playwright/test';
import {
  AI_PROVIDERS, AI_SETTINGS, ANSWER, AUDIT, CHUNKS, CONVERSATIONS, DOCUMENTS, INVITATIONS, MEMBERS, MESSAGES,
  MEMBER_PERMISSIONS, ORG_ID, ORGANIZATIONS, OTHER_ORG_ID, SOURCES, SUPPORT_PERMISSIONS, USAGE, USERS, customization, GROUNDED,
} from './fixtures';
import { consumption } from './mock-usage';
import { evaluationState, handleEvaluation, type EvalMockState } from './mock-evaluation';
import { WITHHELD_ANSWER, handleKnowledge, knowledgeState, seededBaseOf, type KnowledgeMockState } from './mock-knowledge';
import { SUPPORT_TOKEN, handlePlatform, handleSupportAccess, platformPermissions, platformState, type PlatformMockState } from './mock-platform';

export interface MockOptions {
  role?: 'admin' | 'member' | 'platform';
  /** Platform roles of the platform account (default: platform_owner). */
  platformRoles?: string[];
  signedOut?: boolean;
  theme?: unknown;
  registrationMode?: 'invite_only' | 'self_serve' | 'disabled';
  /** Delay for POST /chat, to observe the working state. */
  chatDelayMs?: number;
  empty?: boolean;
  /** Overrides POST /chat's answer, grounding and confidence. */
  /** Generate this many audit events (paged by limit/cursor) instead of the four fixtures. */
  auditEvents?: number;
  /** Return this many chunks for a document instead of the eight fixtures. */
  chunkCount?: number;
  chatReply?: { answer?: string; grounding?: unknown; confidence?: string; finishReason?: string };
  /** Follow-up questions returned after an answer. */
  followUps?: string[];
  /** POST /chat/transcribe: the transcript, or 'unavailable' for a 503. */
  transcript?: string | 'unavailable';
  /** Start with no answer keys. */
  evaluationEmpty?: boolean;
  /** How many organization exports the server still allows today (default 5). */
  exportsLeft?: number;
  /** The person also belongs to Riverside Credit (as a member), so the switcher shows. */
  twoOrganizations?: boolean;
  /** The organization the session acts in can no longer be used (from the start). */
  membershipEnded?: boolean;
  /** GET /auth/invitations/:token describes an invitation to the signed-in person's existing account. */
  invitationToExistingAccount?: boolean;
  /** Start with Finance and Board knowledge bases and a Credit team group (default: General only). */
  knowledgeBases?: boolean;
  /** The opened conversation's answer drew on a base the person can no longer read. */
  withheldAnswer?: boolean;
}

const ENDED = { code: 'membership_ended', message: 'Your access to Acme Lending was deactivated' };

export const FOLLOW_UPS = ['What happens if a member misses two meetings?', 'Who approves a group loan above the branch limit?'];

/** Like the server: members get answers without sources, citation markers or per-source counts. */
const stripCitations = (text: string) => text.replace(/[ \t]?\[\d+(?:\s*,\s*\d+)*\]/g, '').replace(/[ \t]+([.,;:!?)])/g, '$1');
const memberGrounding = (g: unknown) => {
  if (!g || typeof g !== 'object') return g;
  const { verdict, doubtful, removed, partial } = g as Record<string, unknown>;
  return { verdict, doubtful, removed, partial };
};

export interface MockState {
  unhandled: string[];
  savedThemes: unknown[];
  customization: ReturnType<typeof customization>;
  conversations: typeof CONVERSATIONS;
  documents: (typeof DOCUMENTS[number] & { knowledge_base_id: string })[];
  knowledge: KnowledgeMockState;
  evaluation: EvalMockState;
  platform: PlatformMockState;
  /** The organization the session acts in (staff: null). */
  acting: string | null;
  /** Set to end the person's membership in the organization they act in, mid-session. */
  membershipEnded: boolean;
  /** Organizations joined through an invitation accepted while signed in. */
  joined: string[];
  /** Whether the browser holds a session (the server's HttpOnly refresh cookie). */
  signedIn: boolean;
  /** How many times the app exchanged the session for an access token. */
  refreshes: number;
  /** Organization exports the owner started. */
  exports: number;
}

// A JWT-shaped token with a far-future expiry.
const b64 = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');
export const FAKE_TOKEN = `${b64({ alg: 'none' })}.${b64({ sub: 'test', exp: 4102444800 })}.sig`;

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

export async function mockApi(page: Page, options: MockOptions = {}): Promise<MockState> {
  const platformRoles = options.platformRoles ?? ['platform_owner'];
  const user = options.role === 'member' ? USERS.member
    : options.role === 'platform' ? { ...USERS.platform, platform_roles: platformRoles, permissions: platformPermissions(platformRoles) }
      : USERS.admin;
  const state: MockState = {
    unhandled: [],
    savedThemes: [],
    customization: customization(options.theme),
    conversations: options.empty ? [] : structuredClone(CONVERSATIONS),
    documents: options.empty ? [] : structuredClone(DOCUMENTS).map((d) => ({ ...d, knowledge_base_id: seededBaseOf(d.id, Boolean(options.knowledgeBases)) })),
    knowledge: knowledgeState(options.knowledgeBases),
    evaluation: evaluationState(options.evaluationEmpty),
    platform: platformState(USERS.platform.id, platformRoles),
    acting: options.role === 'platform' ? null : ORG_ID,
    membershipEnded: Boolean(options.membershipEnded),
    joined: [],
    signedIn: !options.signedOut,
    refreshes: 0,
    exports: 0,
  };
  // A signed-in browser: the app's (non-secret) hint that a session cookie exists.
  if (state.signedIn) await page.addInitScript(() => localStorage.setItem('novera:session', '1'));

  // Like /auth/me: the account, with the organization it acts in and the
  // role and permissions of its membership there.
  const memberships = () => {
    if (options.role === 'platform') return [];
    const own = [{ ...ORGANIZATIONS.acme, role: user.role }];
    if (options.twoOrganizations || state.joined.includes(OTHER_ORG_ID)) own.push({ ...ORGANIZATIONS.river, role: 'user' });
    return own;
  };
  const view = () => {
    if (options.role === 'platform') return { ...user, organization: null, organizations: [], organization_problem: null };
    const usable = memberships().filter((m) => !(state.membershipEnded && m.id === ORG_ID));
    const acting = usable.find((m) => m.id === state.acting);
    if (!acting) {
      return { ...user, role: null, organization_id: null, organization: null, organizations: usable.map(({ role: _r, ...o }) => o),
        organization_problem: ENDED, permissions: ['account.self'] };
    }
    const { role, ...organization } = acting;
    return {
      ...user, role, organization_id: organization.id, organization, organization_problem: null,
      organizations: usable.map(({ role: _r, ...o }) => o),
      permissions: role === user.role ? user.permissions : MEMBER_PERMISSIONS,
    };
  };

  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace(/^\/api\/v1/, '');
    const method = request.method();
    const key = `${method} ${path}`;
    const body = () => {
      try {
        return request.postDataJSON();
      } catch {
        return {};
      }
    };

    // A support session (see mock-platform's session route) acts as the
    // organization's "support" role with the approved level's permissions.
    const grant = request.headers().authorization === `Bearer ${SUPPORT_TOKEN}`
      ? state.platform.grants.find((g) => g.id === state.platform.session && g.status === 'approved') : undefined;
    if (request.headers().authorization === `Bearer ${SUPPORT_TOKEN}`) {
      if (!grant) return json(route, { detail: 'Support access has ended', code: 'support_session_ended' }, 403);
      const supportUser = {
        ...USERS.platform, role: 'support', organization_id: ORG_ID, platform_roles: platformRoles,
        permissions: SUPPORT_PERMISSIONS[grant.level ?? 'view'],
        support: { grant_id: grant.id, organization_name: grant.organization_name, level: grant.level, expires_at: grant.expires_at, break_glass: grant.break_glass },
      };
      if (key === 'GET /auth/me') return json(route, supportUser);
      if (path.startsWith('/platform/') || path.startsWith('/chat') || path.startsWith('/auth/')) {
        return json(route, { detail: 'A support session works only inside the organization it was granted for' }, 403);
      }
      const handled = handleSupportAccess(route, method, path, body, state.platform, supportUser);
      if (handled) return handled;
    }

    // ── auth ──
    // The session: the app holds no token across page loads and asks for one
    // with the (HttpOnly, so here implied) refresh cookie.
    if (key === 'POST /auth/refresh') {
      if (!state.signedIn) return json(route, { detail: 'Not signed in' }, 401);
      state.refreshes += 1;
      const wanted = body().organization_id;
      if (wanted && view().organizations.some((o: { id: string }) => o.id === wanted)) state.acting = wanted;
      return json(route, { access_token: FAKE_TOKEN, token_type: 'bearer', expires_in: 1800, organization_id: state.acting });
    }
    if (!state.signedIn && request.headers().authorization === `Bearer ${FAKE_TOKEN}`) {
      return json(route, { detail: 'Not authenticated' }, 401);
    }
    if (key === 'GET /auth/me') return state.signedIn ? json(route, view()) : json(route, { detail: 'Not authenticated' }, 401);
    if (key === 'GET /auth/organizations') return json(route, { items: view().organizations, current: state.acting });
    if (key === 'POST /auth/switch-organization') {
      const wanted = body().organization_id;
      if (!view().organizations.some((o: { id: string }) => o.id === wanted)) {
        return json(route, { detail: 'You are not a member of this organization' }, 403);
      }
      state.acting = wanted;
      return json(route, { access_token: FAKE_TOKEN, token_type: 'bearer', expires_in: 1800, user: view() });
    }
    if (key === 'POST /auth/invitations/accept-signed-in') {
      state.joined.push(OTHER_ORG_ID);
      state.acting = OTHER_ORG_ID;
      return json(route, { access_token: FAKE_TOKEN, token_type: 'bearer', expires_in: 1800, user: view() });
    }
    // Inside the organization: refused once the membership there has ended.
    if (state.membershipEnded && state.acting === ORG_ID && !path.startsWith('/auth/') && !path.startsWith('/customization/')) {
      return json(route, { detail: ENDED.message, code: ENDED.code }, 403);
    }
    if (key === 'GET /auth/registration-mode') return json(route, { mode: options.registrationMode ?? 'invite_only' });
    if (key === 'POST /auth/login') {
      const { email, password } = body();
      if (password === 'wrong-password') return json(route, { detail: 'Incorrect email or password' }, 401);
      state.signedIn = true;
      return json(route, { access_token: FAKE_TOKEN, token_type: 'bearer', expires_in: 1800, user: { ...view(), email } });
    }
    if (key === 'POST /auth/logout') {
      state.signedIn = false;
      return json(route, { message: 'ok' });
    }
    if (key === 'POST /auth/forgot-password') return json(route, { message: 'If the account exists, an email was sent.' });
    if (key === 'PUT /auth/profile') return json(route, { ...user, ...body() });
    if (key === 'POST /auth/change-password') return json(route, { message: 'Password changed successfully' });
    if (key === 'POST /auth/verify-reset-token') return json(route, { valid: true, email: 'maya.rao@acme.example' });
    if (key === 'POST /auth/reset-password') return json(route, { message: 'Password reset successfully' });
    if (key === 'POST /auth/verify-email') return json(route, { message: 'Email verified successfully' });
    if (key === 'POST /auth/register') {
      state.signedIn = true;
      return json(route, { access_token: FAKE_TOKEN, token_type: 'bearer', expires_in: 1800, user: view() });
    }
    if (key === 'POST /auth/invitations/accept') {
      state.signedIn = true;
      return json(route, { access_token: FAKE_TOKEN, token_type: 'bearer', expires_in: 1800, user: USERS.member });
    }
    if (/^GET \/auth\/invitations\/[^/]+$/.test(key)) {
      if (options.invitationToExistingAccount) {
        return json(route, { email: user.email, role: 'user', organization: ORGANIZATIONS.river.display_name,
          expires_at: '2026-11-26T10:00:00.000Z', access_until: '2027-03-31T23:59:59.000Z', existing_account: true });
      }
      return json(route, { email: 'new.analyst@acme.example', role: 'user', organization: 'Acme Lending',
        expires_at: '2026-11-26T10:00:00.000Z', access_until: null, existing_account: false });
    }

    // ── appearance ──
    if (key === 'GET /customization/current' || key === 'GET /admin/customization') return json(route, state.customization);
    if (key === 'PUT /admin/customization') {
      const update = body();
      if (update.custom_settings?.theme) state.savedThemes.push(update.custom_settings.theme);
      state.customization = {
        branding: {
          ...state.customization.branding,
          ...(update.app_name !== undefined ? { app_name: update.app_name } : {}),
          ...(update.app_tagline !== undefined ? { app_tagline: update.app_tagline } : {}),
        },
        advanced: { custom_settings: update.custom_settings ?? state.customization.advanced.custom_settings },
      };
      return json(route, state.customization);
    }
    if (key === 'POST /admin/customization/logo') {
      const kind = url.searchParams.get('logo_type');
      const fileUrl = `/uploads/branding/test_${kind}.png`;
      if (kind === 'light') state.customization.branding.logo_url = fileUrl as never;
      return json(route, { url: fileUrl, customization: state.customization });
    }

    // ── conversations ──
    if (key === 'GET /chat/conversations') {
      const view = url.searchParams.get('pinned') === 'true' ? 'pinned' : url.searchParams.get('archived') === 'true' ? 'archived'
        : url.searchParams.get('deleted') === 'true' ? 'deleted' : 'all';
      const q = (url.searchParams.get('q') ?? '').toLowerCase();
      let items = state.conversations.filter((c) =>
        view === 'pinned' ? c.is_pinned : view === 'archived' ? c.is_archived : view === 'deleted' ? !!c.deleted_at : !c.is_archived && !c.deleted_at);
      if (q) items = items.filter((c) => c.title.toLowerCase().includes(q) || (c.preview ?? '').toLowerCase().includes(q));
      return json(route, { items, next_cursor: null, retention_days: 30 });
    }
    if (key === 'GET /chat/conversations/stats') {
      return json(route, { total: state.conversations.length, pinned: state.conversations.filter((c) => c.is_pinned).length, archived: 0, deleted: 0, messages: 12 });
    }
    let match = /^\/chat\/conversations\/([^/]+)$/.exec(path);
    if (match && method === 'GET') {
      const conv = state.conversations.find((c) => c.id === match![1]) ?? state.conversations[0];
      return json(route, { ...conv, user_id: user.id, metadata: {}, context: {}, messages: options.withheldAnswer
        // Like the server: the answer's text is replaced and its sources dropped.
        ? MESSAGES.map((m) => (m.role === 'assistant' ? { ...m, content: WITHHELD_ANSWER, metadata: { withheld: true } } : m))
        : options.role === 'member'
        ? MESSAGES.map((m) => (m.role === 'assistant'
          ? { ...m, content: stripCitations(m.content), metadata: { confidence: m.metadata.confidence, grounding: memberGrounding(m.metadata.grounding), finish_reason: 'stop' } }
          : m))
        : MESSAGES.map((m) => (m.role === 'assistant' ? { ...m, metadata: { ...m.metadata, finish_reason: 'stop' } } : m)),
      has_more_before: false });
    }
    if (match && method === 'PATCH') {
      const conv = state.conversations.find((c) => c.id === match![1]);
      if (conv) Object.assign(conv, body(), body().title ? { title_source: 'user' } : {});
      return json(route, conv);
    }
    if (match && method === 'DELETE') {
      state.conversations = state.conversations.filter((c) => c.id !== match![1]);
      return json(route, { message: 'deleted' });
    }
    if (key === 'GET /chat/starters') {
      return json(route, {
        questions: options.empty ? [] : ['Who approves a group loan above the branch limit?', 'What documents are needed for client KYC?'],
        has_documents: !options.empty,
      });
    }
    if (/^\/chat\/conversations\/[^/]+\/follow-ups$/.test(path) && method === 'GET') {
      return json(route, { questions: options.followUps ?? FOLLOW_UPS });
    }
    if (key === 'POST /chat/transcribe') {
      if (options.transcript === 'unavailable') return json(route, { detail: 'Voice input is not available right now' }, 503);
      return json(route, { text: options.transcript ?? 'What documents are needed for KYC?' });
    }
    if (key === 'POST /chat') {
      if (options.chatDelayMs) await new Promise((resolve) => setTimeout(resolve, options.chatDelayMs));
      const { query, conversation_id } = body();
      const id = conversation_id ?? 'conv-new';
      if (!state.conversations.some((c) => c.id === id)) {
        state.conversations.unshift({ ...CONVERSATIONS[0], id, title: query.slice(0, 60), is_pinned: false, message_count: 2 });
      }
      const member = options.role === 'member';
      const answer = options.chatReply?.answer ?? ANSWER;
      const grounding = options.chatReply?.grounding ?? GROUNDED;
      return json(route, {
        answer: member ? stripCitations(answer) : answer, conversation_id: id, sources: member ? [] : SOURCES, citations: [],
        confidence: options.chatReply?.confidence ?? 'high', status: 'success',
        grounding: member ? memberGrounding(grounding) : grounding,
        suggestions: [],
        metadata: { searched_documents: true, finish_reason: options.chatReply?.finishReason ?? 'stop', ...(member ? {} : { chunks_used: 2 }) },
      });
    }

    // ── documents ──
    // Like the server, the document library is for administrators only.
    if ((path.startsWith('/documents') || path.startsWith('/search')) && options.role === 'member') {
      return json(route, { detail: 'Not enough permissions. Admin access required.' }, 403);
    }
    // Like the server: listing bases needs documents.read; everything else, knowledge_bases.manage.
    if (path.startsWith('/knowledge-')
      && !(user as { permissions: string[] }).permissions.includes(key === 'GET /knowledge-bases' ? 'documents.read' : 'knowledge_bases.manage')) {
      return json(route, { detail: 'You do not have permission to do that' }, 403);
    }
    const knowledge = handleKnowledge(route, method, path, url, body, state.knowledge, () => state.documents,
      (doc) => { state.documents = [doc as MockState['documents'][number], ...state.documents]; });
    if (knowledge) return knowledge;
    if (key === 'GET /documents') return json(route, { total: state.documents.length, documents: state.documents });
    match = /^\/documents\/([^/]+)\/(info|chunks|edit-stats|preview\/text)$/.exec(path);
    if (match && method === 'GET') {
      const doc = state.documents.find((d) => d.id === match![1]) ?? state.documents[0];
      if (match[2] === 'info') {
        return json(route, { ...doc, original_filename: doc.filename, file_size_mb: 2.4, has_tables: true, has_images: false, mime_type: 'application/pdf', preview_type: 'pdf', is_previewable: true });
      }
      if (match[2] === 'chunks') {
        if (!options.chunkCount) return json(route, CHUNKS);
        return json(route, Array.from({ length: options.chunkCount }, (_, i) => ({ ...CHUNKS[i % CHUNKS.length], id: `chunk-${i + 1}`, chunk_index: i, title: `Section ${i + 1}` })));
      }
      if (match[2] === 'edit-stats') return json(route, { total_chunks: 8, edited_chunks: 1, unedited_chunks: 7, total_edits: 1, edit_percentage: 12.5 });
      return json(route, { content: 'Preview text', is_truncated: false, total_size: 12, preview_size: 12 });
    }
    match = /^\/documents\/([^/]+)$/.exec(path);
    if (match && method === 'DELETE') {
      state.documents = state.documents.filter((d) => d.id !== match![1]);
      return json(route, { message: 'deleted' });
    }

    // ── support access (owners decide; administrators see who is in) ──
    if (path.startsWith('/organization/support-access')) {
      const handled = handleSupportAccess(route, method, path, body, state.platform, user as { email: string; permissions: string[] });
      if (handled) return handled;
    }

    // ── answer keys (administrators) ──
    if (path.startsWith('/evaluation') && options.role === 'member') {
      return json(route, { detail: 'Not enough permissions. Admin access required.' }, 403);
    }
    if (path.startsWith('/evaluation')) return handleEvaluation(route, method, path, url, body, state.evaluation);
    if (path.startsWith('/platform/')) {
      // Like the server: only platform accounts reach the console's API.
      if (user.role !== 'platform') return json(route, { detail: 'You do not have permission to do that' }, 403);
      const handled = await handlePlatform(route, method, path, url, body, state.platform,
        { id: user.id, email: user.email, permissions: (user as { permissions: string[] }).permissions });
      if (handled !== null) return handled;
    }

    // ── administration ──
    if (key === 'GET /admin/users') return json(route, { total: MEMBERS.length, users: MEMBERS });
    if (key === 'GET /admin/users/stats') return json(route, { total_users: 5, active_users: 4, admin_users: 2, regular_users: 3, verified_users: 4 });
    if (key === 'GET /admin/stats/system') return json(route, { total_users: 5, total_documents: 5, total_chunks: 260, active_sessions: 3, storage_used_mb: 1228.8 });
    if (key === 'GET /organization/usage') {
      return json(route, { ...USAGE, consumption: consumption(Number(url.searchParams.get('days') ?? 30), 'own_keys') });
    }
    if (key === 'GET /organization/invitations') return json(route, { items: INVITATIONS });
    if (key === 'GET /organization/audit-log') {
      const all = options.auditEvents
        ? Array.from({ length: options.auditEvents }, (_, i) => ({ ...AUDIT[i % AUDIT.length], id: `a-${i + 1}`, details: { ...AUDIT[i % AUDIT.length].details, n: i + 1 } }))
        : AUDIT;
      const start = Number(url.searchParams.get('cursor') ?? 0);
      const limit = Number(url.searchParams.get('limit') ?? 50);
      const end = start + limit;
      return json(route, { items: all.slice(start, end), next_cursor: end < all.length ? String(end) : null });
    }
    if (key === 'GET /ai/providers') return json(route, { providers: AI_PROVIDERS });
    if (key === 'GET /organization/ai-settings') return json(route, AI_SETTINGS);
    if (key === 'POST /organization/ai-settings/models') {
      return json(route, { ok: true, models: ['claude-haiku-5-5', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-fable-5-2'] });
    }

    // ── the owner's copy of the organization's data ──
    if (key === 'POST /organization/export') {
      if (!view().permissions.includes('organization.export')) {
        return json(route, { detail: 'You do not have permission to do that' }, 403);
      }
      if (state.exports >= (options.exportsLeft ?? 5)) {
        return json(route, { detail: 'At most 5 exports a day; try again tomorrow' }, 429);
      }
      state.exports += 1;
      return route.fulfill({
        status: 200,
        contentType: 'application/zip',
        headers: { 'content-disposition': 'attachment; filename="novera-export-acme-lending-2026-11-20.zip"' },
        body: Buffer.from([0x50, 0x4b, 0x05, 0x06, ...new Array(18).fill(0)]),
      });
    }

    state.unhandled.push(key);
    return json(route, { detail: `Not mocked: ${key}` }, 404);
  });

  // Branding images referenced by fixtures.
  await page.route('**/uploads/branding/**', (route) =>
    route.fulfill({ status: 200, contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="32"><rect width="120" height="32" rx="4" fill="#003c33"/></svg>' }));

  return state;
}
