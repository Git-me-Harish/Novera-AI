import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Building2, Plus, Search, X } from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';
import { errorMessage } from '../../services/api';
import platformApi, { type OrganizationInput, type PlatformOrganization, type SentOwnerInvitation } from '../../services/platform';
import { useAuth } from '../../contexts/AuthContext';
import { formatBytes } from '../../components/admin/QuotaMeter';
import OwnerInviteNotice from '../../components/platform/OwnerInviteNotice';
import { limitInvalid, limitValue } from '../../components/platform/limits';
import { Badge, Button, EmptyState, Field, FilterChips, IconButton, Input, Modal, Notice, PageHeader, Pagination, Skeleton, Textarea } from '../../ui';
import { toast } from '../../utils/toast';

const PAGE_SIZE = 20;
type StatusFilter = '' | 'active' | 'suspended';

function CreateOrganizationModal({ onClose, onCreated }: {
  onClose: () => void;
  onCreated: (organization: PlatformOrganization, invitation?: SentOwnerInvitation) => void;
}) {
  const [displayName, setDisplayName] = useState('');
  const [name, setName] = useState('');
  const [nameTouched, setNameTouched] = useState(false);
  const [description, setDescription] = useState('');
  const [ownerEmail, setOwnerEmail] = useState('');
  const [limits, setLimits] = useState({ max_users: '', max_documents: '', max_storage_gb: '' });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The short name follows the display name until it is edited by hand.
  const suggested = displayName.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  const shortName = nameTouched ? name : suggested;
  const badLimit = Object.values(limits).some(limitInvalid);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const input: OrganizationInput = {
      name: shortName,
      display_name: displayName.trim(),
      description: description.trim() || null,
      max_users: limitValue(limits.max_users),
      max_documents: limitValue(limits.max_documents),
      max_storage_gb: limitValue(limits.max_storage_gb),
      ...(ownerEmail.trim() ? { owner_email: ownerEmail.trim() } : {}),
    };
    try {
      const result = await platformApi.createOrganization(input);
      onCreated(result.organization, result.owner_invitation);
    } catch (err) {
      setError(errorMessage(err, 'Could not create the organization'));
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={() => !saving && onClose()}
      dismissible={!saving}
      size="lg"
      title="New organization"
      description="It starts empty and active. Its owner then invites everyone else."
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button type="submit" form="create-organization" loading={saving}
            disabled={displayName.trim().length < 2 || shortName.length < 2 || badLimit}>
            Create
          </Button>
        </>
      }
    >
      <form id="create-organization" onSubmit={submit} className="space-y-5">
        {error && <Notice tone="error">{error}</Notice>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Display name">
            <Input required value={displayName} onChange={(e) => setDisplayName(e.target.value)} autoFocus placeholder="Acme Corporation" />
          </Field>
          <Field label="Short name" hint="Lowercase letters, digits and dashes. It cannot be changed later.">
            <Input required value={shortName} onChange={(e) => { setNameTouched(true); setName(e.target.value); }} placeholder="acme" className="font-mono" />
          </Field>
        </div>
        <Field label="Description" optional>
          <Textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Owner's email" optional hint="They receive an invitation to become the owner. You can also invite one later.">
          <Input type="email" value={ownerEmail} onChange={(e) => setOwnerEmail(e.target.value)} autoComplete="off" placeholder="owner@company.com" />
        </Field>
        <fieldset>
          <legend className="text-caption font-medium text-ink">Plan limits</legend>
          <p className="mt-1 text-caption text-ink-muted">Leave a box empty for no limit.</p>
          <div className="mt-3 grid gap-4 sm:grid-cols-3">
            {([['max_users', 'Members'], ['max_documents', 'Documents'], ['max_storage_gb', 'Storage (GB)']] as const).map(([key, label]) => (
              <Field key={key} label={label} error={limitInvalid(limits[key]) ? 'A whole number, 1 or more' : undefined}>
                <Input inputMode="numeric" value={limits[key]} onChange={(e) => setLimits((prev) => ({ ...prev, [key]: e.target.value }))} placeholder="No limit" />
              </Field>
            ))}
          </div>
        </fieldset>
      </form>
    </Modal>
  );
}

export default function OrganizationsPage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = (['active', 'suspended'].includes(params.get('status') ?? '') ? params.get('status') : '') as StatusFilter;
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [items, setItems] = useState<PlatformOrganization[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [invitation, setInvitation] = useState<SentOwnerInvitation | null>(null);

  // Search after a short pause in typing.
  useEffect(() => {
    const timer = window.setTimeout(() => { setSearch(query.trim()); setPage(1); }, 300);
    return () => window.clearTimeout(timer);
  }, [query]);

  const load = useCallback(() => {
    setError(null);
    setItems(null);
    platformApi.listOrganizations({ search, status: status || undefined, skip: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
      .then((result) => { setItems(result.items); setTotal(result.total); })
      .catch((err) => setError(errorMessage(err, 'Could not load organizations')));
  }, [search, status, page]);
  useEffect(() => { load(); }, [load]);

  const setStatus = (value: StatusFilter) => {
    setPage(1);
    setParams(value ? { status: value } : {}, { replace: true });
  };

  const created = (organization: PlatformOrganization, sent?: SentOwnerInvitation) => {
    setCreating(false);
    toast.success(`${organization.display_name} created`);
    if (sent && !sent.email_sent) {
      // The link is shown only once: keep it on this page until dismissed.
      setInvitation(sent);
      load();
    } else {
      navigate(`/platform/organizations/${organization.id}`);
    }
  };

  const filtered = Boolean(search || status);

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Platform"
        title="Organizations"
        description="Each organization is a separate customer: its own members, documents, models and branding."
        actions={can('platform.tenants.manage') && (
          <Button leading={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>New organization</Button>
        )}
      />

      {invitation && <div className="mt-6"><OwnerInviteNotice invitation={invitation} onDismiss={() => setInvitation(null)} /></div>}

      <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative sm:max-w-sm sm:flex-1">
          <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" aria-hidden />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by name" aria-label="Search organizations" className="pl-11 pr-11" />
          {query && (
            <IconButton label="Clear search" size="sm" onClick={() => setQuery('')} className="absolute right-2 top-1/2 -translate-y-1/2">
              <X className="h-4 w-4" />
            </IconButton>
          )}
        </div>
        <FilterChips
          label="Status"
          value={status}
          onChange={setStatus}
          items={[{ id: '', label: 'All' }, { id: 'active', label: 'Active' }, { id: 'suspended', label: 'Suspended' }]}
        />
      </div>

      <div className="mt-4">
        {error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : items === null ? (
          <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16" />)}</div>
        ) : items.length === 0 ? (
          <EmptyState icon={<Building2 className="h-8 w-8" />} title={filtered ? 'No matching organizations' : 'No organizations yet'}>
            {filtered ? 'Try another search or filter.' : 'Create the first organization to get started.'}
          </EmptyState>
        ) : (
          <>
            <ul className="divide-y divide-border rounded-md border border-border bg-canvas">
              {items.map((org) => (
                <li key={org.id}>
                  <Link to={`/platform/organizations/${org.id}`} className="flex items-center gap-4 px-4 py-3 text-ink hover:bg-surface hover:no-underline">
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{org.display_name}</span>
                      <span className="block truncate text-caption text-ink-muted">
                        <span className="font-mono">{org.name}</span>
                        {org.created_at && <> · created {formatDistanceToNow(new Date(org.created_at), { addSuffix: true })}</>}
                      </span>
                    </span>
                    <span className="hidden text-right text-caption tabular-nums text-ink-muted md:block">
                      {org.counts.active_members} member{org.counts.active_members === 1 ? '' : 's'} · {org.counts.documents} document{org.counts.documents === 1 ? '' : 's'} · {formatBytes(org.counts.storage_bytes)}
                    </span>
                    <span className="flex shrink-0 gap-1.5">
                      {org.counts.owners === 0 && <Badge tone="warning">No owner</Badge>}
                      {org.status === 'suspended' ? <Badge tone="error">Suspended</Badge> : <Badge tone="success">Active</Badge>}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            <Pagination className="mt-4" page={page} pageSize={PAGE_SIZE} total={total} onChange={setPage} label="Organization pages" />
          </>
        )}
      </div>

      {creating && <CreateOrganizationModal onClose={() => setCreating(false)} onCreated={created} />}
    </div>
  );
}
