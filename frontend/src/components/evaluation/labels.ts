import type { BadgeTone } from '../../ui';
import type { EvalCaseStatus, EvalCategory, EvalGeneration } from '../../services/api';

/** Mirrors app.models.evaluation.CATEGORIES. */
export const CATEGORY: Record<EvalCategory, { label: string; help: string }> = {
  fact: { label: 'Single facts', help: 'One fact, figure, limit or definition from one passage.' },
  list: { label: 'Lists & steps', help: 'A list of items or the steps of a procedure.' },
  multi_passage: { label: 'Needs two passages', help: 'The answer combines two passages of one document.' },
  cross_document: { label: 'Two documents', help: 'The answer needs two different documents.' },
  conversation: { label: 'Conversations', help: 'A follow-up that only makes sense after an earlier question.' },
  unanswerable: { label: 'Not in the documents', help: 'The assistant should say it does not know, or correct a wrong assumption.' },
  messy: { label: 'Messy phrasing', help: 'Typos, very short questions or Hinglish, as people really type.' },
};

export const CATEGORY_ORDER = Object.keys(CATEGORY) as EvalCategory[];

export const VARIANT: Record<string, string> = {
  out_of_scope: 'Not covered',
  false_premise: 'Wrong assumption',
  typo: 'Typos',
  short: 'Very short',
  hinglish: 'Hinglish',
};

export const STATUS: Record<EvalCaseStatus, { label: string; tone: BadgeTone }> = {
  draft: { label: 'To review', tone: 'warning' },
  approved: { label: 'Approved', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'neutral' },
};

export const CHECK: Record<string, string> = {
  evidence_found: 'Evidence',
  numbers_supported: 'Figures',
  evidence_length: 'Quote length',
  documents_do_not_answer: 'Not in the documents',
  self_contained: 'Stands alone',
  question_length: 'Length',
  duplicate: 'Duplicate',
  uses_both_passages: 'Two passages',
  uses_both_documents: 'Two documents',
};

export function generationActive(generation: EvalGeneration | undefined): boolean {
  return generation?.state === 'running' || generation?.state === 'cancelling';
}
