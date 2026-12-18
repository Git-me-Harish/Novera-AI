import { useCallback, useEffect, useState } from 'react';
import api, { errorMessage, type OrganizationUsage } from '../../services/api';
import { QuotaMeter, formatBytes } from '../../components/admin/QuotaMeter';
import { ConsumptionPanel, type Period } from '../../components/usage/Consumption';
import { Badge, Button, Card, Notice, PageHeader, SectionHeader, Skeleton } from '../../ui';

const RATE_LABELS: Record<keyof OrganizationUsage['rate_limits'], { label: string; unit: string }> = {
  chat_per_minute: { label: 'Questions', unit: 'per minute' },
  chat_messages_per_day: { label: 'Questions', unit: 'per day' },
  upload_per_minute: { label: 'Uploads', unit: 'per minute' },
  api_per_minute: { label: 'All API requests', unit: 'per minute' },
  chat_concurrent: { label: 'Answers at once', unit: 'across the organization' },
};

// Shared by everyone in the organization (see RateLimitMiddleware); 0 means no daily cap.
const rateValue = (key: keyof OrganizationUsage['rate_limits'], value: number) =>
  key === 'chat_messages_per_day' && value === 0 ? 'No limit' : value.toLocaleString();

export default function UsagePage() {
  const [usage, setUsage] = useState<OrganizationUsage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [period, setPeriod] = useState<Period>('30');

  const load = useCallback(() => {
    setError(null);
    api.getOrganizationUsage(Number(period)).then(setUsage).catch((err) => setError(errorMessage(err, 'Could not load usage')));
  }, [period]);
  useEffect(() => { load(); }, [load]);

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Administration"
        title="Usage & limits"
        description="What your organization uses against its plan, and the model tokens it consumes. Limits are set by the platform operator."
        actions={usage && <Badge tone={usage.status === 'active' ? 'success' : 'error'}>{usage.status === 'active' ? 'Active' : 'Suspended'}</Badge>}
      />

      {error ? (
        <div className="mt-8"><Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice></div>
      ) : !usage ? (
        <div className="mt-8 space-y-4"><Skeleton className="h-48" /><Skeleton className="h-40" /></div>
      ) : (
        <div className="mt-8 space-y-6">
          {usage.status === 'suspended' && (
            <Notice tone="error" title="This organization is suspended">
              Members cannot sign in or ask questions until the platform operator reactivates it.
            </Notice>
          )}
          <Card>
            <SectionHeader description="Uploads and invitations are refused once a limit is reached." title="Plan limits" className="mb-5" />
            <div className="space-y-6">
              <QuotaMeter label="Members" entry={usage.quotas.users} />
              <QuotaMeter label="Documents" entry={usage.quotas.documents} />
              <QuotaMeter label="Storage" entry={usage.quotas.storage_bytes} format={formatBytes} />
            </div>
            <p className="mt-6 border-t border-border pt-4 text-caption text-ink-muted">
              {usage.quotas.pending_invitations ?? 0} pending invitation{usage.quotas.pending_invitations === 1 ? '' : 's'} count toward the member limit.
            </p>
          </Card>

          <Card>
            <SectionHeader description="Shared by everyone in the organization. Requests over a limit are asked to retry shortly." title="Rate limits" className="mb-5" />
            <dl className="grid gap-4 sm:grid-cols-2">
              {(Object.keys(RATE_LABELS) as (keyof OrganizationUsage['rate_limits'])[]).map((key) => (
                <div key={key} className="rounded-sm bg-surface p-4">
                  <dt className="text-caption text-ink-muted">{RATE_LABELS[key].label} · {RATE_LABELS[key].unit}</dt>
                  <dd className="mt-1 font-display text-heading-sm tabular-nums text-ink">{rateValue(key, usage.rate_limits[key])}</dd>
                </div>
              ))}
            </dl>
          </Card>

          <ConsumptionPanel consumption={usage.consumption} period={period} onPeriodChange={setPeriod} />
        </div>
      )}
    </div>
  );
}
