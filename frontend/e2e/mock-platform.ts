/**
 * Stateful mock of /platform (the platform console), mirroring the server's
 * rules: each route needs its platform permission (403 otherwise), nobody
 * changes their own roles, the last active owner of an organization cannot
 * be removed, and deletion needs the exact name. Counts only, no content.
 * Invented content only.
 */
import type { Route } from '@playwright/test';
import { consumption } from './mock-usage';

const NOW = '2026-11-20T10:00:00.000Z';
const ago = (hours: number) => new Date(Date.parse(NOW) - hours * 3_600_000).toISOString();

/** Mirrors app.core.permissions.PLATFORM_ROLE_PERMISSIONS. */
export const PLATFORM_ROLE_PERMISSIONS: Record<string, string[]> = {
  platform_owner: ['platform.tenants.read', 'platform.tenants.manage', 'platform.support.request', 'platform.support.break_glass', 'platform.audit.read', 'platform.roles.manage'],
  platform_operator: ['platform.tenants.read', 'platform.tenants.manage'],
  platform_support: ['platform.tenants.read', 'platform.support.request'],
  platform_auditor: ['platform.tenants.read', 'platform.audit.read'],
};

export const platformPermissions = (roles: string[]) =>
  ['account.self', ...new Set(roles.flatMap((role) => PLATFORM_ROLE_PERMISSIONS[role] ?? []))];

export const ACME = '00000000-0000-4000-8000-000000000001';
export const GLOBEX = '00000000-0000-4000-8000-000000000002';

const RATE_DEFAULTS = { chat_per_minute: 600, upload_per_minute: 60, api_per_minute: 3000, chat_messages_per_day: 0, chat_concurrent: 10 };

type Member = { id: string; email: string; full_name: string | null; role: string; is_active: boolean; created_at: string; last_login: string | null };
type Org = {
  id: string; name: string; display_name: string; description: string | null; status: 'active' | 'suspended';
  suspended_at: string | null; suspended_reason: string | null;
  limits: { max_users: number | null; max_documents: number | null; max_storage_gb: number | null };
  overrides: Record<string, number>; documents: number; storage_bytes: number; created_at: string; updated_at: string;
  members: Member[];
  invitations: { id: string; email: string; role: string; status: string; created_at: string; expires_at: string; accepted_at: null; revoked_at: string | null }[];
};
/** A support grant as app.services.support.grants.grant_dict returns it. */
export type Grant = {
  id: string; organization_id: string; organization_name: string | null; requested_by: string; requested_by_email: string;
  reason: string; requested_level: 'view' | 'edit'; requested_hours: number;
  status: 'pending' | 'approved' | 'denied' | 'revoked' | 'cancelled' | 'expired'; level: 'view' | 'edit' | null; break_glass: boolean;
  decided_by_email: string | null; decided_at: string | null; expires_at: string | null; request_expires_at: string | null;
  ended_by_email: string | null; ended_at: string | null; last_session_at: string | null; created_at: string;
};

/** The token a support session carries; the mock answers /auth/me as the session when it sees it. */
export const SUPPORT_TOKEN = 'support-session-token';

type Staff = { id: string; email: string; username: string; full_name: string | null; is_active: boolean; roles: string[]; created_at: string; last_login: string | null };

export interface PlatformMockState {
  organizations: Org[];
  staff: Staff[];
  audit: Record<string, unknown>[];
  grants: Grant[];
  /** The grant behind the open support session, if any. */
  session: string | null;
}

const grant = (fields: Partial<Grant> & Pick<Grant, 'id' | 'requested_by' | 'requested_by_email' | 'reason' | 'status'>): Grant => ({
  organization_id: ACME, organization_name: 'Acme Lending', requested_level: 'view', requested_hours: 4, level: null,
  break_glass: false, decided_by_email: null, decided_at: null, expires_at: null, request_expires_at: null, ended_by_email: null,
  ended_at: null, last_session_at: null, created_at: ago(1), ...fields,
});

export function platformState(selfId: string, selfRoles: string[]): PlatformMockState {
  return {
    organizations: [
      {
        id: ACME, name: 'acme-lending', display_name: 'Acme Lending', description: 'Microfinance across three states.', status: 'active',
        suspended_at: null, suspended_reason: null, limits: { max_users: 25, max_documents: 100, max_storage_gb: 5 }, overrides: {},
        documents: 5, storage_bytes: 1.2 * 1024 ** 3, created_at: ago(24 * 200), updated_at: ago(24 * 3),
        members: [
          { id: '00000000-0000-4000-8000-0000000000a1', email: 'maya.rao@acme.example', full_name: 'Maya Rao', role: 'org_admin', is_active: true, created_at: ago(24 * 200), last_login: ago(1) },
          { id: 'u3', email: 'li.wei@acme.example', full_name: 'Li Wei', role: 'admin', is_active: true, created_at: ago(24 * 40), last_login: ago(72) },
          { id: '00000000-0000-4000-8000-0000000000b2', email: 'arjun.mehta@acme.example', full_name: 'Arjun Mehta', role: 'user', is_active: true, created_at: ago(24 * 90), last_login: ago(30) },
        ],
        invitations: [],
      },
      {
        id: GLOBEX, name: 'globex-credit', display_name: 'Globex Credit', description: null, status: 'suspended',
        suspended_at: ago(48), suspended_reason: 'Invoice overdue', limits: { max_users: null, max_documents: null, max_storage_gb: null }, overrides: {},
        documents: 0, storage_bytes: 0, created_at: ago(24 * 20), updated_at: ago(48),
        members: [
          { id: 'g1', email: 'sam.okafor@globex.example', full_name: 'Sam Okafor', role: 'admin', is_active: true, created_at: ago(24 * 19), last_login: ago(60) },
        ],
        invitations: [],
      },
    ],
    staff: [
      { id: selfId, email: 'ops@novera.example', username: 'ops', full_name: 'Platform Ops', is_active: true, roles: selfRoles, created_at: ago(24 * 30), last_login: ago(0.1) },
      { id: 'staff-2', email: 'dana.support@novera.example', username: 'dana', full_name: 'Dana Support', is_active: true, roles: ['platform_support'], created_at: ago(24 * 10), last_login: ago(5) },
    ],
    audit: [
      { id: 'p1', created_at: ago(48), organization_id: null, subject_organization_id: GLOBEX, actor_user_id: selfId, actor_email: 'ops@novera.example', actor_role: 'platform', action: 'organization.suspended', outcome: 'success', target_type: 'organization', target_id: GLOBEX, ip_address: '203.0.113.9', user_agent: 'Mozilla/5.0', request_id: 'req-p1', details: { reason: 'Invoice overdue' } },
      { id: 'p2', created_at: ago(24 * 20), organization_id: null, subject_organization_id: GLOBEX, actor_user_id: selfId, actor_email: 'ops@novera.example', actor_role: 'platform', action: 'organization.created', outcome: 'success', target_type: 'organization', target_id: GLOBEX, ip_address: '203.0.113.9', user_agent: 'Mozilla/5.0', request_id: 'req-p2', details: { name: 'globex-credit' } },
    ],
    grants: [
      grant({
        id: 'grant-dana', requested_by: 'staff-2', requested_by_email: 'dana.support@novera.example', status: 'pending',
        reason: 'Ticket 4821: answers about group loans cite the wrong policy page.', requested_level: 'edit', requested_hours: 8,
        created_at: ago(2), request_expires_at: ago(-24 * 7 + 2),
      }),
      grant({
        id: 'grant-ops', requested_by: selfId, requested_by_email: 'ops@novera.example', status: 'approved',
        reason: 'Ticket 4790: the interest rate schedule fails to reprocess.', level: 'view', created_at: ago(5),
        decided_by_email: 'maya.rao@acme.example', decided_at: ago(4), expires_at: ago(-3),
      }),
      grant({
        id: 'grant-old', requested_by: selfId, requested_by_email: 'ops@novera.example', status: 'denied',
        reason: 'Ticket 4702: check the branding import.', created_at: ago(24 * 9),
        decided_by_email: 'maya.rao@acme.example', decided_at: ago(24 * 9 - 1),
      }),
    ],
    session: null,
  };
}

/** Owner side of support access (/organization/support-access), as app/api/endpoints/support_access.py. */
export function handleSupportAccess(
  route: Route, method: string, path: string, body: () => any, state: PlatformMockState,
  actor: { email: string; permissions: string[] },
) {
  const mine = () => state.grants.filter((g) => g.organization_id === ACME);
  if (path === '/organization/support-access/active' && method === 'GET') {
    if (!actor.permissions.includes('audit.read')) return json(route, { detail: 'You do not have permission to do that' }, 403);
    return json(route, { items: mine().filter((g) => g.status === 'approved') });
  }
  if (!path.startsWith('/organization/support-access')) return null;
  if (!actor.permissions.includes('support.approve')) return json(route, { detail: 'You do not have permission to do that' }, 403);
  if (path === '/organization/support-access' && method === 'GET') return json(route, { items: mine(), max_hours: 72 });
  const action = /^\/organization\/support-access\/([^/]+)\/(approve|deny|revoke)$/.exec(path);
  if (action && method === 'POST') {
    const found = mine().find((g) => g.id === action[1]);
    if (!found) return json(route, { detail: 'Support request not found' }, 404);
    const now = new Date().toISOString();
    if (action[2] === 'revoke') {
      if (found.status !== 'approved') return json(route, { detail: 'Only active access can be revoked' }, 409);
      Object.assign(found, { status: 'revoked', ended_at: now, ended_by_email: actor.email });
    } else {
      if (found.status !== 'pending') return json(route, { detail: 'This request was already decided' }, 409);
      const { level, hours } = action[2] === 'approve' ? body() : { level: null, hours: 0 };
      Object.assign(found, action[2] === 'approve'
        ? { status: 'approved', level, expires_at: new Date(Date.now() + hours * 3_600_000).toISOString() }
        : { status: 'denied' }, { decided_at: now, decided_by_email: actor.email, request_expires_at: null });
    }
    return json(route, found);
  }
  return null;
}

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

const OWNER = 'org_admin';
const activeMembers = (org: Org) => org.members.filter((m) => m.is_active);
const owners = (org: Org) => org.members.filter((m) => m.role === OWNER);
const counts = (org: Org) => ({
  members: org.members.length, active_members: activeMembers(org).length,
  owners: owners(org).filter((m) => m.is_active).length, documents: org.documents, storage_bytes: org.storage_bytes,
});
const rateLimits = (org: Org) => ({ ...RATE_DEFAULTS, ...org.overrides });
const view = (org: Org) => ({
  id: org.id, name: org.name, display_name: org.display_name, description: org.description, status: org.status,
  suspended_at: org.suspended_at, suspended_reason: org.suspended_reason, limits: org.limits, rate_limits: rateLimits(org),
  counts: counts(org), created_at: org.created_at, updated_at: org.updated_at,
});
const quota = (limit: number | null, used: number) => ({
  limit, used, remaining: limit == null ? null : Math.max(limit - used, 0), percent: limit == null ? null : Math.round((used / limit) * 100),
});
const detail = (org: Org) => ({
  ...view(org),
  quotas: {
    users: quota(org.limits.max_users, activeMembers(org).length),
    documents: quota(org.limits.max_documents, org.documents),
    storage_bytes: quota(org.limits.max_storage_gb == null ? null : org.limits.max_storage_gb * 1024 ** 3, org.storage_bytes),
    pending_invitations: org.invitations.filter((i) => i.status === 'pending').length,
  },
  owners: owners(org),
});

/** The permission each route needs, as in app/api/route_policy.py. */
function needed(method: string, path: string): string {
  if (path.endsWith('/break-glass')) return 'platform.support.break_glass';
  if (path.endsWith('/support-requests') || path.startsWith('/platform/support-grants')) return 'platform.support.request';
  if (path.startsWith('/platform/staff')) return 'platform.roles.manage';
  if (path === '/platform/audit-log') return 'platform.audit.read';
  return method === 'GET' ? 'platform.tenants.read' : 'platform.tenants.manage';
}

export async function handlePlatform(
  route: Route, method: string, path: string, url: URL, body: () => any,
  state: PlatformMockState, actor: { id: string; email: string; permissions: string[] },
) {
  if (!actor.permissions.includes(needed(method, path))) return json(route, { detail: 'You do not have permission to do that' }, 403);

  const record = (action: string, org: Org | null, details: Record<string, unknown> = {}) => {
    state.audit.unshift({
      id: `p${state.audit.length + 1}-${Date.now()}`, created_at: new Date().toISOString(), organization_id: null,
      subject_organization_id: org?.id ?? null, actor_user_id: actor.id, actor_email: actor.email, actor_role: 'platform',
      action, outcome: 'success', target_type: org ? 'organization' : 'user', target_id: org?.id ?? null,
      ip_address: '203.0.113.9', user_agent: 'Mozilla/5.0', request_id: `req-${state.audit.length + 1}`, details,
    });
  };

  if (path === '/platform/overview' && method === 'GET') {
    const orgs = state.organizations;
    return json(route, {
      totals: {
        organizations: orgs.length,
        active_organizations: orgs.filter((o) => o.status === 'active').length,
        suspended_organizations: orgs.filter((o) => o.status === 'suspended').length,
        organizations_without_owner: orgs.filter((o) => counts(o).owners === 0).length,
        members: orgs.reduce((n, o) => n + o.members.length, 0),
        documents: orgs.reduce((n, o) => n + o.documents, 0),
        storage_bytes: orgs.reduce((n, o) => n + o.storage_bytes, 0),
      },
    });
  }

  if (path === '/platform/usage' && method === 'GET') {
    const days = Number(url.searchParams.get('days') ?? 30);
    // Largest first, as metering.ranking orders them; Globex used nothing.
    const acme = state.organizations.find((o) => o.id === ACME);
    const usage = consumption(days, 'all');
    return json(route, {
      days, since: usage.since,
      organizations: acme ? [{
        organization_id: ACME, display_name: acme.display_name, tokens: usage.tokens, cost_usd: usage.cost_usd,
        requests: Object.values(usage.requests).reduce((n, r) => n + r, 0), model_calls: 1712,
        unpriced_calls: usage.unpriced_calls, storage_bytes: acme.storage_bytes,
      }] : [],
    });
  }

  if (path === '/platform/organizations' && method === 'GET') {
    const search = (url.searchParams.get('search') ?? '').toLowerCase();
    const status = url.searchParams.get('status');
    const skip = Number(url.searchParams.get('skip') ?? 0);
    const limit = Number(url.searchParams.get('limit') ?? 20);
    const all = state.organizations.filter((o) => (!status || o.status === status)
      && (!search || o.name.includes(search) || o.display_name.toLowerCase().includes(search)));
    return json(route, { total: all.length, items: all.slice(skip, skip + limit).map(view) });
  }

  if (path === '/platform/organizations' && method === 'POST') {
    const input = body();
    const name = String(input.name ?? '').toLowerCase();
    if (state.organizations.some((o) => o.name === name)) return json(route, { detail: `An organization named '${name}' already exists` }, 409);
    const org: Org = {
      id: `00000000-0000-4000-8000-${String(state.organizations.length + 1).padStart(12, '0')}`, name, display_name: input.display_name,
      description: input.description ?? null, status: 'active', suspended_at: null, suspended_reason: null,
      limits: { max_users: input.max_users ?? null, max_documents: input.max_documents ?? null, max_storage_gb: input.max_storage_gb ?? null },
      overrides: {}, documents: 0, storage_bytes: 0, created_at: NOW, updated_at: NOW, members: [], invitations: [],
    };
    state.organizations.unshift(org);
    record('organization.created', org, { name });
    const result: Record<string, unknown> = { organization: view(org) };
    if (input.owner_email) {
      const invitation = { id: `oi-${Date.now()}`, email: input.owner_email, role: OWNER, status: 'pending', created_at: NOW, expires_at: ago(-24 * 7), accepted_at: null, revoked_at: null };
      org.invitations.push(invitation);
      result.owner_invitation = { ...invitation, email_sent: false, invite_url: `http://localhost/accept-invite?token=mock-${org.name}` };
    }
    return json(route, result, 201);
  }

  const match = /^\/platform\/organizations\/([^/]+)(\/.*)?$/.exec(path);
  if (match) {
    const org = state.organizations.find((o) => o.id === match[1]);
    if (!org) return json(route, { detail: 'Organization not found' }, 404);
    const rest = match[2] ?? '';

    if (rest === '' && method === 'GET') return json(route, detail(org));
    if (rest === '' && method === 'PATCH') {
      const update = body();
      for (const key of ['display_name', 'description'] as const) if (key in update) org[key] = update[key];
      for (const key of ['max_users', 'max_documents', 'max_storage_gb'] as const) if (key in update) org.limits[key] = update[key];
      org.updated_at = new Date().toISOString();
      record('organization.updated', org, { fields: Object.keys(update) });
      return json(route, view(org));
    }
    if (rest === '' && method === 'DELETE') {
      if (body().confirm_name !== org.name) return json(route, { detail: 'Confirmation does not match the organization name' }, 400);
      state.organizations = state.organizations.filter((o) => o.id !== org.id);
      record('organization.deleted', org, { name: org.name });
      return json(route, { organization_id: org.id, removed: { users: org.members.length, documents: org.documents, files_removed: 0 } });
    }
    if (rest === '/suspend' && method === 'POST') {
      Object.assign(org, { status: 'suspended', suspended_at: new Date().toISOString(), suspended_reason: body().reason });
      record('organization.suspended', org, { reason: body().reason });
      return json(route, view(org));
    }
    if (rest === '/reactivate' && method === 'POST') {
      Object.assign(org, { status: 'active', suspended_at: null, suspended_reason: null });
      record('organization.reactivated', org);
      return json(route, view(org));
    }
    if (rest === '/usage' && method === 'GET') {
      return json(route, { organization_id: org.id, consumption: consumption(Number(url.searchParams.get('days') ?? 30), 'all') });
    }
    if (rest === '/rate-limits' && method === 'GET') return json(route, { effective: rateLimits(org), overrides: org.overrides });
    if (rest === '/rate-limits' && method === 'PUT') {
      org.overrides = Object.fromEntries(Object.entries(body()).filter(([, v]) => v !== null)) as Record<string, number>;
      record('organization.limits_changed', org, { rate_limits: org.overrides });
      return json(route, { effective: rateLimits(org), overrides: org.overrides });
    }
    if (rest === '/members' && method === 'GET') {
      const search = (url.searchParams.get('search') ?? '').toLowerCase();
      const people = org.members
        .filter((m) => !search || m.email.includes(search) || (m.full_name ?? '').toLowerCase().includes(search))
        .sort((a, b) => Number(b.role === OWNER) - Number(a.role === OWNER));
      return json(route, { total: people.length, items: people.slice(0, Number(url.searchParams.get('limit') ?? 20)) });
    }
    if (rest === '/owners' && method === 'POST') {
      const person = org.members.find((m) => m.id === body().user_id);
      if (!person) return json(route, { detail: 'Member not found' }, 404);
      if (!person.is_active) return json(route, { detail: 'Only active members can become owners' }, 409);
      person.role = OWNER;
      record('organization.owner_appointed', org, { email: person.email });
      return json(route, person);
    }
    const owner = /^\/owners\/([^/]+)$/.exec(rest);
    if (owner && method === 'DELETE') {
      const person = org.members.find((m) => m.id === owner[1] && m.role === OWNER);
      if (!person) return json(route, { detail: 'Owner not found' }, 404);
      if (person.is_active && owners(org).filter((m) => m.is_active && m.id !== person.id).length === 0) {
        return json(route, { detail: 'Appoint another owner first: an organization keeps at least one active owner' }, 409);
      }
      person.role = 'admin';
      record('organization.owner_removed', org, { email: person.email });
      return json(route, person);
    }
    if (rest === '/owner-invitations' && method === 'GET') return json(route, { items: org.invitations });
    if (rest === '/owner-invitations' && method === 'POST') {
      const invitation = { id: `oi-${Date.now()}`, email: body().email, role: OWNER, status: 'pending', created_at: new Date().toISOString(), expires_at: ago(-24 * 7), accepted_at: null, revoked_at: null };
      org.invitations.unshift(invitation);
      record('invitation.created', org, { email: invitation.email, role: OWNER });
      return json(route, { ...invitation, email_sent: false, invite_url: `http://localhost/accept-invite?token=mock-${invitation.id}` }, 201);
    }
    const invite = /^\/owner-invitations\/([^/]+)$/.exec(rest);
    if (invite && method === 'DELETE') {
      const invitation = org.invitations.find((i) => i.id === invite[1]);
      if (!invitation) return json(route, { detail: 'Invitation not found' }, 404);
      Object.assign(invitation, { status: 'revoked', revoked_at: new Date().toISOString() });
      record('invitation.revoked', org, { email: invitation.email });
      return json(route, invitation);
    }
  }

  if (path === '/platform/audit-log' && method === 'GET') {
    const subject = url.searchParams.get('organization_id');
    const action = url.searchParams.get('action') ?? '';
    const items = state.audit.filter((e) => (!subject || e.subject_organization_id === subject) && String(e.action).startsWith(action));
    const start = Number(url.searchParams.get('cursor') ?? 0);
    const end = start + Number(url.searchParams.get('limit') ?? 50);
    return json(route, { items: items.slice(start, end), next_cursor: end < items.length ? String(end) : null });
  }

  const orgGrants = /^\/platform\/organizations\/([^/]+)\/(support-grants|support-requests|break-glass)$/.exec(path);
  if (orgGrants) {
    const org = state.organizations.find((o) => o.id === orgGrants[1]);
    if (!org) return json(route, { detail: 'Organization not found' }, 404);
    if (orgGrants[2] === 'support-grants') return json(route, { items: state.grants.filter((g) => g.organization_id === org.id) });
    if (org.status !== 'active') return json(route, { detail: 'This organization is suspended' }, 409);
    const glass = orgGrants[2] === 'break-glass';
    const input = body();
    const open = state.grants.find((g) => g.organization_id === org.id && g.requested_by === actor.id && (g.status === 'pending' || g.status === 'approved'));
    if (open && !(glass && open.status === 'pending')) return json(route, { detail: 'You already have an open request or access here' }, 409);
    if (open) open.status = 'cancelled';
    const created = grant({
      id: `grant-${state.grants.length + 1}`, organization_id: org.id, organization_name: org.display_name,
      requested_by: actor.id, requested_by_email: actor.email, reason: input.reason, created_at: new Date().toISOString(),
      ...(glass
        ? { status: 'approved', break_glass: true, level: 'view', requested_hours: 1, expires_at: new Date(Date.now() + 3_600_000).toISOString() }
        : { status: 'pending', requested_level: input.level, requested_hours: input.hours, request_expires_at: new Date(Date.now() + 7 * 24 * 3_600_000).toISOString() }),
    });
    state.grants.unshift(created);
    record(glass ? 'support.break_glass' : 'support.requested', org, { reason: input.reason });
    return json(route, { ...created, owners_notified: owners(org).length, email_sent: true }, 201);
  }
  if (path === '/platform/support-grants' && method === 'GET') {
    return json(route, { items: state.grants.filter((g) => g.requested_by === actor.id) });
  }
  const own = /^\/platform\/support-grants\/([^/]+)\/(session|cancel)$/.exec(path);
  if (own && method === 'POST') {
    const found = state.grants.find((g) => g.id === own[1] && g.requested_by === actor.id);
    if (!found) return json(route, { detail: 'Support grant not found' }, 404);
    if (own[2] === 'cancel') {
      if (found.status !== 'pending') return json(route, { detail: 'Only a waiting request can be withdrawn' }, 409);
      Object.assign(found, { status: 'cancelled', ended_at: new Date().toISOString(), ended_by_email: actor.email });
      return json(route, found);
    }
    if (found.status !== 'approved') return json(route, { detail: 'This access is not active' }, 409);
    found.last_session_at = new Date().toISOString();
    state.session = found.id;
    return json(route, { access_token: SUPPORT_TOKEN, expires_at: new Date(Date.now() + 30 * 60_000).toISOString(), grant: found });
  }

  if (path === '/platform/staff' && method === 'GET') return json(route, { items: state.staff });
  const staff = /^\/platform\/staff\/([^/]+)\/(roles|deactivate|reactivate)$/.exec(path);
  if (staff) {
    const person = state.staff.find((s) => s.id === staff[1]);
    if (!person) return json(route, { detail: 'Staff member not found' }, 404);
    if (person.id === actor.id) return json(route, { detail: 'You cannot change your own platform access' }, 403);
    if (staff[2] === 'roles' && method === 'PUT') {
      person.roles = body().roles;
      record('platform.roles_changed', null, { email: person.email, roles: person.roles });
      return json(route, person);
    }
    if (method === 'POST') {
      person.is_active = staff[2] === 'reactivate';
      record(person.is_active ? 'platform.staff_reactivated' : 'platform.staff_deactivated', null, { email: person.email });
      return json(route, person);
    }
  }

  return null;
}
