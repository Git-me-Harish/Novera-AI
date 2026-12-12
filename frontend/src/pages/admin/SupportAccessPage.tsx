import { useCallback, useEffect, useState } from 'react';
import { LifeBuoy } from 'lucide-react';
import { errorMessage } from '../../services/api';
import supportAccessApi, {
  SUPPORT_HOURS, SUPPORT_LEVEL_HINT, SUPPORT_LEVEL_LABEL, SUPPORT_NEVER,
  type SupportGrant, type SupportLevel,
} from '../../services/support';
import GrantSummary from '../../components/support/GrantSummary';
import { useAuth } from '../../contexts/AuthContext';
import { Button, EmptyState, Field, Modal, Notice, PageHeader, SectionHeader, Segmented, Select, Skeleton } from '../../ui';
import { toast } from '../../utils/toast';

const LEVELS = (['view', 'edit'] as SupportLevel[]).map((id) => ({ id, label: SUPPORT_LEVEL_LABEL[id] }));

/** The durations an owner may pick: the usual steps up to the server's cap, and whatever was asked for. */
function hourChoices(asked: number, max: number): number[] {
  return [...new Set([...SUPPORT_HOURS.filter((h) => h <= max), Math.min(asked, max)])].sort((a, b) => a - b);
}

const hoursLabel = (hours: number) => (hours === 1 ? '1 hour' : hours % 24 === 0 ? `${hours / 24} day${hours === 24 ? '' : 's'}` : `${hours} hours`);

function PendingRequest({ grant, maxHours, onDecided }: {
  grant: SupportGrant;
  maxHours: number;
  onDecided: (updated: SupportGrant) => void;
}) {
  const [level, setLevel] = useState<SupportLevel>(grant.requested_level);
  const [hours, setHours] = useState(Math.min(grant.requested_hours, maxHours));
  const [working, setWorking] = useState<'approve' | 'deny' | null>(null);

  const decide = async (approve: boolean) => {
    setWorking(approve ? 'approve' : 'deny');
    try {
      const updated = approve ? await supportAccessApi.approve(grant.id, level, hours) : await supportAccessApi.deny(grant.id);
      toast.success(approve ? `${grant.requested_by_email} has ${SUPPORT_LEVEL_LABEL[level].toLowerCase()} access for ${hoursLabel(hours)}` : 'Request declined');
      onDecided(updated);
    } catch (err) {
      toast.error(errorMessage(err, 'Could not record your decision'));
    } finally {
      setWorking(null);
    }
  };

  return (
    <GrantSummary grant={grant} heading={grant.requested_by_email}>
      <div className="w-full space-y-4">
        <div>
          <p className="mb-2 text-caption font-medium text-ink">Access level</p>
          <Segmented label="Access level" items={LEVELS} value={level} onChange={setLevel} />
          <p className="mt-2 text-caption text-ink-muted">{SUPPORT_LEVEL_HINT[level]}</p>
        </div>
        <div className="flex flex-wrap items-end justify-end gap-2">
          <Field label="For" className="mr-auto min-w-[10rem]">
            <Select value={String(hours)} onChange={(e) => setHours(Number(e.target.value))}>
              {hourChoices(grant.requested_hours, maxHours).map((h) => <option key={h} value={h}>{hoursLabel(h)}</option>)}
            </Select>
          </Field>
          <Button variant="ghost" onClick={() => decide(false)} loading={working === 'deny'} disabled={working !== null}>Decline</Button>
          <Button onClick={() => decide(true)} loading={working === 'approve'} disabled={working !== null}>Approve</Button>
        </div>
      </div>
    </GrantSummary>
  );
}

/**
 * The owner's say over Novera support. Staff see nothing inside the
 * organization until the owner approves a request here, at a level and for a
 * time the owner picks; access ends on its own and can be revoked at any time.
 */
export default function SupportAccessPage() {
  const owner = useAuth().can('support.approve');
  const [grants, setGrants] = useState<SupportGrant[] | null>(null);
  const [maxHours, setMaxHours] = useState(72);
  const [error, setError] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<SupportGrant | null>(null);
  const [working, setWorking] = useState(false);

  const load = useCallback(() => {
    setError(null);
    supportAccessApi.list()
      .then(({ items, max_hours }) => { setGrants(items); setMaxHours(max_hours); })
      .catch((err) => setError(errorMessage(err, 'Could not load support access')));
  }, []);
  useEffect(() => { if (owner) load(); }, [load, owner]);

  const replace = (updated: SupportGrant) =>
    setGrants((prev) => prev?.map((g) => (g.id === updated.id ? updated : g)) ?? prev);

  const revoke = async (grant: SupportGrant) => {
    setWorking(true);
    try {
      replace(await supportAccessApi.revoke(grant.id));
      toast.success(`${grant.requested_by_email} no longer has access`);
      setRevoking(null);
    } catch (err) {
      toast.error(errorMessage(err, 'Could not revoke access'));
    } finally {
      setWorking(false);
    }
  };

  const pending = grants?.filter((g) => g.status === 'pending') ?? [];
  const active = grants?.filter((g) => g.status === 'approved') ?? [];
  const history = grants?.filter((g) => g.status !== 'pending' && g.status !== 'approved') ?? [];

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Administration"
        title="Support access"
        description="Novera’s support staff see nothing inside your organization unless you approve it here. You choose the level and how long; access ends on its own and you can revoke it at any time. Everything they do is in your audit log."
      />

      <Notice className="mt-8" tone="info" title="What each level allows">
        <span className="block"><strong>{SUPPORT_LEVEL_LABEL.view}:</strong> {SUPPORT_LEVEL_HINT.view}</span>
        <span className="block"><strong>{SUPPORT_LEVEL_LABEL.edit}:</strong> {SUPPORT_LEVEL_HINT.edit}</span>
        <span className="mt-1 block">{SUPPORT_NEVER}</span>
      </Notice>

      <div className="mt-8">
        {!owner ? (
          <Notice tone="warning">Only the organization’s owners decide support access.</Notice>
        ) : error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : grants === null ? (
          <div className="space-y-4">{[0, 1].map((i) => <Skeleton key={i} className="h-40" />)}</div>
        ) : grants.length === 0 ? (
          <EmptyState icon={<LifeBuoy className="h-8 w-8" />} title="No support requests">
            When Novera’s support team needs to look inside your organization, their request appears here and the owners get an email.
          </EmptyState>
        ) : (
          <div className="space-y-10">
            {pending.length > 0 && (
              <section aria-labelledby="support-pending">
                <SectionHeader title={<span id="support-pending">Waiting for your decision</span>} className="mb-4" />
                <div className="space-y-4">
                  {pending.map((g) => <PendingRequest key={g.id} grant={g} maxHours={maxHours} onDecided={replace} />)}
                </div>
              </section>
            )}
            {active.length > 0 && (
              <section aria-labelledby="support-active">
                <SectionHeader title={<span id="support-active">Active now</span>} className="mb-4" />
                <div className="space-y-4">
                  {active.map((g) => (
                    <GrantSummary key={g.id} grant={g} heading={g.requested_by_email}>
                      <Button variant="danger" onClick={() => setRevoking(g)}>Revoke now</Button>
                    </GrantSummary>
                  ))}
                </div>
              </section>
            )}
            {history.length > 0 && (
              <section aria-labelledby="support-history">
                <SectionHeader title={<span id="support-history">History</span>} className="mb-4" />
                <div className="space-y-4">
                  {history.map((g) => <GrantSummary key={g.id} grant={g} heading={g.requested_by_email} />)}
                </div>
              </section>
            )}
          </div>
        )}
      </div>

      <Modal
        open={revoking !== null}
        onClose={() => !working && setRevoking(null)}
        dismissible={!working}
        size="sm"
        title="Revoke support access?"
        description={revoking ? `${revoking.requested_by_email} is cut off at their next request. They would need a new request, and your approval, to return.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRevoking(null)} disabled={working}>Cancel</Button>
            <Button variant="danger" loading={working} onClick={() => revoking && revoke(revoking)}>Revoke</Button>
          </>
        }
      />
    </div>
  );
}
