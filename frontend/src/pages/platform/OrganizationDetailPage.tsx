import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Building2, PauseCircle, PlayCircle, Trash2 } from 'lucide-react';
import { format } from 'date-fns';
import { errorMessage } from '../../services/api';
import platformApi, { type PlatformOrganizationDetail } from '../../services/platform';
import { useAuth } from '../../contexts/AuthContext';
import AuditTrail, { type AuditCategory, type AuditLoader } from '../../components/audit/AuditTrail';
import OrganizationOwners from '../../components/platform/OrganizationOwners';
import OrganizationSupport from '../../components/platform/OrganizationSupport';
import { DetailsPanel, OrganizationConsumption, RateLimitsPanel, UsagePanel } from '../../components/platform/OrganizationSettings';
import { Badge, Button, EmptyState, Field, Input, Modal, Notice, PageHeader, Skeleton, Tabs, Textarea } from '../../ui';
import { toast } from '../../utils/toast';

type View = 'overview' | 'consumption' | 'owners' | 'support' | 'activity';

const ACTIVITY: AuditCategory[] = [
  { value: '', label: 'All activity' },
  { value: 'organization.', label: 'Organization' },
  { value: 'invitation.', label: 'Invitations' },
  { value: 'support.', label: 'Support access' },
];

export default function OrganizationDetailPage() {
  const { organizationId = '' } = useParams();
  const { can } = useAuth();
  const navigate = useNavigate();
  const canManage = can('platform.tenants.manage');
  const canAudit = can('platform.audit.read');

  const [organization, setOrganization] = useState<PlatformOrganizationDetail | null>(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<{ message: string; missing: boolean } | null>(null);
  const [view, setView] = useState<View>('overview');
  const [dialog, setDialog] = useState<'suspend' | 'reactivate' | 'delete' | null>(null);
  const [reason, setReason] = useState('');
  const [confirmName, setConfirmName] = useState('');
  const [working, setWorking] = useState(false);

  const load = useCallback(() => {
    platformApi.getOrganization(organizationId)
      .then((org) => { setOrganization(org); setVersion((v) => v + 1); setError(null); })
      .catch((err) => setError({
        message: errorMessage(err, 'Could not load the organization'),
        missing: (err as { response?: { status?: number } })?.response?.status === 404,
      }));
  }, [organizationId]);
  useEffect(() => { load(); }, [load]);

  // The platform log, narrowed to events about this organization.
  const loadActivity = useCallback<AuditLoader>(
    (query) => platformApi.auditLog({ ...query, organization_id: organizationId }),
    [organizationId],
  );

  const resetDialog = () => {
    setDialog(null);
    setReason('');
    setConfirmName('');
  };
  const closeDialog = () => { if (!working) resetDialog(); };

  const act = async () => {
    if (!organization || !dialog) return;
    setWorking(true);
    try {
      if (dialog === 'delete') {
        await platformApi.deleteOrganization(organization.id, confirmName);
        toast.success(`${organization.display_name} was deleted`);
        navigate('/platform/organizations', { replace: true });
        return;
      }
      if (dialog === 'suspend') await platformApi.suspendOrganization(organization.id, reason.trim());
      else await platformApi.reactivateOrganization(organization.id);
      toast.success(dialog === 'suspend' ? 'Organization suspended' : 'Organization reactivated');
      setWorking(false);
      resetDialog();
      load();
    } catch (err) {
      toast.error(errorMessage(err, 'That did not work'));
      setWorking(false);
    }
  };

  const shell = (body: JSX.Element) => (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <Link to="/platform/organizations" className="inline-flex items-center gap-1 text-caption text-ink-muted hover:text-ink">
        <ArrowLeft className="h-4 w-4" aria-hidden /> Organizations
      </Link>
      {body}
    </div>
  );

  if (error && !organization) {
    return shell(error.missing ? (
      <EmptyState className="mt-8" icon={<Building2 className="h-8 w-8" />} title="Organization not found">
        It may have been deleted.
      </EmptyState>
    ) : (
      <Notice className="mt-8" tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error.message}</Notice>
    ));
  }
  if (!organization) {
    return shell(<div className="mt-8 space-y-4"><Skeleton className="h-16" /><Skeleton className="h-64" /></div>);
  }

  const suspended = organization.status === 'suspended';
  const tabs = [
    { id: 'overview' as const, label: 'Overview' },
    { id: 'consumption' as const, label: 'Consumption' },
    { id: 'owners' as const, label: 'Owners', count: organization.owners.length },
    { id: 'support' as const, label: 'Support' },
    ...(canAudit ? [{ id: 'activity' as const, label: 'Activity' }] : []),
  ];

  return shell(
    <>
      <PageHeader
        className="mt-4"
        eyebrow={<span className="font-mono normal-case">{organization.name}</span>}
        title={organization.display_name}
        description={organization.description ?? undefined}
        actions={canManage && (
          <div className="flex flex-wrap gap-2">
            {suspended ? (
              <Button variant="outline" leading={<PlayCircle className="h-4 w-4" />} onClick={() => setDialog('reactivate')}>Reactivate</Button>
            ) : (
              <Button variant="outline" leading={<PauseCircle className="h-4 w-4" />} onClick={() => setDialog('suspend')}>Suspend</Button>
            )}
            <Button variant="danger" leading={<Trash2 className="h-4 w-4" />} onClick={() => setDialog('delete')}>Delete</Button>
          </div>
        )}
      />

      <div className="mt-4 flex flex-wrap items-center gap-2 text-caption text-ink-muted">
        {suspended ? <Badge tone="error">Suspended</Badge> : <Badge tone="success">Active</Badge>}
        {organization.counts.owners === 0 && <Badge tone="warning">No owner</Badge>}
        {organization.created_at && <span>Created {format(new Date(organization.created_at), 'd MMM yyyy')}</span>}
      </div>

      {suspended && (
        <Notice className="mt-6" tone="error" title="Suspended">
          Members cannot sign in or ask questions.
          {organization.suspended_reason && <> Reason: {organization.suspended_reason}</>}
          {organization.suspended_at && <> · since {format(new Date(organization.suspended_at), 'd MMM yyyy, HH:mm')}</>}
        </Notice>
      )}

      <Tabs className="mt-8" label="Organization sections" value={view} onChange={setView} items={tabs} />

      <div className="mt-6">
        {view === 'overview' && (
          <div className="grid gap-6 lg:grid-cols-2">
            <UsagePanel organization={organization} />
            <DetailsPanel key={version} organization={organization} canManage={canManage} onSaved={load} />
            <div className="lg:col-span-2">
              <RateLimitsPanel organizationId={organization.id} canManage={canManage} />
            </div>
          </div>
        )}
        {view === 'consumption' && <OrganizationConsumption organizationId={organization.id} />}
        {view === 'owners' && <OrganizationOwners organization={organization} canManage={canManage} onChanged={load} />}
        {view === 'support' && <OrganizationSupport organization={organization} />}
        {view === 'activity' && canAudit && (
          <AuditTrail
            load={loadActivity}
            categories={ACTIVITY}
            emptyHint="Changes Novera’s staff make to this organization appear here."
          />
        )}
      </div>

      <Modal
        open={dialog === 'suspend' || dialog === 'reactivate'}
        onClose={closeDialog}
        dismissible={!working}
        size="sm"
        title={dialog === 'suspend' ? `Suspend ${organization.display_name}?` : `Reactivate ${organization.display_name}?`}
        description={dialog === 'suspend'
          ? 'Everyone is signed out and nobody can sign in or ask questions until it is reactivated. Nothing is deleted. The organization’s audit log records the reason.'
          : 'Members can sign in and ask questions again.'}
        footer={
          <>
            <Button variant="ghost" onClick={closeDialog} disabled={working}>Cancel</Button>
            {dialog === 'suspend' ? (
              <Button variant="danger" loading={working} disabled={reason.trim().length < 3} onClick={act}>Suspend</Button>
            ) : (
              <Button loading={working} onClick={act}>Reactivate</Button>
            )}
          </>
        }
      >
        {dialog === 'suspend' && (
          <Field label="Reason" hint="At least 3 characters.">
            <Textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
          </Field>
        )}
      </Modal>

      <Modal
        open={dialog === 'delete'}
        onClose={closeDialog}
        dismissible={!working}
        size="sm"
        title={`Delete ${organization.display_name}?`}
        description="Every member, document, conversation and setting is removed for good. This cannot be undone."
        footer={
          <>
            <Button variant="ghost" onClick={closeDialog} disabled={working}>Cancel</Button>
            <Button variant="danger" loading={working} disabled={confirmName !== organization.name} onClick={act}>Delete permanently</Button>
          </>
        }
      >
        <Field label={<>Type <span className="font-mono">{organization.name}</span> to confirm</>}>
          <Input value={confirmName} onChange={(e) => setConfirmName(e.target.value)} autoComplete="off" className="font-mono" autoFocus />
        </Field>
      </Modal>
    </>,
  );
}
