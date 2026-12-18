import { useEffect, useState, type FormEvent } from 'react';
import { errorMessage } from '../../services/api';
import platformApi, { type OrganizationUpdate, type PlatformOrganizationDetail, type RateLimits } from '../../services/platform';
import { QuotaMeter, formatBytes } from '../admin/QuotaMeter';
import { Button, Card, Field, Input, Notice, SectionHeader, Skeleton, Textarea } from '../../ui';
import { toast } from '../../utils/toast';
import { ConsumptionPanel, type Period } from '../usage/Consumption';
import type { Consumption } from '../../services/api';
import { limitInvalid, limitText, limitValue } from './limits';

const PLAN_LIMITS = [
  ['max_users', 'Members'],
  ['max_documents', 'Documents'],
  ['max_storage_gb', 'Storage (GB)'],
] as const;

const RATES: { key: keyof RateLimits; label: string; unit: string; min: number }[] = [
  { key: 'chat_per_minute', label: 'Questions', unit: 'per minute', min: 1 },
  { key: 'chat_messages_per_day', label: 'Questions', unit: 'per day (0 = no cap)', min: 0 },
  { key: 'upload_per_minute', label: 'Uploads', unit: 'per minute', min: 1 },
  { key: 'api_per_minute', label: 'All API requests', unit: 'per minute', min: 1 },
  { key: 'chat_concurrent', label: 'Answers at once', unit: 'across all servers', min: 1 },
];

/** Usage against the plan, as counts. */
export function UsagePanel({ organization }: { organization: PlatformOrganizationDetail }) {
  const { quotas } = organization;
  return (
    <Card>
      <SectionHeader title="Usage" className="mb-5" />
      <div className="space-y-5">
        <QuotaMeter label="Members" entry={quotas.users} />
        <QuotaMeter label="Documents" entry={quotas.documents} />
        <QuotaMeter label="Storage" entry={quotas.storage_bytes} format={formatBytes} />
      </div>
      <p className="mt-5 text-caption text-ink-muted">
        {organization.counts.members - organization.counts.active_members} deactivated member{organization.counts.members - organization.counts.active_members === 1 ? '' : 's'}
        {quotas.pending_invitations != null && <> · {quotas.pending_invitations} pending invitation{quotas.pending_invitations === 1 ? '' : 's'}</>}
      </p>
    </Card>
  );
}

/**
 * Name, description and plan limits. Read-only without platform.tenants.manage.
 * The parent keys it by the organization's last update, so a save resets it.
 */
export function DetailsPanel({ organization, canManage, onSaved }: {
  organization: PlatformOrganizationDetail;
  canManage: boolean;
  onSaved: () => void;
}) {
  const initial = {
    display_name: organization.display_name,
    description: organization.description ?? '',
    max_users: limitText(organization.limits.max_users),
    max_documents: limitText(organization.limits.max_documents),
    max_storage_gb: limitText(organization.limits.max_storage_gb),
  };
  const [form, setForm] = useState(initial);
  const [saving, setSaving] = useState(false);

  // Send only what changed, so the audit log records exactly that.
  const update: OrganizationUpdate = {};
  if (form.display_name.trim() !== initial.display_name) update.display_name = form.display_name.trim();
  if (form.description.trim() !== initial.description) update.description = form.description.trim() || null;
  for (const [key] of PLAN_LIMITS) {
    if (form[key].trim() !== initial[key]) update[key] = limitValue(form[key]);
  }
  const invalid = form.display_name.trim().length < 2 || PLAN_LIMITS.some(([key]) => limitInvalid(form[key]));
  const changed = Object.keys(update).length > 0;

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      await platformApi.updateOrganization(organization.id, update);
      toast.success('Saved');
      onSaved();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not save'));
    } finally {
      setSaving(false);
    }
  };

  const set = (key: keyof typeof form) => (value: string) => setForm((prev) => ({ ...prev, [key]: value }));

  return (
    <Card>
      <SectionHeader title="Details and plan limits" className="mb-5"
        description={canManage ? 'An empty limit means no limit.' : undefined} />
      <form onSubmit={save} className="space-y-5">
        <Field label="Display name">
          <Input value={form.display_name} onChange={(e) => set('display_name')(e.target.value)} disabled={!canManage} required />
        </Field>
        <Field label="Description" optional>
          <Textarea rows={2} value={form.description} onChange={(e) => set('description')(e.target.value)} disabled={!canManage} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          {PLAN_LIMITS.map(([key, label]) => (
            <Field key={key} label={label} error={limitInvalid(form[key]) ? 'A whole number, 1 or more' : undefined}>
              <Input inputMode="numeric" value={form[key]} onChange={(e) => set(key)(e.target.value)} placeholder="No limit" disabled={!canManage} />
            </Field>
          ))}
        </div>
        {canManage && (
          <div className="flex justify-end gap-2">
            {changed && <Button variant="ghost" onClick={() => setForm(initial)} disabled={saving}>Discard</Button>}
            <Button type="submit" loading={saving} disabled={!changed || invalid}>Save</Button>
          </div>
        )}
      </form>
    </Card>
  );
}

/** Per-organization request limits; an empty box uses the service default. */
export function RateLimitsPanel({ organizationId, canManage }: { organizationId: string; canManage: boolean }) {
  const [effective, setEffective] = useState<RateLimits | null>(null);
  const [form, setForm] = useState<Record<keyof RateLimits, string>>({ chat_per_minute: '', chat_messages_per_day: '', upload_per_minute: '', api_per_minute: '', chat_concurrent: '' });
  const [saved, setSaved] = useState(form);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const apply = (result: { effective: RateLimits; overrides: Partial<RateLimits> }) => {
    const next = Object.fromEntries(RATES.map(({ key }) => [key, limitText(result.overrides[key])])) as Record<keyof RateLimits, string>;
    setEffective(result.effective);
    setForm(next);
    setSaved(next);
  };

  useEffect(() => {
    platformApi.getRateLimits(organizationId).then(apply).catch((err) => setError(errorMessage(err, 'Could not load request limits')));
  }, [organizationId]);

  const invalid = RATES.some(({ key, min }) => limitInvalid(form[key], min));
  const changed = RATES.some(({ key }) => form[key].trim() !== saved[key]);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      // The server replaces the whole set: send every box, null for "default".
      apply(await platformApi.setRateLimits(organizationId,
        Object.fromEntries(RATES.map(({ key }) => [key, limitValue(form[key])]))));
      toast.success('Request limits saved');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not save request limits'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card>
      <SectionHeader title="Request limits" className="mb-5"
        description="Shared by everyone in the organization. An empty box uses the service default." />
      {error ? (
        <Notice tone="error">{error}</Notice>
      ) : effective === null ? (
        <div className="space-y-3"><Skeleton className="h-10" /><Skeleton className="h-10" /></div>
      ) : (
        <form onSubmit={save} className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            {RATES.map(({ key, label, unit, min }) => (
              <Field key={key} label={`${label} ${unit}`}
                hint={`Now ${effective[key].toLocaleString()}${saved[key] ? '' : ' (default)'}`}
                error={limitInvalid(form[key], min) ? `A whole number, ${min} or more` : undefined}>
                <Input inputMode="numeric" value={form[key]} placeholder="Default" disabled={!canManage}
                  onChange={(e) => setForm((prev) => ({ ...prev, [key]: e.target.value }))} />
              </Field>
            ))}
          </div>
          {canManage && (
            <div className="flex justify-end gap-2">
              {changed && <Button variant="ghost" onClick={() => setForm(saved)} disabled={saving}>Discard</Button>}
              <Button type="submit" loading={saving} disabled={!changed || invalid}>Save</Button>
            </div>
          )}
        </form>
      )}
    </Card>
  );
}

/** Metered usage with every estimated cost, for platform staff. */
export function OrganizationConsumption({ organizationId }: { organizationId: string }) {
  const [period, setPeriod] = useState<Period>('30');
  const [consumption, setConsumption] = useState<Consumption | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    platformApi.organizationUsage(organizationId, Number(period))
      .then(setConsumption)
      .catch((err) => setError(errorMessage(err, 'Could not load usage')));
  }, [organizationId, period]);

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!consumption) return <Skeleton className="h-96" />;
  return <ConsumptionPanel consumption={consumption} period={period} onPeriodChange={setPeriod} />;
}
