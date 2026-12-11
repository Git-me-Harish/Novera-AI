import type { ReactNode } from 'react';
import { format, formatDistanceToNow } from 'date-fns';
import { SUPPORT_LEVEL_LABEL, SUPPORT_STATUS_LABEL, type SupportGrant, type SupportStatus } from '../../services/support';
import { Badge, Card, type BadgeTone } from '../../ui';

const STATUS_TONE: Record<SupportStatus, BadgeTone> = {
  pending: 'warning',
  approved: 'success',
  denied: 'neutral',
  revoked: 'neutral',
  cancelled: 'neutral',
  expired: 'neutral',
};

const when = (iso: string) => format(new Date(iso), 'd MMM yyyy, HH:mm');
const fromNow = (iso: string) => formatDistanceToNow(new Date(iso), { addSuffix: true });

/** One line on where the grant stands, in the words both sides read. */
export function grantTiming(grant: SupportGrant): string {
  switch (grant.status) {
    case 'pending':
      return grant.request_expires_at ? `Asked ${fromNow(grant.created_at)} · lapses ${fromNow(grant.request_expires_at)} unless decided` : `Asked ${fromNow(grant.created_at)}`;
    case 'approved':
      return grant.expires_at ? `Ends ${fromNow(grant.expires_at)} (${when(grant.expires_at)})` : 'Active';
    case 'expired':
      return grant.expires_at ? `Ended ${when(grant.expires_at)}` : `Lapsed without a decision`;
    case 'denied':
      return grant.decided_at ? `Declined ${when(grant.decided_at)}${grant.decided_by_email ? ` by ${grant.decided_by_email}` : ''}` : 'Declined';
    case 'revoked':
      return grant.ended_at ? `Revoked ${when(grant.ended_at)}${grant.ended_by_email ? ` by ${grant.ended_by_email}` : ''}` : 'Revoked';
    case 'cancelled':
      return grant.ended_at ? `Withdrawn ${when(grant.ended_at)}` : 'Withdrawn';
  }
}

/**
 * A support grant as both sides see it: who asked, why, at what level and
 * for how long. `heading` names the other party (the staff member for an
 * owner, the organization for staff); `children` holds the actions.
 */
export default function GrantSummary({ grant, heading, children }: {
  grant: SupportGrant;
  heading: ReactNode;
  children?: ReactNode;
}) {
  const level = grant.level ?? grant.requested_level;
  return (
    <Card>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-ink">{heading}</p>
          <p className="text-caption text-ink-muted">{grantTiming(grant)}</p>
        </div>
        <div className="flex flex-wrap gap-1">
          {grant.break_glass && <Badge tone="error">Emergency</Badge>}
          <Badge tone="outline">
            {SUPPORT_LEVEL_LABEL[level]}
            {grant.status === 'pending' && ` · ${grant.requested_hours} h asked`}
          </Badge>
          <Badge tone={STATUS_TONE[grant.status]}>{SUPPORT_STATUS_LABEL[grant.status]}</Badge>
        </div>
      </div>
      <p className="mt-3 whitespace-pre-line break-words text-body text-ink">{grant.reason}</p>
      {grant.last_session_at && (
        <p className="mt-2 text-caption text-ink-muted">Last session opened {fromNow(grant.last_session_at)}</p>
      )}
      {children && <div className="mt-4 flex flex-wrap items-end justify-end gap-2">{children}</div>}
    </Card>
  );
}
