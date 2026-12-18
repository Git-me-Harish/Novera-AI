/**
 * The platform console's API (app/api/endpoints/platform.py): how Novera's
 * staff run the service. Same transport and sign-in as the rest of the app.
 *
 * Staff see organizations as metadata and counts, never their documents,
 * conversations or settings; nothing here returns customer content.
 */
import { apiClient as client, type AuditEvent, type Consumption, type QuotaEntry } from './api';
import type { SupportGrant, SupportLevel } from './support';

export type PlatformRole = 'platform_owner' | 'platform_operator' | 'platform_support' | 'platform_auditor';
export const PLATFORM_ROLES: PlatformRole[] = ['platform_owner', 'platform_operator', 'platform_support', 'platform_auditor'];

export const PLATFORM_ROLE_LABEL: Record<PlatformRole, string> = {
  platform_owner: 'Platform owner',
  platform_operator: 'Operator',
  platform_support: 'Support',
  platform_auditor: 'Auditor',
};

export const PLATFORM_ROLE_HINT: Record<PlatformRole, string> = {
  platform_owner: 'Everything, including who holds which platform role and emergency access.',
  platform_operator: 'Creates, suspends, limits and deletes organizations.',
  platform_support: 'Sees organizations and asks their owners for support access.',
  platform_auditor: 'Reads the platform audit log.',
};

export interface OrganizationCounts {
  members: number;
  active_members: number;
  owners: number;
  documents: number;
  storage_bytes: number;
}

export interface PlatformOrganization {
  id: string;
  name: string;
  display_name: string;
  description: string | null;
  status: 'active' | 'suspended';
  suspended_at: string | null;
  suspended_reason: string | null;
  limits: { max_users: number | null; max_documents: number | null; max_storage_gb: number | null };
  rate_limits: RateLimits;
  counts: OrganizationCounts;
  created_at: string | null;
  updated_at: string | null;
}

export interface PlatformMember {
  id: string;
  email: string;
  full_name: string | null;
  role: string;
  is_active: boolean;
  created_at: string | null;
  last_login: string | null;
}

export interface PlatformOrganizationDetail extends PlatformOrganization {
  quotas: { users: QuotaEntry; documents: QuotaEntry; storage_bytes: QuotaEntry; pending_invitations: number | null };
  owners: PlatformMember[];
}

export interface RateLimits {
  chat_per_minute: number;
  upload_per_minute: number;
  api_per_minute: number;
  chat_messages_per_day: number;
  /** Answers being prepared at the same moment, across all servers. */
  chat_concurrent: number;
}

export interface OrganizationUsageRow {
  organization_id: string;
  display_name: string | null;
  tokens: number;
  cost_usd: number;
  requests: number;
  model_calls: number;
  unpriced_calls: number;
  storage_bytes: number;
}

export interface UsageRanking {
  days: number;
  since: string;
  organizations: OrganizationUsageRow[];
}

export interface OwnerInvitation {
  id: string;
  email: string;
  role: string;
  status: 'pending' | 'accepted' | 'revoked' | 'expired';
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
}

export interface SentOwnerInvitation extends OwnerInvitation {
  email_sent: boolean;
  invite_url: string;
}

export interface PlatformTotals {
  organizations: number;
  active_organizations: number;
  suspended_organizations: number;
  organizations_without_owner: number;
  members: number;
  documents: number;
  storage_bytes: number;
}

export interface StaffMember {
  id: string;
  email: string;
  username: string;
  full_name: string | null;
  is_active: boolean;
  roles: PlatformRole[];
  created_at: string | null;
  last_login: string | null;
}

export interface OrganizationInput {
  name: string;
  display_name: string;
  description?: string | null;
  max_users?: number | null;
  max_documents?: number | null;
  max_storage_gb?: number | null;
  owner_email?: string;
}

export type OrganizationUpdate = Partial<Pick<OrganizationInput,
  'display_name' | 'description' | 'max_users' | 'max_documents' | 'max_storage_gb'>>;

const base = (id: string) => `/platform/organizations/${id}`;

export interface SentSupportRequest extends SupportGrant {
  owners_notified: number;
  email_sent: boolean;
}

export interface SupportSessionStart {
  access_token: string;
  expires_at: string;
  grant: SupportGrant;
}

export const platformApi = {
  async overview(): Promise<PlatformTotals> {
    return (await client.get<{ totals: PlatformTotals }>('/platform/overview')).data.totals;
  },

  async listOrganizations(params: { search?: string; status?: 'active' | 'suspended'; skip?: number; limit?: number } = {}):
    Promise<{ total: number; items: PlatformOrganization[] }> {
    return (await client.get('/platform/organizations', { params: { ...params, search: params.search || undefined } })).data;
  },

  async createOrganization(input: OrganizationInput):
    Promise<{ organization: PlatformOrganization; owner_invitation?: SentOwnerInvitation }> {
    return (await client.post('/platform/organizations', input)).data;
  },

  async getOrganization(id: string): Promise<PlatformOrganizationDetail> {
    return (await client.get<PlatformOrganizationDetail>(base(id))).data;
  },

  async updateOrganization(id: string, update: OrganizationUpdate): Promise<PlatformOrganization> {
    return (await client.patch<PlatformOrganization>(base(id), update)).data;
  },

  async suspendOrganization(id: string, reason: string): Promise<PlatformOrganization> {
    return (await client.post<PlatformOrganization>(`${base(id)}/suspend`, { reason })).data;
  },

  async reactivateOrganization(id: string): Promise<PlatformOrganization> {
    return (await client.post<PlatformOrganization>(`${base(id)}/reactivate`)).data;
  },

  async deleteOrganization(id: string, confirmName: string):
    Promise<{ organization_id: string; removed: { users: number; documents: number; files_removed: number } }> {
    return (await client.delete(base(id), { data: { confirm_name: confirmName } })).data;
  },

  async usage(days = 30): Promise<UsageRanking> {
    return (await client.get<UsageRanking>('/platform/usage', { params: { days } })).data;
  },

  async organizationUsage(id: string, days = 30): Promise<Consumption> {
    return (await client.get<{ consumption: Consumption }>(`${base(id)}/usage`, { params: { days } })).data.consumption;
  },

  async getRateLimits(id: string): Promise<{ effective: RateLimits; overrides: Partial<RateLimits> }> {
    return (await client.get(`${base(id)}/rate-limits`)).data;
  },

  async setRateLimits(id: string, overrides: Partial<Record<keyof RateLimits, number | null>>):
    Promise<{ effective: RateLimits; overrides: Partial<RateLimits> }> {
    return (await client.put(`${base(id)}/rate-limits`, overrides)).data;
  },

  async listMembers(id: string, params: { search?: string; skip?: number; limit?: number } = {}):
    Promise<{ total: number; items: PlatformMember[] }> {
    return (await client.get(`${base(id)}/members`, { params: { ...params, search: params.search || undefined } })).data;
  },

  async appointOwner(id: string, userId: string): Promise<PlatformMember> {
    return (await client.post<PlatformMember>(`${base(id)}/owners`, { user_id: userId })).data;
  },

  async removeOwner(id: string, userId: string): Promise<PlatformMember> {
    return (await client.delete<PlatformMember>(`${base(id)}/owners/${userId}`)).data;
  },

  async listOwnerInvitations(id: string): Promise<OwnerInvitation[]> {
    return (await client.get<{ items: OwnerInvitation[] }>(`${base(id)}/owner-invitations`)).data.items;
  },

  async inviteOwner(id: string, email: string): Promise<SentOwnerInvitation> {
    return (await client.post<SentOwnerInvitation>(`${base(id)}/owner-invitations`, { email })).data;
  },

  async revokeOwnerInvitation(id: string, invitationId: string): Promise<OwnerInvitation> {
    return (await client.delete<OwnerInvitation>(`${base(id)}/owner-invitations/${invitationId}`)).data;
  },

  async auditLog(params: {
    organization_id?: string;
    action?: string;
    outcome?: AuditEvent['outcome'];
    since?: string;
    until?: string;
    limit?: number;
    cursor?: string | null;
  } = {}): Promise<{ items: AuditEvent[]; next_cursor: string | null }> {
    return (await client.get('/platform/audit-log', { params: { ...params, cursor: params.cursor || undefined } })).data;
  },

  async listOrganizationSupportGrants(id: string): Promise<SupportGrant[]> {
    return (await client.get<{ items: SupportGrant[] }>(`${base(id)}/support-grants`)).data.items;
  },

  async requestSupport(id: string, input: { reason: string; level: SupportLevel; hours: number }): Promise<SentSupportRequest> {
    return (await client.post<SentSupportRequest>(`${base(id)}/support-requests`, input)).data;
  },

  async breakGlass(id: string, reason: string): Promise<SentSupportRequest> {
    return (await client.post<SentSupportRequest>(`${base(id)}/break-glass`, { reason })).data;
  },

  async mySupportGrants(): Promise<SupportGrant[]> {
    return (await client.get<{ items: SupportGrant[] }>('/platform/support-grants')).data.items;
  },

  async startSupportSession(grantId: string): Promise<SupportSessionStart> {
    return (await client.post<SupportSessionStart>(`/platform/support-grants/${grantId}/session`)).data;
  },

  async cancelSupportGrant(grantId: string): Promise<SupportGrant> {
    return (await client.post<SupportGrant>(`/platform/support-grants/${grantId}/cancel`)).data;
  },

  async listStaff(): Promise<StaffMember[]> {
    return (await client.get<{ items: StaffMember[] }>('/platform/staff')).data.items;
  },

  async setStaffRoles(userId: string, roles: PlatformRole[]): Promise<StaffMember> {
    return (await client.put<StaffMember>(`/platform/staff/${userId}/roles`, { roles })).data;
  },

  async setStaffActive(userId: string, active: boolean): Promise<StaffMember> {
    return (await client.post<StaffMember>(`/platform/staff/${userId}/${active ? 'reactivate' : 'deactivate'}`)).data;
  },
};

export default platformApi;
