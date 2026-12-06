/**
 * Stateful mock of /evaluation (answer keys), mirroring the server's rules:
 * approval needs evidence unless the documents do not answer the question,
 * evidence must be text of the passage, a frozen set cannot change, and a
 * set with undecided drafts cannot be frozen. Invented content only.
 */
import type { Route } from '@playwright/test';

const PASSAGE_POLICY = {
  chunk_id: 'chunk-p1', document_id: 'doc-policy', document: 'Lending Policy 2026.pdf', pages: [14],
  content: 'Joint liability group loans are sanctioned without physical collateral. Each member guarantees the repayment of every other member of the group.\nThe group meets weekly at the centre, and attendance is recorded at the start of every meeting.',
};
const PASSAGE_HANDBOOK = {
  chunk_id: 'chunk-h1', document_id: 'doc-handbook', document: 'Field Officer Handbook.docx', pages: [],
  content: 'A member absent twice in a row is visited at home before the next disbursement. The visit is noted in the centre register.',
};

type Case = {
  id: string; key: string; category: string; variant: string; answer_type: string; question: string;
  status: 'draft' | 'approved' | 'rejected'; origin: string; should_abstain: boolean; reviewed_at: string | null;
  turns: { role: 'user' | 'assistant'; content: string }[]; expected_answer: string; acceptable_answers: string[];
  evidence: { chunk_id: string; document_id: string; document: string; quote: string; pages: number[] }[];
  must_cite: boolean; checks: { name: string; ok: boolean | null; message: string }[]; review_notes: string;
  passages: typeof PASSAGE_POLICY[];
};

const ev = (p: typeof PASSAGE_POLICY, quote: string) => ({ chunk_id: p.chunk_id, document_id: p.document_id, document: p.document, quote, pages: p.pages });

function initialCases(): Case[] {
  const base = { origin: 'generated', reviewed_at: null, acceptable_answers: [], review_notes: '', must_cite: true, variant: '', turns: [] as Case['turns'] };
  return [
    {
      ...base, id: 'case-1', key: 'fact-001', category: 'fact', answer_type: 'factual', status: 'draft', should_abstain: false,
      question: 'Do group loans need collateral?', expected_answer: 'No. Group loans are sanctioned without physical collateral; members guarantee each other.',
      evidence: [ev(PASSAGE_POLICY, 'Joint liability group loans are sanctioned without physical collateral')],
      checks: [{ name: 'evidence_found', ok: true, message: 'Every quote is in the passages.' }],
      passages: [PASSAGE_POLICY],
    },
    {
      ...base, id: 'case-2', key: 'conversation-001', category: 'conversation', answer_type: 'factual', status: 'draft', should_abstain: false,
      turns: [{ role: 'user', content: 'How often does the group meet?' }, { role: 'assistant', content: 'Every week at the centre.' }],
      question: 'And what if someone misses it twice?', expected_answer: 'The member is visited at home before the next disbursement.',
      evidence: [], checks: [{ name: 'evidence_found', ok: false, message: 'No evidence marked yet.' }],
      passages: [PASSAGE_HANDBOOK],
    },
    {
      ...base, id: 'case-3', key: 'unanswerable-001', category: 'unanswerable', variant: 'out_of_scope', answer_type: 'abstention', status: 'draft',
      should_abstain: true, must_cite: false, question: 'What bonus does a branch get for zero arrears?', expected_answer: '', evidence: [],
      checks: [{ name: 'documents_do_not_answer', ok: null, message: 'Confirm the documents do not answer this. Drafted as: no bonus scheme is described' }],
      passages: [PASSAGE_POLICY],
    },
  ];
}

const MIX: Record<string, number> = { fact: 45, list: 25, multi_passage: 20, cross_document: 10, conversation: 20, unanswerable: 20, messy: 10 };

export interface EvalMockState {
  sets: { id: string; name: string; version: number; status: 'draft' | 'frozen'; target_size: number; frozen_at: string | null; created_at: string;
    generation: { state: string; progress?: Record<string, number> } }[];
  cases: Record<string, Case[]>;
  polls: number;
  exported: number;
}

export function evaluationState(empty = false): EvalMockState {
  return empty
    ? { sets: [], cases: {}, polls: 0, exported: 0 }
    : {
      sets: [{ id: 'set-1', name: 'Lending policies', version: 1, status: 'draft', target_size: 150, frozen_at: null,
        created_at: '2026-11-19T10:00:00.000Z', generation: { state: 'idle' } }],
      cases: { 'set-1': initialCases() },
      polls: 0,
      exported: 0,
    };
}

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

const words = (s: string) => s.toLowerCase().replace(/[^\w%]+/g, ' ').trim();

function summary(state: EvalMockState, id: string) {
  const set = state.sets.find((s) => s.id === id)!;
  const cases = state.cases[id] ?? [];
  const count = (category: string, status: string) => cases.filter((c) => c.category === category && c.status === status).length;
  const totals = { approved: 0, draft: 0, rejected: 0 } as Record<string, number>;
  cases.forEach((c) => { totals[c.status] += 1; });
  return {
    ...set, totals,
    categories: Object.keys(MIX).map((category) => ({
      category, target: MIX[category], approved: count(category, 'approved'), draft: count(category, 'draft'), rejected: count(category, 'rejected'),
    })),
  };
}

const view = (c: Case, full = false) => {
  const { turns, expected_answer, acceptable_answers, evidence, must_cite, checks, review_notes, passages, ...brief } = c;
  const warnings = checks.filter((x) => x.ok !== true).length;
  return full
    ? { ...brief, warnings, turns, expected_answer, acceptable_answers, evidence, must_cite, checks, review_notes, passages: passages.map((p) => ({ ...p, highlights: [] })) }
    : { ...brief, warnings };
};

/** Answers every /evaluation request (unknown ones with 404). */
export async function handleEvaluation(route: Route, method: string, path: string, url: URL, body: () => any, state: EvalMockState) {

  if (path === '/evaluation/sets' && method === 'GET') return json(route, { sets: state.sets.map((s) => summary(state, s.id)) });
  if (path === '/evaluation/sets' && method === 'POST') {
    const { name, target_size, copy_from } = body();
    const version = state.sets.length + 1;
    const id = `set-${version}`;
    state.sets.unshift({ id, name: name || `Golden set v${version}`, version, status: 'draft', target_size: target_size ?? 150, frozen_at: null,
      created_at: '2026-11-20T10:00:00.000Z', generation: { state: 'idle' } });
    state.cases[id] = copy_from ? (state.cases[copy_from] ?? []).filter((c) => c.status === 'approved').map((c) => ({ ...c, id: `${c.id}-v${version}`, origin: 'imported' })) : [];
    return json(route, summary(state, id), 201);
  }

  let match = /^\/evaluation\/sets\/([^/]+)(\/.*)?$/.exec(path);
  if (match) {
    const set = state.sets.find((s) => s.id === match![1]);
    if (!set) return json(route, { detail: 'Evaluation set not found' }, 404);
    const rest = match[2] ?? '';
    const cases = state.cases[set.id] ?? (state.cases[set.id] = []);

    if (rest === '' && method === 'GET') {
      // A drafting run finishes after two polls and adds one draft.
      if (set.generation.state === 'running') {
        state.polls += 1;
        if (state.polls >= 2) {
          cases.push({ ...initialCases()[0], id: `case-new-${cases.length}`, key: `list-00${cases.length}`, category: 'list', answer_type: 'list',
            question: 'What is recorded at a centre meeting?', expected_answer: 'Attendance, at the start of every meeting.' });
          set.generation = { state: 'done', progress: { wanted: 1, written: 1, discarded: 0, calls: 1, failed_calls: 0 } };
        }
      }
      return json(route, { ...summary(state, set.id), documents: [
        { document_id: 'doc-policy', document: 'Lending Policy 2026.pdf', approved: cases.filter((c) => c.status === 'approved' && c.passages[0] === PASSAGE_POLICY).length, draft: 2, minimum: 8 },
        { document_id: 'doc-handbook', document: 'Field Officer Handbook.docx', approved: 0, draft: 1, minimum: 8 },
      ] });
    }
    if (rest === '' && method === 'DELETE') {
      state.sets = state.sets.filter((s) => s.id !== set.id);
      return route.fulfill({ status: 204, body: '' });
    }
    if (rest === '/generate' && method === 'POST') {
      if (set.status === 'frozen') return json(route, { detail: 'This set is frozen.' }, 409);
      set.generation = { state: 'running', progress: { wanted: 1, written: 0, discarded: 0, calls: 0, failed_calls: 0 } };
      state.polls = 0;
      return json(route, set.generation, 202);
    }
    if (rest === '/generate/cancel' && method === 'POST') {
      set.generation = { ...set.generation, state: 'cancelled' };
      return json(route, set.generation);
    }
    if (rest === '/freeze' && method === 'POST') {
      const drafts = cases.filter((c) => c.status === 'draft').length;
      if (drafts) return json(route, { detail: `${drafts} case(s) still need a review decision.` }, 409);
      set.status = 'frozen';
      set.frozen_at = '2026-11-20T10:00:00.000Z';
      return json(route, summary(state, set.id));
    }
    if (rest === '/export' && method === 'GET') {
      state.exported += 1;
      const lines = cases.filter((c) => c.status === 'approved').map((c) => JSON.stringify({ id: c.key, question: c.question })).join('\n');
      return route.fulfill({ status: 200, contentType: 'application/x-ndjson', body: `${lines}\n`,
        headers: { 'content-disposition': `attachment; filename="golden-set-v${set.version}.jsonl"` } });
    }
    if (rest === '/cases' && method === 'GET') {
      const status = url.searchParams.get('status');
      const category = url.searchParams.get('category');
      const q = (url.searchParams.get('q') ?? '').toLowerCase();
      const list = cases.filter((c) => (!status || c.status === status) && (!category || c.category === category)
        && (!q || c.question.toLowerCase().includes(q)));
      return json(route, { cases: list.map((c) => view(c)), total: list.length, offset: 0, limit: 200 });
    }
  }

  match = /^\/evaluation\/cases\/([^/]+)$/.exec(path);
  if (match) {
    const setId = Object.keys(state.cases).find((id) => state.cases[id].some((c) => c.id === match![1]));
    const item = setId ? state.cases[setId].find((c) => c.id === match![1]) : undefined;
    if (!item || !setId) return json(route, { detail: 'Case not found' }, 404);
    if (method === 'GET') return json(route, view(item, true));
    if (method === 'PATCH') {
      if (state.sets.find((s) => s.id === setId)?.status === 'frozen') return json(route, { detail: 'This set is frozen.' }, 409);
      const update = body();
      if (update.evidence) {
        const resolved = [];
        for (const e of update.evidence as { chunk_id: string; quote: string }[]) {
          const passage = item.passages.find((p) => p.chunk_id === e.chunk_id);
          if (!passage || !words(passage.content).includes(words(e.quote))) {
            return json(route, { detail: 'The evidence must be copied from the passage.' }, 422);
          }
          resolved.push(ev(passage, e.quote));
        }
        item.evidence = resolved;
      }
      for (const field of ['question', 'expected_answer', 'should_abstain', 'turns', 'review_notes'] as const) {
        if (update[field] !== undefined) (item as any)[field] = update[field];
      }
      if (update.status === 'approved' && !item.should_abstain && !item.evidence.length) {
        return json(route, { detail: 'Mark the sentence in a passage that states the answer.' }, 422);
      }
      if (update.status) {
        item.status = update.status;
        item.reviewed_at = update.status === 'draft' ? null : '2026-11-20T10:00:00.000Z';
      }
      return json(route, view(item, true));
    }
  }
  return json(route, { detail: `Not mocked: ${method} ${path}` }, 404);
}
