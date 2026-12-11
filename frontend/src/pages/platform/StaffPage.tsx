import { useCallback, useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';
import { errorMessage } from '../../services/api';
import platformApi, { PLATFORM_ROLES, PLATFORM_ROLE_HINT, PLATFORM_ROLE_LABEL, type PlatformRole, type StaffMember } from '../../services/platform';
import { useAuth } from '../../contexts/AuthContext';
import { Badge, Button, Card, Checkbox, EmptyState, Modal, Notice, PageHeader, Skeleton } from '../../ui';
import { toast } from '../../utils/toast';

const sameRoles = (a: PlatformRole[], b: PlatformRole[]) => a.length === b.length && a.every((role) => b.includes(role));

function StaffCard({ person, self, onChanged, onDeactivate }: {
  person: StaffMember;
  self: boolean;
  onChanged: (updated: StaffMember) => void;
  onDeactivate: (person: StaffMember) => void;
}) {
  const [roles, setRoles] = useState<PlatformRole[]>(person.roles);
  const [saving, setSaving] = useState(false);
  const changed = !sameRoles(roles, person.roles);

  const toggle = (role: PlatformRole, on: boolean) =>
    setRoles((prev) => (on ? PLATFORM_ROLES.filter((r) => r === role || prev.includes(r)) : prev.filter((r) => r !== role)));

  const save = async () => {
    setSaving(true);
    try {
      const updated = await platformApi.setStaffRoles(person.id, roles);
      toast.success(`Roles updated for ${person.email}`);
      onChanged(updated);
    } catch (err) {
      toast.error(errorMessage(err, 'Could not change roles'));
    } finally {
      setSaving(false);
    }
  };

  const reactivate = async () => {
    setSaving(true);
    try {
      onChanged(await platformApi.setStaffActive(person.id, true));
      toast.success(`${person.email} can sign in again`);
    } catch (err) {
      toast.error(errorMessage(err, 'Could not reactivate'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-ink">
            {person.full_name || person.username}
            {self && <span className="font-normal text-ink-muted"> (you)</span>}
          </p>
          <p className="truncate text-caption text-ink-muted">
            {person.email} · {person.last_login ? `last seen ${formatDistanceToNow(new Date(person.last_login), { addSuffix: true })}` : 'never signed in'}
          </p>
        </div>
        {!person.is_active && <Badge tone="error">Deactivated</Badge>}
        {person.roles.length === 0 && person.is_active && <Badge tone="warning">No roles</Badge>}
      </div>

      <fieldset className="mt-5" disabled={self || saving}>
        <legend className="sr-only">Platform roles for {person.email}</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          {PLATFORM_ROLES.map((role) => (
            <Checkbox
              key={role}
              label={PLATFORM_ROLE_LABEL[role]}
              description={PLATFORM_ROLE_HINT[role]}
              checked={roles.includes(role)}
              onChange={(e) => toggle(role, e.target.checked)}
            />
          ))}
        </div>
      </fieldset>

      {self ? (
        <p className="mt-4 text-caption text-ink-muted">Another platform owner changes your roles; nobody can change their own.</p>
      ) : (
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          {person.is_active ? (
            <Button variant="ghost" onClick={() => onDeactivate(person)} disabled={saving}>Deactivate</Button>
          ) : (
            <Button variant="outline" onClick={reactivate} loading={saving}>Reactivate</Button>
          )}
          {changed && <Button variant="ghost" onClick={() => setRoles(person.roles)} disabled={saving}>Discard</Button>}
          <Button onClick={save} loading={saving} disabled={!changed}>Save roles</Button>
        </div>
      )}
    </Card>
  );
}

/**
 * Novera's staff and what each may do. Accounts are created on the server's
 * command line (scripts/create_platform_account.py); this page manages roles
 * and access. The server keeps at least one active platform owner.
 */
export default function StaffPage() {
  const { user } = useAuth();
  const [staff, setStaff] = useState<StaffMember[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deactivating, setDeactivating] = useState<StaffMember | null>(null);
  const [working, setWorking] = useState(false);

  const load = useCallback(() => {
    setError(null);
    platformApi.listStaff().then(setStaff).catch((err) => setError(errorMessage(err, 'Could not load staff')));
  }, []);
  useEffect(() => { load(); }, [load]);

  const replace = (updated: StaffMember) =>
    setStaff((prev) => prev?.map((person) => (person.id === updated.id ? updated : person)) ?? prev);

  const deactivate = async (person: StaffMember) => {
    setWorking(true);
    try {
      replace(await platformApi.setStaffActive(person.id, false));
      toast.success(`${person.email} was deactivated`);
      setDeactivating(null);
    } catch (err) {
      toast.error(errorMessage(err, 'Could not deactivate'));
    } finally {
      setWorking(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Platform"
        title="Staff & roles"
        description="Who runs this Novera service and what each person may do. No platform role opens an organization’s documents, conversations or people. New staff accounts are created on the server’s command line."
      />

      <div className="mt-8">
        {error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : staff === null ? (
          <div className="space-y-4">{[0, 1].map((i) => <Skeleton key={i} className="h-48" />)}</div>
        ) : staff.length === 0 ? (
          <EmptyState icon={<ShieldCheck className="h-8 w-8" />} title="No staff accounts" />
        ) : (
          <div className="space-y-4">
            {staff.map((person) => (
              <StaffCard
                key={`${person.id}:${person.roles.join()}:${person.is_active}`}
                person={person}
                self={person.id === user?.id}
                onChanged={replace}
                onDeactivate={setDeactivating}
              />
            ))}
          </div>
        )}
      </div>

      <Modal
        open={deactivating !== null}
        onClose={() => !working && setDeactivating(null)}
        dismissible={!working}
        size="sm"
        title="Deactivate this staff account?"
        description={deactivating ? `${deactivating.email} is signed out everywhere and cannot sign in until reactivated. Their roles stay as they are.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeactivating(null)} disabled={working}>Cancel</Button>
            <Button variant="danger" loading={working} onClick={() => deactivating && deactivate(deactivating)}>Deactivate</Button>
          </>
        }
      />
    </div>
  );
}
