/**
 * Knowledge bases and groups (app/api/endpoints/knowledge_bases.py): which
 * documents each person's answers may draw on. Owners and administrators
 * reach every base; members reach the open bases and the bases granted to
 * their groups.
 */
import { apiClient as client } from './api';

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string | null;
  /** The General base: open to everyone, cannot be closed or deleted. */
  is_default: boolean;
  open_to_organization: boolean;
  document_count: number;
  group_ids: string[];
  created_at: string | null;
  updated_at: string | null;
}

export interface KnowledgeGroupMember {
  user_id: string;
  email: string;
  full_name: string | null;
}

export interface KnowledgeGroup {
  id: string;
  name: string;
  description: string | null;
  members: KnowledgeGroupMember[];
  knowledge_base_ids: string[];
  created_at: string | null;
}

export interface MemberReach {
  user_id: string;
  group_ids: string[];
  /** Owners and administrators reach every base. */
  all_bases: boolean;
  /** The bases a member reaches; null when ``all_bases``. */
  knowledge_base_ids: string[] | null;
}

export interface BaseInput {
  name?: string;
  description?: string | null;
  open_to_organization?: boolean;
}

export interface GroupInput {
  name?: string;
  description?: string | null;
}

/** The most documents one move request may carry (the server's limit). */
export const MAX_MOVE = 200;

/** Who can read a base, in words. */
export function readersLabel(base: KnowledgeBase, groups: KnowledgeGroup[]): string {
  if (base.open_to_organization) return 'Everyone in the organization';
  const names = base.group_ids
    .map((id) => groups.find((g) => g.id === id)?.name)
    .filter((name): name is string => Boolean(name));
  if (names.length === 0) return 'Only owners and administrators';
  return names.length <= 2 ? names.join(' and ') : `${names.slice(0, 2).join(', ')} and ${names.length - 2} more`;
}

export const knowledgeApi = {
  async bases(): Promise<KnowledgeBase[]> {
    return (await client.get<{ items: KnowledgeBase[] }>('/knowledge-bases')).data.items;
  },

  async createBase(input: BaseInput & { name: string }): Promise<KnowledgeBase> {
    return (await client.post('/knowledge-bases', input)).data;
  },

  async updateBase(id: string, input: BaseInput): Promise<KnowledgeBase> {
    return (await client.patch(`/knowledge-bases/${id}`, input)).data;
  },

  async deleteBase(id: string): Promise<void> {
    await client.delete(`/knowledge-bases/${id}`);
  },

  /** Replace the groups that may read a base. */
  async setBaseGroups(id: string, groupIds: string[]): Promise<KnowledgeBase> {
    return (await client.put(`/knowledge-bases/${id}/groups`, { group_ids: groupIds })).data;
  },

  async groups(): Promise<KnowledgeGroup[]> {
    return (await client.get<{ items: KnowledgeGroup[] }>('/knowledge-groups')).data.items;
  },

  async createGroup(input: GroupInput & { name: string }): Promise<KnowledgeGroup> {
    return (await client.post('/knowledge-groups', input)).data;
  },

  async updateGroup(id: string, input: GroupInput): Promise<KnowledgeGroup> {
    return (await client.patch(`/knowledge-groups/${id}`, input)).data;
  },

  async deleteGroup(id: string): Promise<void> {
    await client.delete(`/knowledge-groups/${id}`);
  },

  /** Replace a group's members. */
  async setGroupMembers(id: string, userIds: string[]): Promise<KnowledgeGroup> {
    return (await client.put(`/knowledge-groups/${id}/members`, { user_ids: userIds })).data;
  },

  async reach(): Promise<MemberReach[]> {
    return (await client.get<{ items: MemberReach[] }>('/knowledge-bases/reach')).data.items;
  },

  /** Move documents to one base: all of them or none. */
  async moveDocuments(documentIds: string[], knowledgeBaseId: string): Promise<{ moved: number }> {
    return (await client.post('/documents/knowledge-base/move', {
      document_ids: documentIds,
      knowledge_base_id: knowledgeBaseId,
    })).data;
  },
};

export default knowledgeApi;
