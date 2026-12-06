import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, Check, CheckCircle2, Info, Quote, X, XCircle } from 'lucide-react';
import api, { errorMessage, type EvalCaseDetail, type EvalCaseStatus, type EvalCaseUpdate, type EvalPassage } from '../../services/api';
import { Badge, Button, Field, IconButton, MonoLabel, Notice, Skeleton, Switch, Textarea, cn } from '../../ui';
import { CATEGORY, CHECK, STATUS, VARIANT } from './labels';

type Turn = EvalCaseDetail['turns'][number];
type EvidenceItem = { chunk_id: string; quote: string; document: string; pages: number[] };

interface Draft {
  question: string;
  expected_answer: string;
  should_abstain: boolean;
  turns: Turn[];
  evidence: EvidenceItem[];
  review_notes: string;
}

function fromCase(c: EvalCaseDetail): Draft {
  return {
    question: c.question,
    expected_answer: c.expected_answer,
    should_abstain: c.should_abstain,
    turns: c.turns.map((t) => ({ ...t })),
    evidence: c.evidence
      .map((e, i) => ({
        // Imported cases may lack a chunk id; the passage list located the quote for us.
        chunk_id: e.chunk_id || c.passages.find((p) => p.highlights.some((h) => h.evidence === i))?.chunk_id || '',
        quote: e.quote,
        document: e.document ?? '',
        pages: e.pages ?? [],
      }))
      .filter((e) => e.chunk_id),
    review_notes: c.review_notes,
  };
}

function changes(original: Draft, draft: Draft): EvalCaseUpdate {
  const body: EvalCaseUpdate = {};
  if (draft.question !== original.question) body.question = draft.question;
  if (draft.expected_answer !== original.expected_answer) body.expected_answer = draft.expected_answer;
  if (draft.should_abstain !== original.should_abstain) body.should_abstain = draft.should_abstain;
  if (JSON.stringify(draft.turns) !== JSON.stringify(original.turns)) body.turns = draft.turns;
  if (JSON.stringify(draft.evidence) !== JSON.stringify(original.evidence)) {
    body.evidence = draft.evidence.map(({ chunk_id, quote }) => ({ chunk_id, quote }));
  }
  if (draft.review_notes !== original.review_notes) body.review_notes = draft.review_notes;
  return body;
}

/**
 * One case under review. Edits stay local until a decision (or Save), which
 * sends them in one request; the server re-checks evidence against the
 * passage text, so a quote can only be marked by selecting passage text.
 */
export function CaseReview({ caseId, readOnly, onDecided, onSaved, onPrevious, onNext }: {
  caseId: string;
  readOnly: boolean;
  onDecided: (updated: EvalCaseDetail) => void;
  onSaved: (updated: EvalCaseDetail) => void;
  onPrevious?: () => void;
  onNext?: () => void;
}) {
  const [item, setItem] = useState<EvalCaseDetail | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<EvalCaseStatus | 'save' | null>(null);
  const [selection, setSelection] = useState<{ chunkId: string; text: string } | null>(null);

  useEffect(() => {
    let live = true;
    setItem(null);
    setDraft(null);
    setError(null);
    setSelection(null);
    api.getEvalCase(caseId)
      .then((c) => { if (live) { setItem(c); setDraft(fromCase(c)); } })
      .catch((err) => { if (live) setError(errorMessage(err, 'Could not load this question')); });
    return () => { live = false; };
  }, [caseId]);

  const original = useMemo(() => (item ? fromCase(item) : null), [item]);
  const pending = original && draft ? changes(original, draft) : {};
  const dirty = Object.keys(pending).length > 0;

  const submit = useCallback(async (status?: EvalCaseStatus) => {
    if (!item || !original || !draft) return;
    setBusy(status ?? 'save');
    setError(null);
    try {
      const updated = await api.updateEvalCase(item.id, { ...changes(original, draft), ...(status ? { status } : {}) });
      setItem(updated);
      setDraft(fromCase(updated));
      if (status) onDecided(updated);
      else onSaved(updated);
    } catch (err) {
      setError(errorMessage(err, 'Could not save'));
    } finally {
      setBusy(null);
    }
  }, [item, original, draft, onDecided, onSaved]);

  // A approve · R reject · J/K next/previous, unless typing.
  useEffect(() => {
    if (readOnly) return undefined;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.metaKey || event.ctrlKey || event.altKey || busy) return;
      if (target && (target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"]'))) return;
      const key = event.key.toLowerCase();
      if (key === 'a') { event.preventDefault(); void submit('approved'); }
      else if (key === 'r') { event.preventDefault(); void submit('rejected'); }
      else if (key === 'j' && onNext) { event.preventDefault(); onNext(); }
      else if (key === 'k' && onPrevious) { event.preventDefault(); onPrevious(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [readOnly, busy, submit, onNext, onPrevious]);

  if (error && !item) return <Notice tone="error">{error}</Notice>;
  if (!item || !draft) return <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-40" /><Skeleton className="h-56" /></div>;

  const set = (patch: Partial<Draft>) => setDraft((d) => (d ? { ...d, ...patch } : d));
  const addSelection = () => {
    if (!selection) return;
    const passage = item.passages.find((p) => p.chunk_id === selection.chunkId);
    if (!passage) return;
    set({ evidence: [...draft.evidence, { chunk_id: passage.chunk_id, quote: selection.text, document: passage.document, pages: passage.pages }] });
    setSelection(null);
    window.getSelection()?.removeAllRanges();
  };

  const category = CATEGORY[item.category];
  const status = STATUS[item.status];

  return (
    <article aria-labelledby="case-title" className="space-y-6">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <MonoLabel as="span">{item.key}</MonoLabel>
          <Badge tone={status.tone}>{status.label}</Badge>
          <Badge tone="outline">{category.label}</Badge>
          {item.variant && <Badge tone="outline">{VARIANT[item.variant] ?? item.variant}</Badge>}
          {item.origin !== 'generated' && <Badge>{item.origin === 'imported' ? 'Carried over' : 'Added by hand'}</Badge>}
        </div>
        <p id="case-title" className="text-caption text-ink-muted">{category.help}</p>
        {item.checks.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Automatic checks">
            {item.checks.map((check) => <CheckChip key={check.name} {...check} />)}
          </ul>
        )}
      </header>

      {error && <Notice tone="error">{error}</Notice>}

      {draft.turns.length > 0 && (
        <section aria-label="Earlier in the conversation" className="space-y-3 rounded-md bg-surface p-4">
          <MonoLabel>Earlier in the conversation</MonoLabel>
          {draft.turns.map((turn, i) => (
            <Field key={i} label={turn.role === 'user' ? 'They asked' : 'The assistant answered'}>
              <Textarea
                rows={turn.role === 'user' ? 1 : 2}
                value={turn.content}
                readOnly={readOnly}
                onChange={(e) => set({ turns: draft.turns.map((t, j) => (j === i ? { ...t, content: e.target.value } : t)) })}
              />
            </Field>
          ))}
        </section>
      )}

      <Field label={draft.turns.length ? 'Then they ask' : 'Question'} hint="As a member would type it. It must make sense without seeing the documents.">
        <Textarea rows={2} value={draft.question} readOnly={readOnly} onChange={(e) => set({ question: e.target.value })} />
      </Field>

      <Switch
        checked={draft.should_abstain}
        disabled={readOnly}
        onChange={(value) => set({ should_abstain: value })}
        label="The documents do not answer this"
        description="The assistant should say it could not find the answer instead of guessing."
      />

      {!draft.should_abstain && (
        <>
          <Field label="Expected answer" hint="Complete, and only what the documents state. The assistant is scored against it.">
            <Textarea rows={4} value={draft.expected_answer} readOnly={readOnly} onChange={(e) => set({ expected_answer: e.target.value })} />
          </Field>

          <section aria-labelledby="evidence-title" className="space-y-3">
            <div>
              <h3 id="evidence-title" className="text-label font-medium text-ink">Where the documents say it</h3>
              <p className="text-caption text-ink-muted">
                {readOnly ? 'The sentences that state the answer.' : 'Select the sentence in a passage below, then add it. Remove quotes that do not state the answer.'}
              </p>
            </div>
            {draft.evidence.length === 0 ? (
              <p className="rounded-sm bg-warning-wash px-3 py-2 text-caption text-ink">No evidence marked yet.</p>
            ) : (
              <ol className="space-y-2">
                {draft.evidence.map((e, i) => (
                  <li key={`${e.chunk_id}-${i}`} className="flex items-start gap-3 rounded-sm border border-border px-3 py-2">
                    <Quote className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" aria-hidden />
                    <div className="min-w-0 flex-1">
                      <p className="text-caption text-ink">{e.quote}</p>
                      <p className="mt-1 text-micro text-ink-muted">{e.document}{e.pages.length ? ` · page ${e.pages.join(', ')}` : ''}</p>
                    </div>
                    {!readOnly && (
                      <IconButton label="Remove this quote" size="sm" onClick={() => set({ evidence: draft.evidence.filter((_, j) => j !== i) })}>
                        <X className="h-4 w-4" />
                      </IconButton>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </section>
        </>
      )}

      <section aria-labelledby="passages-title" className="space-y-3">
        <h3 id="passages-title" className="text-label font-medium text-ink">
          {draft.should_abstain ? 'Passages on this topic' : 'Passages'}
        </h3>
        {item.passages.length === 0 && (
          <p className="text-caption text-ink-muted">The passages this question was written from are no longer in the documents.</p>
        )}
        {item.passages.map((passage) => (
          <PassageView
            key={passage.chunk_id}
            passage={passage}
            quotes={draft.evidence.filter((e) => e.chunk_id === passage.chunk_id).map((e) => e.quote)}
            selectable={!readOnly && !draft.should_abstain}
            onSelect={(text) => setSelection(text ? { chunkId: passage.chunk_id, text } : null)}
            action={selection?.chunkId === passage.chunk_id && (
              <Button size="sm" leading={<Quote className="h-4 w-4" />} onClick={addSelection}>Add selected text as evidence</Button>
            )}
          />
        ))}
      </section>

      <Field label="Notes" optional hint="Why you changed or rejected it. Kept with the case.">
        <Textarea rows={2} value={draft.review_notes} readOnly={readOnly} onChange={(e) => set({ review_notes: e.target.value })} />
      </Field>

      {!readOnly && (
        <footer className="sticky bottom-0 -mx-4 flex flex-wrap items-center gap-2 border-t border-border bg-canvas px-4 py-3 sm:-mx-6 sm:px-6">
          <Button variant="outline" leading={<X className="h-4 w-4" />} loading={busy === 'rejected'} onClick={() => submit('rejected')}>
            Reject
          </Button>
          {dirty && <Button variant="quiet" loading={busy === 'save'} onClick={() => submit()}>Save changes</Button>}
          <span className="hidden flex-1 text-micro text-ink-muted lg:block">A approve · R reject · J/K next/previous</span>
          <Button className="ml-auto" leading={<Check className="h-4 w-4" />} loading={busy === 'approved'} onClick={() => submit('approved')}>
            {dirty ? 'Save and approve' : 'Approve'}
          </Button>
        </footer>
      )}
    </article>
  );
}

function CheckChip({ name, ok, message }: { name: string; ok: boolean | null; message: string }) {
  const tone = ok === true ? 'text-success' : ok === false ? 'text-error' : 'text-warning';
  const Icon = ok === true ? CheckCircle2 : ok === false ? XCircle : name === 'documents_do_not_answer' ? Info : AlertTriangle;
  return (
    <li className="flex max-w-full items-start gap-1.5 rounded-sm bg-surface px-2.5 py-1.5 text-caption text-ink" title={message}>
      <Icon className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', tone)} aria-hidden />
      <span><span className="font-medium">{CHECK[name] ?? name}:</span> {message}</span>
    </li>
  );
}

/** Passage text with evidence quotes highlighted; reports text selected inside it. */
function PassageView({ passage, quotes, selectable, onSelect, action }: {
  passage: EvalPassage;
  quotes: string[];
  selectable: boolean;
  onSelect: (text: string | null) => void;
  action: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const segments = useMemo(() => highlight(passage.content, quotes), [passage.content, quotes]);

  const readSelection = () => {
    if (!selectable) return;
    const selected = window.getSelection();
    const text = selected?.toString().trim() ?? '';
    const inside = selected && selected.rangeCount > 0 && ref.current?.contains(selected.getRangeAt(0).commonAncestorContainer);
    onSelect(inside && text.split(/\s+/).length >= 3 ? text : null);
  };

  return (
    <div className="rounded-md border border-border">
      <p className="border-b border-border px-4 py-2 text-micro text-ink-muted">
        {passage.document}{passage.pages.length ? ` · page ${passage.pages.join(', ')}` : ''}
      </p>
      <div
        ref={ref}
        onMouseUp={readSelection}
        onKeyUp={readSelection}
        onTouchEnd={readSelection}
        className="max-h-80 overflow-y-auto whitespace-pre-wrap px-4 py-3 text-caption leading-relaxed text-ink"
      >
        {segments.map((s, i) => (s.marked
          ? <mark key={i} className="rounded-xs bg-warning-wash text-ink">{s.text}</mark>
          : <span key={i}>{s.text}</span>))}
      </div>
      {action && <div className="border-t border-border px-4 py-2">{action}</div>}
    </div>
  );
}

/** Split text into marked/unmarked runs for each quote found (whitespace-insensitive). */
export function highlight(text: string, quotes: string[]): { text: string; marked: boolean }[] {
  const ranges: [number, number][] = [];
  for (const quote of quotes) {
    const words = quote.trim().split(/\s+/).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    if (!words.length) continue;
    const match = new RegExp(words.join('\\s+'), 'i').exec(text);
    if (match) ranges.push([match.index, match.index + match[0].length]);
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const out: { text: string; marked: boolean }[] = [];
  let cursor = 0;
  for (const [start, end] of ranges) {
    if (end <= cursor) continue;
    const from = Math.max(start, cursor);
    if (from > cursor) out.push({ text: text.slice(cursor, from), marked: false });
    out.push({ text: text.slice(from, end), marked: true });
    cursor = end;
  }
  if (cursor < text.length) out.push({ text: text.slice(cursor), marked: false });
  return out;
}
