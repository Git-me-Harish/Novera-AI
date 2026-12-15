/**
 * Stateful mock of knowledge bases and groups (app/api/endpoints/knowledge_bases.py),
 * mirroring the server's rules: General is open and cannot be closed or
 * deleted, a base holding documents cannot be deleted, names are unique
 * (case-insensitive), a move is all or nothing, and owners and administrators
 * reach every base. Invented content only.
 */
import type { Route } from '@playwright/test';
import { MEMBERS } from './fixtures';

export const GENERAL_ID = 'kb-general';
export const WITHHELD_ANSWER = 'This answer is hidden because it used documents you no longer have access to.';

interface Base {
  id: string; name: string; description: string | null; is_default: boolean; open_to_organization: boolean;
  created_at: string; updated_at: string;
}
interface Group { id: string; name: string; description: string | null; member_ids: string[]; created_at: string }
interface Doc { id: string; filename: string; knowledge_base_id: string; [key: string]: unknown }

export interface KnowledgeMockState {
  bases: Base[];
  groups: Group[];
  /** base id → group ids */
  grants: Record<string, string[]>;
  /** Every move request, for assertions. */
  moves: { document_ids: string[]; knowledge_base_id: string }[];
  /** knowledge_base_id sent with each upload ('' when none). */
  uploads: string[];
  nextId: number;
}

const NOW = new Date().toISOString();
const base = (id: string, name: string, extra: Partial<Base> = {}): Base => ({
  id, name, description: null, is_default: false, open_to_organization: false, created_at: NOW, updated_at: NOW, ...extra,
});

/** One General base; with ``seeded``, a Finance and a Board base and a Credit team group. */
export function knowledgeState(seeded = false): KnowledgeMockState {
  const general = base(GENERAL_ID, 'General', { is_default: true, open_to_organization: true, description: 'Open to everyone in the organization.' });
  if (!seeded) return { bases: [general], groups: [], grants: {}, moves: [], uploads: [], nextId: 1 };
  return {
    bases: [general, base('kb-finance', 'Finance', { description: 'Pricing and rate decisions.' }), base('kb-board', 'Board')],
    groups: [{ id: 'grp-credit', name: 'Credit team', description: null, member_ids: [MEMBERS[1].id], created_at: NOW }],
    grants: { 'kb-finance': ['grp-credit'] },
    moves: [],
    uploads: [],
    nextId: 1,
  };
}

/** Where each seeded document starts. */
export function seededBaseOf(documentId: string, seeded: boolean): string {
  if (!seeded) return GENERAL_ID;
  return documentId === 'doc-rates' ? 'kb-finance' : documentId === 'doc-scan' ? 'kb-board' : GENERAL_ID;
}

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

const baseView = (s: KnowledgeMockState, b: Base, docs: Doc[]) => ({
  ...b,
  document_count: docs.filter((d) => d.knowledge_base_id === b.id).length,
  group_ids: [...(s.grants[b.id] ?? [])].sort(),
});

const groupView = (s: KnowledgeMockState, g: Group) => ({
  id: g.id, name: g.name, description: g.description, created_at: g.created_at,
  members: g.member_ids.map((id) => MEMBERS.find((m) => m.id === id)).filter(Boolean)
    .map((m) => ({ user_id: m!.id, email: m!.email, full_name: m!.full_name })),
  knowledge_base_ids: Object.entries(s.grants).filter(([, ids]) => ids.includes(g.id)).map(([id]) => id).sort(),
});

const taken = (items: { id: string; name: string }[], name: string, except?: string) =>
  items.some((i) => i.id !== except && i.name.toLowerCase() === name.toLowerCase());

/**
 * Handles the knowledge routes; returns null for anything else. ``docs`` is
 * the mock's live document list (moves and uploads change it).
 */
export function handleKnowledge(
  route: Route, method: string, path: string, url: URL, body: () => any, s: KnowledgeMockState, docs: () => Doc[],
  addDocument: (doc: Doc) => void,
): Promise<void> | null {
  const key = `${method} ${path}`;

  // ── uploads: into the named base, or General ──
  if (key === 'POST /documents/upload' || key === 'POST /documents/upload-multiple') {
    const into = url.searchParams.get('knowledge_base_id') ?? '';
    if (into && !s.bases.some((b) => b.id === into)) return json(route, { detail: 'Knowledge base not found' }, 404);
    s.uploads.push(into);
    const id = `doc-upload-${s.nextId++}`;
    const filename = `Uploaded ${id}.pdf`;
    addDocument({
      id, filename, knowledge_base_id: into || GENERAL_ID, doc_type: url.searchParams.get('doc_type') ?? 'policy',
      department: null, total_pages: 0, total_chunks: 0, status: 'processing', upload_date: NOW, processed_date: null,
    });
    const result = { document_id: id, filename, status: 'processing', message: 'Queued for processing' };
    return json(route, key.endsWith('multiple') ? { total: 1, succeeded: 1, failed: 0, duplicates: 0, results: [result] } : result);
  }

  // ── moving documents ──
  if (key === 'POST /documents/knowledge-base/move') {
    const { document_ids, knowledge_base_id } = body();
    const list = docs();
    if (!s.bases.some((b) => b.id === knowledge_base_id) || !document_ids.every((id: string) => list.some((d) => d.id === id))) {
      return json(route, { detail: 'Document not found' }, 404);
    }
    s.moves.push({ document_ids, knowledge_base_id });
    let moved = 0;
    for (const d of list) {
      if (document_ids.includes(d.id) && d.knowledge_base_id !== knowledge_base_id) { d.knowledge_base_id = knowledge_base_id; moved += 1; }
    }
    return json(route, { moved, knowledge_base_id });
  }

  if (!path.startsWith('/knowledge-')) return null;

  // ── who reaches what ──
  if (key === 'GET /knowledge-bases/reach') {
    const open = s.bases.filter((b) => b.open_to_organization).map((b) => b.id);
    return json(route, {
      items: MEMBERS.map((m) => {
        const groups = s.groups.filter((g) => g.member_ids.includes(m.id)).map((g) => g.id);
        const every = m.role !== 'user';
        const granted = Object.entries(s.grants).filter(([, ids]) => ids.some((g) => groups.includes(g))).map(([id]) => id);
        return { user_id: m.id, group_ids: groups, all_bases: every, knowledge_base_ids: every ? null : [...new Set([...open, ...granted])].sort() };
      }),
    });
  }

  // ── bases ──
  if (key === 'GET /knowledge-bases') {
    const list = docs();
    const sorted = [...s.bases].sort((a, b) => Number(b.is_default) - Number(a.is_default) || a.name.localeCompare(b.name));
    return json(route, { items: sorted.map((b) => baseView(s, b, list)) });
  }
  if (key === 'POST /knowledge-bases') {
    const { name, description, open_to_organization } = body();
    if (taken(s.bases, name)) return json(route, { detail: 'A knowledge base with this name already exists' }, 409);
    const created = base(`kb-new-${s.nextId++}`, name.trim(), { description: description ?? null, open_to_organization: Boolean(open_to_organization) });
    s.bases.push(created);
    return json(route, baseView(s, created, docs()), 201);
  }
  let match = /^\/knowledge-bases\/([^/]+)(\/groups)?$/.exec(path);
  if (match) {
    const found = s.bases.find((b) => b.id === match![1]);
    if (!found) return json(route, { detail: 'Knowledge base not found' }, 404);
    if (method === 'PATCH') {
      const input = body();
      if (found.is_default && input.open_to_organization === false) {
        return json(route, { detail: 'The General knowledge base is always open to everyone' }, 409);
      }
      if (input.name && taken(s.bases, input.name, found.id)) return json(route, { detail: 'A knowledge base with this name already exists' }, 409);
      Object.assign(found, {
        ...(input.name !== undefined ? { name: input.name.trim() } : {}),
        ...(input.description !== undefined ? { description: input.description } : {}),
        ...(input.open_to_organization !== undefined ? { open_to_organization: input.open_to_organization } : {}),
      });
      return json(route, baseView(s, found, docs()));
    }
    if (method === 'DELETE') {
      if (found.is_default) return json(route, { detail: 'The General knowledge base cannot be deleted' }, 409);
      if (docs().some((d) => d.knowledge_base_id === found.id)) {
        return json(route, { detail: 'Move or delete this knowledge base’s documents before deleting it' }, 409);
      }
      s.bases = s.bases.filter((b) => b.id !== found.id);
      delete s.grants[found.id];
      return json(route, { deleted: true });
    }
    if (method === 'PUT' && match[2]) {
      const ids: string[] = body().group_ids;
      if (!ids.every((id) => s.groups.some((g) => g.id === id))) return json(route, { detail: 'Group not found' }, 404);
      s.grants[found.id] = [...new Set(ids)];
      return json(route, baseView(s, found, docs()));
    }
  }

  // ── groups ──
  if (key === 'GET /knowledge-groups') {
    return json(route, { items: [...s.groups].sort((a, b) => a.name.localeCompare(b.name)).map((g) => groupView(s, g)) });
  }
  if (key === 'POST /knowledge-groups') {
    const { name, description } = body();
    if (taken(s.groups, name)) return json(route, { detail: 'A group with this name already exists' }, 409);
    const created: Group = { id: `grp-new-${s.nextId++}`, name: name.trim(), description: description ?? null, member_ids: [], created_at: NOW };
    s.groups.push(created);
    return json(route, groupView(s, created), 201);
  }
  match = /^\/knowledge-groups\/([^/]+)(\/members)?$/.exec(path);
  if (match) {
    const found = s.groups.find((g) => g.id === match![1]);
    if (!found) return json(route, { detail: 'Group not found' }, 404);
    if (method === 'PATCH') {
      const input = body();
      if (input.name && taken(s.groups, input.name, found.id)) return json(route, { detail: 'A group with this name already exists' }, 409);
      if (input.name !== undefined) found.name = input.name.trim();
      if (input.description !== undefined) found.description = input.description;
      return json(route, groupView(s, found));
    }
    if (method === 'DELETE') {
      s.groups = s.groups.filter((g) => g.id !== found.id);
      for (const id of Object.keys(s.grants)) s.grants[id] = s.grants[id].filter((g) => g !== found.id);
      return json(route, { deleted: true });
    }
    if (method === 'PUT' && match[2]) {
      const ids: string[] = body().user_ids;
      if (!ids.every((id) => MEMBERS.some((m) => m.id === id))) return json(route, { detail: 'Person not found in this organization' }, 404);
      found.member_ids = [...new Set(ids)];
      return json(route, groupView(s, found));
    }
  }
  return null;
}
