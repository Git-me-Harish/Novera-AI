/**
 * Support access (app/services/support): Novera's staff inside an
 * organization only as its owner allows. The organization's side is here;
 * the staff side is in ./platform.ts.
 */
import { apiClient as client } from './api';

export type SupportLevel = 'view' | 'edit';
export type SupportStatus = 'pending' | 'approved' | 'denied' | 'revoked' | 'cancelled' | 'expired';

export interface SupportGrant {
  id: string;
  organization_id: string;
  organization_name: string | null;
  requested_by_email: string;
  reason: string;
  requested_level: SupportLevel;
  requested_hours: number;
  status: SupportStatus;
  level: SupportLevel | null;
  break_glass: boolean;
  decided_by_email: string | null;
  decided_at: string | null;
  expires_at: string | null;
  request_expires_at: string | null;
  ended_by_email: string | null;
  ended_at: string | null;
  last_session_at: string | null;
  created_at: string;
}

export const SUPPORT_LEVEL_LABEL: Record<SupportLevel, string> = { view: 'View', edit: 'Edit' };

export const SUPPORT_LEVEL_HINT: Record<SupportLevel, string> = {
  view: 'Reads documents, search, settings, usage, the audit log, answer keys and the member list. Changes nothing.',
  edit: 'View, plus correcting documents and chunks, AI and branding settings, and answer keys.',
};

/** Never allowed at any level. Shown wherever someone decides. */
export const SUPPORT_NEVER = 'Never: chat, members’ conversations, inviting or managing people, roles, approving support access, or deleting or exporting the organization.';

export const SUPPORT_STATUS_LABEL: Record<SupportStatus, string> = {
  pending: 'Waiting for approval',
  approved: 'Active',
  denied: 'Declined',
  revoked: 'Revoked',
  cancelled: 'Withdrawn',
  expired: 'Expired',
};

/** Durations an owner may choose, capped by the server's maximum. */
export const SUPPORT_HOURS = [1, 4, 8, 24, 72];

export const supportAccessApi = {
  async list(): Promise<{ items: SupportGrant[]; max_hours: number }> {
    return (await client.get('/organization/support-access')).data;
  },

  async active(): Promise<SupportGrant[]> {
    return (await client.get<{ items: SupportGrant[] }>('/organization/support-access/active')).data.items;
  },

  async approve(id: string, level: SupportLevel, hours: number): Promise<SupportGrant> {
    return (await client.post<SupportGrant>(`/organization/support-access/${id}/approve`, { level, hours })).data;
  },

  async deny(id: string): Promise<SupportGrant> {
    return (await client.post<SupportGrant>(`/organization/support-access/${id}/deny`)).data;
  },

  async revoke(id: string): Promise<SupportGrant> {
    return (await client.post<SupportGrant>(`/organization/support-access/${id}/revoke`)).data;
  },
};

export default supportAccessApi;
