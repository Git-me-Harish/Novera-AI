import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { ScrollText } from 'lucide-react';
import { format } from 'date-fns';
import { errorMessage, type AuditEvent } from '../../services/api';
import { Badge, Button, DatePicker, EmptyState, Field, Notice, Pagination, Select, Skeleton, cn, type BadgeTone } from '../../ui';

/**
 * An audit log: filters, the newest events first, and page controls. Shared
 * by an organization's own log and the platform log; each passes how to load
 * a page and which activity categories to offer.
 */

/** Mirrors app.services.tenancy.audit.Action. Unknown actions show raw. */
export const ACTIONS: Record<string, string> = {
  'auth.login': 'Signed in',
  'auth.login_failed': 'Failed sign-in',
  'auth.logout': 'Signed out',
  'auth.password_changed': 'Changed password',
  'auth.password_reset': 'Reset password',
  'auth.registered': 'Registered',
  'user.created': 'Created member',
  'user.updated': 'Updated member',
  'user.role_changed': 'Changed role',
  'user.deactivated': 'Deactivated member',
  'user.reactivated': 'Reactivated member',
  'user.deleted': 'Deleted member',
  'user.password_reset_by_admin': 'Reset a member’s password',
  'invitation.created': 'Sent invitation',
  'invitation.revoked': 'Revoked invitation',
  'invitation.accepted': 'Accepted invitation',
  'organization.created': 'Created organization',
  'organization.updated': 'Updated organization',
  'organization.suspended': 'Suspended organization',
  'organization.reactivated': 'Reactivated organization',
  'organization.deleted': 'Deleted organization',
  'organization.limits_changed': 'Changed limits',
  'organization.owner_appointed': 'Appointed an owner',
  'organization.owner_removed': 'Removed an owner',
  'organization.branding_updated': 'Changed branding',
  'organization.exported': 'Exported organization data',
  'platform.roles_changed': 'Changed platform roles',
  'platform.staff_deactivated': 'Deactivated staff',
  'platform.staff_reactivated': 'Reactivated staff',
  'ai_settings.updated': 'Changed AI models',
  'ai_settings.reset': 'Reset AI models',
  'document.uploaded': 'Uploaded document',
  'document.deleted': 'Deleted document',
  'document.reprocessed': 'Reprocessed document',
  'document.updated': 'Edited document details',
  'document.moved': 'Moved document to another knowledge base',
  'knowledge_base.created': 'Created knowledge base',
  'knowledge_base.updated': 'Edited knowledge base',
  'knowledge_base.deleted': 'Deleted knowledge base',
  'knowledge_base.access_changed': 'Changed who can read a knowledge base',
  'knowledge_group.created': 'Created group',
  'knowledge_group.updated': 'Edited group',
  'knowledge_group.deleted': 'Deleted group',
  'knowledge_group.members_changed': 'Changed group members',
  'chunk.edited': 'Edited chunk',
  'chunk.reverted': 'Restored chunk',
  'chunk.deleted': 'Deleted chunk',
  'quota.exceeded': 'Hit a plan limit',
  'access.denied': 'Was denied access',
  'evaluation.set_created': 'Created answer key',
  'evaluation.set_frozen': 'Froze answer key',
  'evaluation.set_deleted': 'Deleted answer key',
  'evaluation.set_exported': 'Downloaded answer key',
  'support.requested': 'Asked for support access',
  'support.approved': 'Approved support access',
  'support.denied': 'Declined support access',
  'support.revoked': 'Revoked support access',
  'support.cancelled': 'Withdrew a support request',
  'support.break_glass': 'Used emergency support access',
  'support.session_started': 'Opened a support session',
};

export interface AuditCategory {
  value: string;
  label: string;
}

export interface AuditQuery {
  action?: string;
  outcome?: AuditEvent['outcome'];
  since?: string;
  until?: string;
  limit: number;
  cursor?: string | null;
}

export type AuditLoader = (query: AuditQuery) => Promise<{ items: AuditEvent[]; next_cursor: string | null }>;

const OUTCOME_TONE: Record<AuditEvent['outcome'], BadgeTone> = { success: 'neutral', failure: 'error', denied: 'warning' };

const PAGE_SIZE = 20;

/** `yyyy-mm-dd` from a date input → ISO bound for the whole local day. */
const dayBound = (day: string, end: boolean) => (day ? new Date(`${day}T${end ? '23:59:59.999' : '00:00:00'}`).toISOString() : undefined);

function Row({ event, subject }: { event: AuditEvent; subject?: (event: AuditEvent) => ReactNode }) {
  const label = ACTIONS[event.action] ?? event.action;
  const details = Object.entries(event.details ?? {});
  const about = subject?.(event);
  return (
    <li>
      <details className="group">
        <summary className="grid cursor-pointer list-none grid-cols-[1fr_auto] gap-x-4 gap-y-1 px-4 py-3 hover:bg-surface sm:grid-cols-[10rem_1fr_auto]">
          <time dateTime={event.created_at} className="text-caption tabular-nums text-ink-muted sm:text-caption">
            {format(new Date(event.created_at), 'd MMM yyyy, HH:mm:ss')}
          </time>
          <span className="col-span-2 row-start-2 min-w-0 text-caption text-ink sm:col-span-1 sm:row-start-auto">
            <span className="font-medium">{event.actor_email ?? 'System'}</span>{' '}
            <span className="text-ink-muted">{label.charAt(0).toLowerCase() + label.slice(1)}</span>
            {typeof event.details?.email === 'string' && <span className="text-ink-muted"> · {event.details.email}</span>}
            {typeof event.details?.filename === 'string' && <span className="text-ink-muted"> · {event.details.filename}</span>}
            {about && <span className="text-ink-muted"> · {about}</span>}
          </span>
          <span className="flex flex-wrap justify-end gap-1 justify-self-end">
            {typeof event.details?.support_grant_id === 'string' && <Badge tone="info">Novera support</Badge>}
            {event.outcome !== 'success' && <Badge tone={OUTCOME_TONE[event.outcome]}>{event.outcome}</Badge>}
          </span>
        </summary>
        <dl className="grid gap-x-6 gap-y-2 border-t border-border bg-surface px-4 py-3 text-caption sm:grid-cols-[10rem_1fr]">
          {[
            ['Action', event.action],
            ['Role', event.actor_role],
            ['Target', event.target_type ? `${event.target_type} ${event.target_id ?? ''}` : null],
            ['Organization', event.subject_organization_id ?? null],
            ['IP address', event.ip_address],
            ['Browser', event.user_agent],
            ['Request', event.request_id],
          ].filter(([, v]) => v).map(([k, v]) => (
            <div key={k as string} className="contents">
              <dt className="text-ink-muted">{k}</dt>
              <dd className="break-all font-mono text-ink">{v}</dd>
            </div>
          ))}
          {details.length > 0 && (
            <>
              <dt className="text-ink-muted">Details</dt>
              <dd>
                <pre className="overflow-x-auto whitespace-pre-wrap break-all font-mono text-ink">{JSON.stringify(event.details, null, 2)}</pre>
              </dd>
            </>
          )}
        </dl>
      </details>
    </li>
  );
}

export default function AuditTrail({ load: loadPage, categories, emptyHint, subject, className }: {
  load: AuditLoader;
  categories: AuditCategory[];
  /** Shown when nothing has happened yet. */
  emptyHint: ReactNode;
  /** Extra text after the action, e.g. the organization a platform event concerns. */
  subject?: (event: AuditEvent) => ReactNode;
  className?: string;
}) {
  const [category, setCategory] = useState('');
  const [outcome, setOutcome] = useState<'' | AuditEvent['outcome']>('');
  const [since, setSince] = useState('');
  const [until, setUntil] = useState('');
  const [items, setItems] = useState<AuditEvent[]>([]);
  // The cursor that opens each page visited so far (page 1 has none), so
  // Previous returns to exactly the rows shown before.
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [page, setPage] = useState(1);
  const [next, setNext] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const seq = useRef(0);

  const query = useCallback((cursor?: string | null) => loadPage({
    action: category || undefined,
    outcome: outcome || undefined,
    since: dayBound(since, false),
    until: dayBound(until, true),
    limit: PAGE_SIZE,
    cursor,
  }), [loadPage, category, outcome, since, until]);

  const show = useCallback(async (target: number, cursor: string | null) => {
    const mine = ++seq.current;
    setLoading(true);
    setError(null);
    try {
      const result = await query(cursor);
      if (mine !== seq.current) return;
      setItems(result.items);
      setNext(result.next_cursor);
      setPage(target);
      setCursors((known) => {
        const list = known.slice(0, target);
        list[target - 1] = cursor;
        return list;
      });
    } catch (err) {
      if (mine === seq.current) setError(errorMessage(err, 'Could not load the audit log'));
    } finally {
      if (mine === seq.current) setLoading(false);
    }
  }, [query]);

  const load = useCallback(() => show(1, null), [show]);
  useEffect(() => { load(); }, [load]);

  const go = (target: number) => {
    const cursor = target > page ? next : cursors[target - 1] ?? null;
    if (target > page && !next) return;
    show(target, cursor);
    top.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const filtered = Boolean(category || outcome || since || until);

  return (
    <div className={className}>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Activity">
          <Select value={category} onChange={(e) => setCategory(e.target.value)}>
            {categories.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </Select>
        </Field>
        <Field label="Outcome">
          <Select value={outcome} onChange={(e) => setOutcome(e.target.value as typeof outcome)}>
            <option value="">Any</option>
            <option value="success">Succeeded</option>
            <option value="denied">Denied</option>
            <option value="failure">Failed</option>
          </Select>
        </Field>
        <Field label="From">
          <DatePicker value={since} max={until || undefined} onChange={setSince} placeholder="Any time" />
        </Field>
        <Field label="To">
          <DatePicker value={until} min={since || undefined} onChange={setUntil} placeholder="Today" />
        </Field>
      </div>
      {filtered && (
        <button type="button" className="mt-3 text-caption font-medium text-link hover:underline"
          onClick={() => { setCategory(''); setOutcome(''); setSince(''); setUntil(''); }}>
          Clear filters
        </button>
      )}

      <div ref={top} className="mt-6 scroll-mt-6">
        {loading && items.length === 0 ? (
          <div className="space-y-2">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-12" />)}</div>
        ) : error && items.length === 0 ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : items.length === 0 ? (
          <EmptyState icon={<ScrollText className="h-8 w-8" />} title={filtered ? 'No matching events' : 'No activity yet'}>
            {filtered ? 'Try a wider date range or another filter.' : emptyHint}
          </EmptyState>
        ) : (
          <>
            <ol className={cn('divide-y divide-border rounded-md border border-border bg-canvas transition-opacity', loading && 'opacity-50')} aria-busy={loading}>
              {items.map((event) => <Row key={event.id} event={event} subject={subject} />)}
            </ol>
            {error && <div className="mt-4"><Notice tone="error">{error}</Notice></div>}
            <Pagination
              className="mt-4"
              label="Audit log pages"
              page={page}
              pageSize={PAGE_SIZE}
              hasMore={Boolean(next)}
              count={items.length}
              onChange={go}
            />
          </>
        )}
      </div>
    </div>
  );
}
