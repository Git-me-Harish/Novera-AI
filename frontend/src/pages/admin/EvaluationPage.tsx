import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ClipboardCheck, Plus } from 'lucide-react';
import { format } from 'date-fns';
import api, { errorMessage, type EvalSetSummary } from '../../services/api';
import { Badge, Button, Checkbox, EmptyState, Field, Input, Modal, Notice, PageHeader, Select, Skeleton } from '../../ui';
import { generationActive } from '../../components/evaluation/labels';
import { useAuth } from '../../contexts/AuthContext';

const SIZES = [50, 100, 150, 200];

/** Answer keys: reviewed questions every model or settings change is measured against. */
export default function EvaluationPage() {
  // View-only support access reads answer keys but cannot create or change them.
  const canManage = useAuth().can('evaluation.manage');
  const [sets, setSets] = useState<EvalSetSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => {
    setError(null);
    api.listEvalSets().then(setSets).catch((err) => setError(errorMessage(err, 'Could not load answer keys')));
  }, []);
  useEffect(() => { load(); }, [load]);

  const latestFrozen = sets?.find((s) => s.status === 'frozen');

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Administration"
        title="Answer quality"
        description="An answer key is a set of questions about your documents with answers that people who know them have checked. Every change to models or settings is measured against it before it reaches your members."
        actions={canManage && <Button leading={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>New answer key</Button>}
      />

      <div className="mt-8">
        {error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : !sets ? (
          <div className="space-y-3"><Skeleton className="h-28" /><Skeleton className="h-28" /></div>
        ) : sets.length === 0 ? (
          <EmptyState
            icon={<ClipboardCheck className="h-5 w-5" />}
            title="No answer key yet"
            action={canManage ? <Button onClick={() => setCreating(true)}>Create the first one</Button> : undefined}
          >
            Novera drafts questions from your documents. You approve, correct or reject each one, then freeze the set.
          </EmptyState>
        ) : (
          <ul className="space-y-3">
            {sets.map((set) => <SetRow key={set.id} set={set} />)}
          </ul>
        )}
      </div>

      <CreateSetModal open={creating} onClose={() => setCreating(false)} latestFrozen={latestFrozen} />
    </div>
  );
}

function SetRow({ set }: { set: EvalSetSummary }) {
  const done = Math.min(100, Math.round((set.totals.approved / Math.max(1, set.target_size)) * 100));
  return (
    <li>
      <Link
        to={`/admin/evaluation/${set.id}`}
        className="block rounded-md border border-border bg-canvas p-5 transition-colors hover:border-ink/40"
      >
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-display text-heading-sm text-ink">{set.name}</h2>
          <Badge tone="outline">v{set.version}</Badge>
          {set.status === 'frozen' ? <Badge tone="success">Frozen</Badge> : <Badge tone="warning">In review</Badge>}
          {generationActive(set.generation) && <Badge tone="info">Drafting…</Badge>}
        </div>
        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-surface" aria-hidden>
          <div className="h-full rounded-full bg-success" style={{ width: `${done}%` }} />
        </div>
        <p className="mt-2 text-caption text-ink-muted">
          <span className="tabular-nums text-ink">{set.totals.approved}</span> of {set.target_size} approved
          {set.totals.draft > 0 && <> · <span className="tabular-nums">{set.totals.draft}</span> to review</>}
          {set.totals.rejected > 0 && <> · <span className="tabular-nums">{set.totals.rejected}</span> rejected</>}
          {set.frozen_at && <> · frozen {format(new Date(set.frozen_at), 'd MMM yyyy')}</>}
        </p>
      </Link>
    </li>
  );
}

function CreateSetModal({ open, onClose, latestFrozen }: {
  open: boolean;
  onClose: () => void;
  latestFrozen?: EvalSetSummary;
}) {
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [size, setSize] = useState('150');
  const [carryOver, setCarryOver] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      const created = await api.createEvalSet({
        name: name.trim() || undefined,
        target_size: Number(size),
        copy_from: latestFrozen && carryOver ? latestFrozen.id : undefined,
      });
      navigate(`/admin/evaluation/${created.id}`);
    } catch (err) {
      setError(errorMessage(err, 'Could not create the answer key'));
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="New answer key"
      description="You can draft questions from your documents as soon as it is created."
      footer={
        <>
          <Button variant="quiet" onClick={onClose}>Cancel</Button>
          <Button onClick={create} loading={busy}>Create</Button>
        </>
      }
    >
      <div className="space-y-5">
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="Name" optional hint="For example “Lending policies, December”.">
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
        </Field>
        <Field label="Questions to approve" hint="150 is enough to tell a real change from noise. Plan about an hour of review per 50.">
          <Select value={size} onChange={(e) => setSize(e.target.value)}>
            {SIZES.map((n) => <option key={n} value={String(n)}>{n} questions</option>)}
          </Select>
        </Field>
        {latestFrozen && (
          <Checkbox
            checked={carryOver}
            onChange={(e) => setCarryOver(e.target.checked)}
            label={`Start from the ${latestFrozen.totals.approved} approved questions of v${latestFrozen.version}`}
            description="Use this when documents changed: re-check the old questions instead of writing them again."
          />
        )}
      </div>
    </Modal>
  );
}
