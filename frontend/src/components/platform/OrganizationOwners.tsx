import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Crown, Mail, Search, X } from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';
import { errorMessage } from '../../services/api';
import platformApi, { type OwnerInvitation, type PlatformMember, type PlatformOrganizationDetail, type SentOwnerInvitation } from '../../services/platform';
import { ROLE_LABEL } from '../admin/roles';
import { Badge, Button, Card, EmptyState, Field, IconButton, Input, Modal, Notice, SectionHeader, Skeleton } from '../../ui';
import { toast } from '../../utils/toast';
import OwnerInviteNotice from './OwnerInviteNotice';

const OWNER = 'org_admin';
const name = (person: PlatformMember) => person.full_name || person.email;
const seen = (person: PlatformMember) =>
  person.last_login ? `last seen ${formatDistanceToNow(new Date(person.last_login), { addSuffix: true })}` : 'never signed in';

/** The people who own an organization; they alone approve support access and manage administrators. */
function Owners({ organization, canManage, onChanged }: { organization: PlatformOrganizationDetail; canManage: boolean; onChanged: () => void }) {
  const [removing, setRemoving] = useState<PlatformMember | null>(null);
  const [working, setWorking] = useState(false);
  const activeOwners = organization.owners.filter((owner) => owner.is_active).length;

  const remove = async (owner: PlatformMember) => {
    setWorking(true);
    try {
      await platformApi.removeOwner(organization.id, owner.id);
      toast.success(`${owner.email} is now an administrator`);
      setRemoving(null);
      onChanged();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not remove the owner'));
    } finally {
      setWorking(false);
    }
  };

  return (
    <Card>
      <SectionHeader title="Owners" className="mb-4"
        description="Owners manage administrators and decide whether Novera’s support may access the organization." />
      {organization.owners.length === 0 ? (
        <Notice tone="warning">This organization has no owner. Appoint a member or invite someone below.</Notice>
      ) : (
        <ul className="divide-y divide-border">
          {organization.owners.map((owner) => {
            const last = owner.is_active && activeOwners <= 1;
            return (
              <li key={owner.id} className="flex items-center gap-3 py-3">
                <Crown className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-ink">{name(owner)}</p>
                  <p className="truncate text-caption text-ink-muted">{owner.email} · {seen(owner)}</p>
                </div>
                {!owner.is_active && <Badge tone="error">Deactivated</Badge>}
                {canManage && (
                  <Button size="sm" variant="outline" onClick={() => setRemoving(owner)} disabled={last}
                    title={last ? 'Appoint another owner first' : undefined}>
                    Remove
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <Modal
        open={removing !== null}
        onClose={() => !working && setRemoving(null)}
        dismissible={!working}
        size="sm"
        title="Remove this owner?"
        description={removing ? `${removing.email} stays in the organization as an administrator. Another active owner remains.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRemoving(null)} disabled={working}>Cancel</Button>
            <Button variant="danger" loading={working} onClick={() => removing && remove(removing)}>Remove owner</Button>
          </>
        }
      />
    </Card>
  );
}

/** Promote an existing member to owner. */
function Appoint({ organizationId, onChanged }: { organizationId: string; onChanged: () => void }) {
  const [query, setQuery] = useState('');
  const [people, setPeople] = useState<PlatformMember[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [appointing, setAppointing] = useState<PlatformMember | null>(null);
  const [working, setWorking] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setError(null);
      platformApi.listMembers(organizationId, { search: query.trim(), limit: 8 })
        .then((page) => setPeople(page.items.filter((person) => person.role !== OWNER)))
        .catch((err) => setError(errorMessage(err, 'Could not load members')));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [organizationId, query]);

  const appoint = async (person: PlatformMember) => {
    setWorking(true);
    try {
      await platformApi.appointOwner(organizationId, person.id);
      toast.success(`${person.email} is now an owner`);
      setAppointing(null);
      setQuery('');
      onChanged();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not appoint the owner'));
    } finally {
      setWorking(false);
    }
  };

  return (
    <Card>
      <SectionHeader title="Appoint from members" className="mb-4" description="Only active members can become owners." />
      <div className="relative">
        <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" aria-hidden />
        <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name or email" aria-label="Search members" className="pl-11 pr-11" />
        {query && (
          <IconButton label="Clear search" size="sm" onClick={() => setQuery('')} className="absolute right-2 top-1/2 -translate-y-1/2">
            <X className="h-4 w-4" />
          </IconButton>
        )}
      </div>
      <div className="mt-3">
        {error ? (
          <Notice tone="error">{error}</Notice>
        ) : people === null ? (
          <div className="space-y-2"><Skeleton className="h-12" /><Skeleton className="h-12" /></div>
        ) : people.length === 0 ? (
          <p className="text-caption text-ink-muted">{query ? 'No matching members.' : 'No members besides the owners.'}</p>
        ) : (
          <ul className="divide-y divide-border">
            {people.map((person) => (
              <li key={person.id} className="flex items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-ink">{name(person)}</p>
                  <p className="truncate text-caption text-ink-muted">{person.email} · {ROLE_LABEL[person.role] ?? person.role}</p>
                </div>
                {person.is_active ? (
                  <Button size="sm" variant="outline" onClick={() => setAppointing(person)}>Make owner</Button>
                ) : (
                  <Badge tone="error">Deactivated</Badge>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <Modal
        open={appointing !== null}
        onClose={() => !working && setAppointing(null)}
        dismissible={!working}
        size="sm"
        title="Make this member an owner?"
        description={appointing ? `${appointing.email} can then manage administrators and approve support access. The organization’s audit log records this.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setAppointing(null)} disabled={working}>Cancel</Button>
            <Button loading={working} onClick={() => appointing && appoint(appointing)}>Make owner</Button>
          </>
        }
      />
    </Card>
  );
}

/** Invite someone from outside the organization to become its owner. */
function OwnerInvitations({ organizationId, canManage, onChanged }: { organizationId: string; canManage: boolean; onChanged: () => void }) {
  const [items, setItems] = useState<OwnerInvitation[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState('');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState<SentOwnerInvitation | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(() => {
    platformApi.listOwnerInvitations(organizationId)
      .then(setItems)
      .catch((err) => setError(errorMessage(err, 'Could not load owner invitations')));
  }, [organizationId]);
  useEffect(() => { load(); }, [load]);

  const invite = async (event: FormEvent) => {
    event.preventDefault();
    setSending(true);
    try {
      setSent(await platformApi.inviteOwner(organizationId, email.trim()));
      setEmail('');
      load();
      onChanged();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not send the invitation'));
    } finally {
      setSending(false);
    }
  };

  const revoke = async (invitation: OwnerInvitation) => {
    setBusyId(invitation.id);
    try {
      await platformApi.revokeOwnerInvitation(organizationId, invitation.id);
      toast.success('Invitation revoked');
      load();
      onChanged();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not revoke'));
    } finally {
      setBusyId(null);
    }
  };

  const pending = items?.filter((invitation) => invitation.status === 'pending') ?? null;

  return (
    <Card>
      <SectionHeader title="Owner invitations" className="mb-4" description="For a new organization, or when no current member should be the owner." />
      {canManage && (
        <form onSubmit={invite} className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-start">
          <Field label="Email" hideLabel>
            <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" placeholder="owner@company.com" />
          </Field>
          <Button type="submit" loading={sending} disabled={!email.trim()} leading={<Mail className="h-4 w-4" />}>Invite owner</Button>
        </form>
      )}
      {sent && <div className="mt-4"><OwnerInviteNotice invitation={sent} onDismiss={() => setSent(null)} /></div>}
      <div className="mt-4">
        {error ? (
          <Notice tone="error">{error}</Notice>
        ) : pending === null ? (
          <Skeleton className="h-12" />
        ) : pending.length === 0 ? (
          <EmptyState title="No pending owner invitations" className="py-6" />
        ) : (
          <ul className="divide-y divide-border">
            {pending.map((invitation) => (
              <li key={invitation.id} className="flex items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-ink">{invitation.email}</p>
                  <p className="truncate text-caption text-ink-muted">
                    Sent {formatDistanceToNow(new Date(invitation.created_at), { addSuffix: true })} · expires {formatDistanceToNow(new Date(invitation.expires_at), { addSuffix: true })}
                  </p>
                </div>
                {canManage && (
                  <Button size="sm" variant="outline" loading={busyId === invitation.id} onClick={() => revoke(invitation)}>Revoke</Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

export default function OrganizationOwners({ organization, canManage, onChanged }: {
  organization: PlatformOrganizationDetail;
  canManage: boolean;
  onChanged: () => void;
}) {
  return (
    <div className="space-y-6">
      <Owners organization={organization} canManage={canManage} onChanged={onChanged} />
      {canManage && <Appoint key={organization.owners.map((o) => o.id).join()} organizationId={organization.id} onChanged={onChanged} />}
      <OwnerInvitations organizationId={organization.id} canManage={canManage} onChanged={onChanged} />
    </div>
  );
}
