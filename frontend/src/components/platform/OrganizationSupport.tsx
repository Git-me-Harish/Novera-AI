import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { LifeBuoy, ShieldAlert } from 'lucide-react';
import { errorMessage } from '../../services/api';
import platformApi, { type PlatformOrganizationDetail, type SentSupportRequest } from '../../services/platform';
import {
  SUPPORT_HOURS, SUPPORT_LEVEL_HINT, SUPPORT_LEVEL_LABEL, SUPPORT_NEVER,
  type SupportGrant, type SupportLevel,
} from '../../services/support';
import { useAuth } from '../../contexts/AuthContext';
import GrantSummary from '../support/GrantSummary';
import { Button, Card, EmptyState, Field, Modal, Notice, SectionHeader, Segmented, Select, Skeleton, Textarea } from '../../ui';
import { toast } from '../../utils/toast';

/** Kept in step with REASON_MIN and BREAK_GLASS_REASON_MIN in app/services/support/grants.py. */
const REASON_MIN = 10;
const BREAK_GLASS_REASON_MIN = 20;

const LEVELS = (['view', 'edit'] as SupportLevel[]).map((id) => ({ id, label: SUPPORT_LEVEL_LABEL[id] }));
const OPEN = new Set(['pending', 'approved']);

function announce(sent: SentSupportRequest, what: string) {
  if (sent.owners_notified === 0) toast.warning(`${what}, but the organization has no active owner to tell`);
  else if (!sent.email_sent) toast.warning(`${what}. Email is not configured, so tell the owners yourself`);
  else toast.success(`${what}. ${sent.owners_notified === 1 ? 'The owner was' : `${sent.owners_notified} owners were`} emailed`);
}

/**
 * An organization's support access as staff see it: the grants (metadata,
 * never content), a request to its owners, and, for platform owners,
 * emergency access that the owners are told about at once.
 */
export default function OrganizationSupport({ organization }: { organization: PlatformOrganizationDetail }) {
  const { user, can } = useAuth();
  const navigate = useNavigate();
  const canRequest = can('platform.support.request');
  const canBreakGlass = can('platform.support.break_glass');
  const suspended = organization.status === 'suspended';

  const [grants, setGrants] = useState<SupportGrant[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [level, setLevel] = useState<SupportLevel>('view');
  const [hours, setHours] = useState(4);
  const [sending, setSending] = useState(false);
  const [emergency, setEmergency] = useState(false);
  const [emergencyReason, setEmergencyReason] = useState('');

  const load = useCallback(() => {
    setError(null);
    platformApi.listOrganizationSupportGrants(organization.id)
      .then(setGrants)
      .catch((err) => setError(errorMessage(err, 'Could not load support access')));
  }, [organization.id]);
  useEffect(() => { load(); }, [load]);

  // One open grant per person and organization: the server refuses a second.
  const mine = grants?.find((g) => g.requested_by_email === user?.email && OPEN.has(g.status)) ?? null;

  const request = async () => {
    setSending(true);
    try {
      announce(await platformApi.requestSupport(organization.id, { reason: reason.trim(), level, hours }), 'Request sent');
      setReason('');
      load();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not send the request'));
    } finally {
      setSending(false);
    }
  };

  const breakGlass = async () => {
    setSending(true);
    try {
      announce(await platformApi.breakGlass(organization.id, emergencyReason.trim()), 'Emergency access granted');
      setEmergency(false);
      setEmergencyReason('');
      navigate('/platform/support');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not grant emergency access'));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-8">
      {canRequest && (
        <Card>
          <SectionHeader
            title="Ask for access"
            description="The organization’s owners get an email and decide the level and how long. You see nothing inside until they approve."
            actions={canBreakGlass && !suspended && (
              <Button variant="outline" leading={<ShieldAlert className="h-4 w-4" />} onClick={() => setEmergency(true)}>Emergency access</Button>
            )}
          />
          {suspended ? (
            <Notice className="mt-5" tone="warning">A suspended organization cannot grant support access. Reactivate it first.</Notice>
          ) : mine ? (
            <Notice className="mt-5" tone="info" action={<Button size="sm" variant="outline" onClick={() => navigate('/platform/support')}>Your support access</Button>}>
              {mine.status === 'pending' ? 'Your request is waiting for the owner.' : 'You already have access here.'}
            </Notice>
          ) : (
            <div className="mt-5 space-y-5">
              <Field label="Why you need access" hint={`The owners read this. At least ${REASON_MIN} characters; a ticket number helps.`}>
                <Textarea value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} rows={3} />
              </Field>
              <div>
                <p className="mb-2 text-caption font-medium text-ink">Level you are asking for</p>
                <Segmented label="Level you are asking for" items={LEVELS} value={level} onChange={setLevel} />
                <p className="mt-2 text-caption text-ink-muted">{SUPPORT_LEVEL_HINT[level]}</p>
              </div>
              <div className="flex flex-wrap items-end justify-end gap-3">
                <Field label="For" className="mr-auto min-w-[10rem]">
                  <Select value={String(hours)} onChange={(e) => setHours(Number(e.target.value))}>
                    {SUPPORT_HOURS.map((h) => <option key={h} value={h}>{h === 1 ? '1 hour' : `${h} hours`}</option>)}
                  </Select>
                </Field>
                <Button onClick={request} loading={sending} disabled={reason.trim().length < REASON_MIN}>Send request</Button>
              </div>
              <p className="text-caption text-ink-muted">{SUPPORT_NEVER}</p>
            </div>
          )}
        </Card>
      )}

      <section aria-labelledby="org-support-grants">
        <SectionHeader title={<span id="org-support-grants">Requests and grants</span>} className="mb-4" />
        {error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : grants === null ? (
          <div className="space-y-4">{[0, 1].map((i) => <Skeleton key={i} className="h-28" />)}</div>
        ) : grants.length === 0 ? (
          <EmptyState icon={<LifeBuoy className="h-8 w-8" />} title="No support access yet">
            Requests to this organization’s owners, and what they decided, appear here.
          </EmptyState>
        ) : (
          <div className="space-y-4">
            {grants.map((g) => <GrantSummary key={g.id} grant={g} heading={g.requested_by_email} />)}
          </div>
        )}
      </section>

      <Modal
        open={emergency}
        onClose={() => !sending && setEmergency(false)}
        dismissible={!sending}
        title="Use emergency access?"
        description={`For incidents only, when the owners cannot be reached. You get view-only access for a short time without approval. The owners are emailed at once, and both audit logs record it with your reason.`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setEmergency(false)} disabled={sending}>Cancel</Button>
            <Button variant="danger" loading={sending} disabled={emergencyReason.trim().length < BREAK_GLASS_REASON_MIN} onClick={breakGlass}>
              Grant emergency access
            </Button>
          </>
        }
      >
        <Field label="The incident" hint={`At least ${BREAK_GLASS_REASON_MIN} characters. The owners read this.`}>
          <Textarea value={emergencyReason} onChange={(e) => setEmergencyReason(e.target.value)} maxLength={1000} rows={3} />
        </Field>
      </Modal>
    </div>
  );
}
