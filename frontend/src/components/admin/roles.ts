/**
 * Client copy of app/services/tenancy/roles.py so the UI only offers what the
 * server will accept. The server stays the authority; this avoids dead ends.
 */
export type Role = 'user' | 'admin' | 'org_admin' | 'platform';

export const ROLE_LABEL: Record<string, string> = {
  user: 'Member',
  admin: 'Administrator',
  org_admin: 'Organization owner',
  platform: 'Novera staff',
  support: 'Novera support',
};

export const ROLE_HINT: Record<string, string> = {
  user: 'Asks questions and reads documents.',
  admin: 'Also uploads documents and manages members, models and branding.',
  org_admin: 'The owner, appointed or removed through the platform console.',
};

interface Person { id: string; role: string | null }

/**
 * Roles an organization administrator may hand out (create, invite, change).
 * Owners are appointed through the platform console; the platform role is
 * never granted inside an organization.
 */
export function grantableRoles(_actor?: Person | null): Role[] {
  return ['user', 'admin'];
}

/** May the actor change this member's role, status or account? */
export function canManage(actor: Person | null | undefined, target: Person): boolean {
  if (!actor || actor.id === target.id) return false;
  return target.role !== 'org_admin' && target.role !== 'platform';
}

/** Mirrors the reset-password endpoint: an owner's password is changed only by the owner. */
export function canResetPassword(actor: Person | null | undefined, target: Person): boolean {
  if (!actor || actor.id === target.id) return false;
  return target.role !== 'org_admin' && target.role !== 'platform';
}
