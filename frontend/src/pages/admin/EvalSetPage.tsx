import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Download, Lock, MoreHorizontal, Search, Sparkles, Trash2 } from 'lucide-react';
import api, {
  errorMessage,
  type EvalCaseDetail,
  type EvalCaseStatus,
  type EvalCaseSummary,
  type EvalCategory,
  type EvalSetDetail,
} from '../../services/api';
import { Badge, Button, Card, EmptyState, IconButton, Input, Menu, Modal, Notice, PageHeader, SectionHeader, Select, Skeleton, Tabs, cn } from '../../ui';
import { CaseReview } from '../../components/evaluation/CaseReview';
import { CATEGORY, CATEGORY_ORDER, STATUS, VARIANT, generationActive } from '../../components/evaluation/labels';
import { toast } from '../../utils/toast';
import { useAuth } from '../../contexts/AuthContext';

type Filter = EvalCaseStatus | 'all';
const PAGE = 200;

export default function EvalSetPage() {
  // View-only support access reads the cases but cannot review, draft, freeze or delete.
  const canManage = useAuth().can('evaluation.manage');
  const { setId = '' } = useParams<{ setId: string }>();
  const navigate = useNavigate();
  const [set, setSet] = useState<EvalSetDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>('draft');
  const [category, setCategory] = useState<EvalCategory | ''>('');
  const [query, setQuery] = useState('');
  const [cases, setCases] = useState<EvalCaseSummary[] | null>(null);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<'freeze' | 'delete' | null>(null);
  const [busy, setBusy] = useState(false);
  const wasDrafting = useRef(false);

  const loadSet = useCallback(() => api.getEvalSet(setId).then(setSet).catch((err) => setError(errorMessage(err, 'Could not load this answer key'))), [setId]);

  const loadCases = useCallback(async (keep?: string | null) => {
    const result = await api.listEvalCases(setId, {
      status: filter === 'all' ? undefined : filter,
      category: category || undefined,
      q: query.trim() || undefined,
      limit: PAGE,
    });
    setCases(result.cases);
    setTotal(result.total);
    setSelected((current) => {
      const wanted = keep !== undefined ? keep : current;
      return wanted && result.cases.some((c) => c.id === wanted) ? wanted : (window.matchMedia('(min-width: 1024px)').matches ? result.cases[0]?.id ?? null : null);
    });
  }, [setId, filter, category, query]);

  useEffect(() => { void loadSet(); }, [loadSet]);
  useEffect(() => {
    const t = window.setTimeout(() => { loadCases().catch((err) => setError(errorMessage(err, 'Could not load questions'))); }, query ? 250 : 0);
    return () => window.clearTimeout(t);
  }, [loadCases, query]);

  // While drafting, refresh progress and the queue every few seconds.
  const drafting = generationActive(set?.generation);
  useEffect(() => {
    if (!drafting) {
      if (wasDrafting.current) {
        wasDrafting.current = false;
        void loadCases(null);
        if (set?.generation.state === 'done') {
          const n = set.generation.progress?.written ?? 0;
          toast.success(`${n} question${n === 1 ? '' : 's'} drafted. Ready for review.`);
        }
      }
      return undefined;
    }
    wasDrafting.current = true;
    const timer = window.setInterval(() => { void loadSet(); void loadCases(); }, 3000);
    return () => window.clearInterval(timer);
  }, [drafting, loadSet, loadCases, set?.generation.state, set?.generation.progress?.written]);

  const index = cases?.findIndex((c) => c.id === selected) ?? -1;
  const move = (step: number) => {
    if (!cases || index < 0) return;
    const next = cases[index + step];
    if (next) setSelected(next.id);
  };

  const onDecided = (updated: EvalCaseDetail) => {
    void loadSet();
    // In "To review", a decided case leaves the queue: go on to the next one.
    if (filter === 'draft' && updated.status !== 'draft' && cases) {
      const next = cases[index + 1] ?? cases[index - 1];
      void loadCases(next && next.id !== updated.id ? next.id : null);
    } else {
      setCases((list) => list?.map((c) => (c.id === updated.id ? { ...c, ...updated } : c)) ?? list);
    }
  };

  const startDrafting = async () => {
    setBusy(true);
    try {
      const generation = await api.startEvalDrafting(setId);
      setSet((s) => (s ? { ...s, generation } : s));
    } catch (err) {
      toast.error(errorMessage(err, 'Could not start drafting'));
    } finally {
      setBusy(false);
    }
  };

  const act = async (action: 'freeze' | 'delete') => {
    setBusy(true);
    try {
      if (action === 'freeze') {
        await api.freezeEvalSet(setId);
        toast.success('Frozen. This answer key will not change any more.');
        await loadSet();
        setFilter('approved');
      } else {
        await api.deleteEvalSet(setId);
        navigate('/admin/evaluation');
      }
      setConfirm(null);
    } catch (err) {
      toast.error(errorMessage(err, action === 'freeze' ? 'Could not freeze' : 'Could not delete'));
    } finally {
      setBusy(false);
    }
  };

  const download = async () => {
    try { await api.downloadEvalSet(setId); } catch (err) { toast.error(errorMessage(err, 'Could not download')); }
  };

  const tabs = useMemo(() => (set ? [
    { id: 'draft' as Filter, label: 'To review', count: set.totals.draft },
    { id: 'approved' as Filter, label: 'Approved', count: set.totals.approved },
    { id: 'rejected' as Filter, label: 'Rejected', count: set.totals.rejected },
    { id: 'all' as Filter, label: 'All', count: set.totals.draft + set.totals.approved + set.totals.rejected },
  ] : []), [set]);

  if (error && !set) {
    return <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10"><Notice tone="error">{error}</Notice></div>;
  }
  if (!set) {
    return <div className="mx-auto w-full max-w-content space-y-4 px-4 py-8 sm:px-6 lg:px-10"><Skeleton className="h-20" /><Skeleton className="h-48" /></div>;
  }

  const frozen = set.status === 'frozen';
  const canFreeze = !frozen && set.totals.draft === 0 && set.totals.approved > 0 && !drafting;
  const missing = set.categories.reduce((n, c) => n + Math.max(0, c.target - c.approved - c.draft), 0);

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <Link to="/admin/evaluation" className="mb-6 inline-flex items-center gap-1.5 text-caption font-medium text-ink-muted hover:text-ink">
        <ArrowLeft className="h-4 w-4" aria-hidden /> Answer quality
      </Link>
      <PageHeader
        eyebrow={<>Answer key · v{set.version}</>}
        title={set.name}
        description={frozen
          ? 'Frozen: this is the fixed yardstick for evaluations. Start a new version to change it.'
          : `${set.totals.approved} of ${set.target_size} approved. Approve, correct or reject every draft, then freeze the set.`}
        actions={
          <>
            {frozen ? <Badge tone="success"><Lock className="h-3 w-3" aria-hidden /> Frozen</Badge> : canManage && (
              <>
                <Button variant="outline" leading={<Sparkles className="h-4 w-4" />} onClick={startDrafting} loading={busy && !confirm} disabled={drafting || missing === 0}
                  title={missing === 0 ? 'Every category has enough questions. Review the drafts first.' : undefined}>
                  {set.totals.draft + set.totals.approved + set.totals.rejected === 0 ? 'Draft questions' : 'Draft more'}
                </Button>
                <Button leading={<Lock className="h-4 w-4" />} disabled={!canFreeze} onClick={() => setConfirm('freeze')}
                  title={canFreeze ? undefined : 'Decide on every draft first.'}>
                  Freeze
                </Button>
              </>
            )}
            <Menu
              label="More actions"
              trigger={(props) => <IconButton {...props} label="More actions" tone="outline"><MoreHorizontal className="h-4 w-4" /></IconButton>}
              items={[
                { label: frozen ? 'Download (.jsonl)' : 'Download approved so far', icon: <Download className="h-4 w-4" />, onSelect: download, disabled: set.totals.approved === 0 },
                ...(!frozen && canManage ? [{ label: 'Delete answer key', icon: <Trash2 className="h-4 w-4" />, danger: true, separated: true, onSelect: () => setConfirm('delete') }] : []),
              ]}
            />
          </>
        }
      />

      <DraftingStatus set={set} onResume={startDrafting} onStop={() => api.cancelEvalDrafting(setId).then((g) => setSet((s) => (s ? { ...s, generation: g } : s)))} />

      <Coverage set={set} />

      <section aria-labelledby="review-title" className="mt-10">
        <SectionHeader title={<span id="review-title">Questions</span>} className="mb-4" />
        <Tabs items={tabs} value={filter} onChange={(id) => { if (id !== filter) { setFilter(id); setSelected(null); } }} label="Review status" />
        <div className="mt-4 flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" aria-hidden />
            <Input aria-label="Search questions" placeholder="Search questions and answers" className="pl-9" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <Select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value as EvalCategory | '')} className="sm:w-60">
            <option value="">All kinds</option>
            {CATEGORY_ORDER.map((c) => <option key={c} value={c}>{CATEGORY[c].label}</option>)}
          </Select>
        </div>

        {!cases ? (
          <div className="mt-4 space-y-2"><Skeleton className="h-16" /><Skeleton className="h-16" /></div>
        ) : cases.length === 0 ? (
          <EmptyState className="mt-4" title={filter === 'draft' ? 'Nothing to review' : 'No questions here'}>
            {filter === 'draft' && !frozen
              ? (set.totals.approved >= set.target_size ? 'Every draft has a decision. Freeze the set when you are ready.' : 'Draft questions from your documents to start reviewing.')
              : 'Try another filter.'}
          </EmptyState>
        ) : (
          <div className="mt-4 grid gap-6 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
            <nav aria-label="Questions" className={cn('min-w-0', selected && 'hidden lg:block')}>
              <p className="mb-2 text-micro text-ink-muted">{total > cases.length ? `First ${cases.length} of ${total}` : `${total} question${total === 1 ? '' : 's'}`}</p>
              <ul className="max-h-[70vh] space-y-1 overflow-y-auto pr-1">
                {cases.map((c) => (
                  <li key={c.id}>
                    <button
                      type="button"
                      onClick={() => setSelected(c.id)}
                      aria-current={c.id === selected ? 'true' : undefined}
                      className={cn('w-full rounded-sm px-3 py-2.5 text-left transition-colors hover:bg-surface',
                        c.id === selected && 'bg-surface-strong hover:bg-surface-strong')}
                    >
                      <span className="flex items-center gap-2 text-micro text-ink-muted">
                        <span className="font-mono">{c.key}</span>
                        <span>· {CATEGORY[c.category].label}{c.variant ? ` · ${VARIANT[c.variant] ?? c.variant}` : ''}</span>
                      </span>
                      <span className="mt-1 line-clamp-2 block text-caption text-ink">{c.question}</span>
                      <span className="mt-1.5 flex flex-wrap gap-1.5">
                        {filter === 'all' && <Badge tone={STATUS[c.status].tone}>{STATUS[c.status].label}</Badge>}
                        {c.warnings > 0 && c.status === 'draft' && <Badge tone="warning">{c.warnings} to check</Badge>}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </nav>
            <div className={cn('min-w-0', !selected && 'hidden lg:block')}>
              {selected ? (
                <>
                  <button type="button" onClick={() => setSelected(null)} className="mb-4 inline-flex items-center gap-1.5 text-caption font-medium text-ink-muted hover:text-ink lg:hidden">
                    <ArrowLeft className="h-4 w-4" aria-hidden /> All questions
                  </button>
                  <CaseReview
                    caseId={selected}
                    readOnly={frozen || !canManage}
                    onDecided={onDecided}
                    onSaved={(updated) => setCases((list) => list?.map((c) => (c.id === updated.id ? { ...c, ...updated } : c)) ?? list)}
                    onNext={index < (cases.length - 1) ? () => move(1) : undefined}
                    onPrevious={index > 0 ? () => move(-1) : undefined}
                  />
                </>
              ) : (
                <p className="rounded-md bg-surface p-6 text-caption text-ink-muted">Choose a question to review.</p>
              )}
            </div>
          </div>
        )}
      </section>

      <Modal
        open={confirm === 'freeze'}
        onClose={() => setConfirm(null)}
        title="Freeze this answer key?"
        description={`${set.totals.approved} approved questions become the fixed yardstick for evaluations. A frozen set cannot be edited; documents changing later means starting v${set.version + 1}.`}
        footer={<><Button variant="quiet" onClick={() => setConfirm(null)}>Cancel</Button><Button loading={busy} onClick={() => act('freeze')}>Freeze</Button></>}
      >
        {set.totals.approved < set.target_size && (
          <Notice tone="warning">Only {set.totals.approved} of the {set.target_size} planned questions are approved. Smaller sets make small changes in quality harder to see.</Notice>
        )}
      </Modal>
      <Modal
        open={confirm === 'delete'}
        onClose={() => setConfirm(null)}
        title="Delete this answer key?"
        description="Every draft and every review decision in it is deleted. This cannot be undone."
        footer={<><Button variant="quiet" onClick={() => setConfirm(null)}>Cancel</Button><Button variant="danger" loading={busy} onClick={() => act('delete')}>Delete</Button></>}
      />
    </div>
  );
}

function DraftingStatus({ set, onResume, onStop }: { set: EvalSetDetail; onResume: () => void; onStop: () => void }) {
  const g = set.generation;
  const p = g.progress;
  if (g.state === 'running' || g.state === 'cancelling') {
    const done = p ? Math.min(100, Math.round((p.written / Math.max(1, p.wanted)) * 100)) : 0;
    return (
      <Card tone="surface" className="mt-8" aria-live="polite">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-label font-medium text-ink">{g.state === 'cancelling' ? 'Stopping…' : 'Drafting questions from your documents…'}</p>
            <p className="mt-1 text-caption text-ink-muted">
              {p ? <><span className="tabular-nums">{p.written}</span> of about {p.wanted} written{p.discarded ? <> · {p.discarded} discarded by the automatic checks</> : null}</> : 'Starting'}
              . You can start reviewing while this runs.
            </p>
          </div>
          {g.state === 'running' && <Button size="sm" variant="outline" onClick={onStop}>Stop</Button>}
        </div>
        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-canvas" aria-hidden><div className="h-full rounded-full bg-primary transition-all" style={{ width: `${done}%` }} /></div>
      </Card>
    );
  }
  if (g.state === 'failed') {
    return <Notice tone="error" className="mt-8" action={<Button size="sm" variant="outline" onClick={onResume}>Try again</Button>}>{g.error ?? 'Drafting failed.'}</Notice>;
  }
  if (g.state === 'interrupted') {
    return <Notice tone="warning" className="mt-8" action={<Button size="sm" variant="outline" onClick={onResume}>Resume</Button>}>Drafting stopped before it finished (the server restarted). Drafts already written are kept.</Notice>;
  }
  return null;
}

function Coverage({ set }: { set: EvalSetDetail }) {
  const thin = set.documents.filter((d) => d.approved < d.minimum);
  return (
    <div className="mt-8 grid gap-6 lg:grid-cols-2">
      <Card>
        <SectionHeader title="Kinds of question" description="Approved against the plan. The light bar shows drafts waiting for review." className="mb-5" />
        <ul className="space-y-4">
          {set.categories.map((c) => (
            <li key={c.category}>
              <div className="flex items-baseline justify-between gap-3 text-caption">
                <span className="text-ink" title={CATEGORY[c.category].help}>{CATEGORY[c.category].label}</span>
                <span className="tabular-nums text-ink-muted"><span className="text-ink">{c.approved}</span> / {c.target}{c.draft ? ` · ${c.draft} to review` : ''}</span>
              </div>
              <Meter approved={c.approved} draft={c.draft} target={c.target} />
            </li>
          ))}
        </ul>
      </Card>
      <Card>
        <SectionHeader
          title="Documents"
          description={`Every document needs at least ${set.documents[0]?.minimum ?? 8} approved questions so a problem in one is noticed.`}
          className="mb-5"
        />
        {set.documents.length === 0 ? (
          <p className="text-caption text-ink-muted">No processed documents yet.</p>
        ) : (
          <ul className="max-h-80 space-y-3 overflow-y-auto pr-1">
            {set.documents.map((d) => (
              <li key={d.document_id} className="flex items-center justify-between gap-3 text-caption">
                <span className="min-w-0 truncate text-ink" title={d.document}>{d.document}</span>
                <span className="flex shrink-0 items-center gap-2 tabular-nums text-ink-muted">
                  {d.draft > 0 && <span>{d.draft} to review</span>}
                  <Badge tone={d.approved >= d.minimum ? 'success' : 'outline'}>{d.approved} approved</Badge>
                </span>
              </li>
            ))}
          </ul>
        )}
        {thin.length > 0 && set.totals.approved > 0 && (
          <p className="mt-4 border-t border-border pt-3 text-caption text-ink-muted">
            {thin.length} document{thin.length === 1 ? ' has' : 's have'} fewer than {thin[0].minimum}. Drafting more favours the least covered documents.
          </p>
        )}
      </Card>
    </div>
  );
}

function Meter({ approved, draft, target }: { approved: number; draft: number; target: number }) {
  const scale = Math.max(target, approved + draft, 1);
  return (
    <div className="mt-1.5 flex h-1.5 overflow-hidden rounded-full bg-surface" aria-hidden>
      <div className="h-full bg-success" style={{ width: `${(approved / scale) * 100}%` }} />
      <div className="h-full bg-success/30" style={{ width: `${(draft / scale) * 100}%` }} />
    </div>
  );
}
