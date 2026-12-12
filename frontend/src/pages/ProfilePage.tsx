import { useState, type FormEvent, type ReactNode } from 'react';
import { KeyRound, Monitor, Moon, Sun } from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';
import { useAuth } from '../contexts/AuthContext';
import { useAppearance, type ModePreference } from '../contexts/AppearanceContext';
import api, { errorMessage } from '../services/api';
import ChangePasswordModal from '../components/profile/ChangePasswordModal';
import { PLATFORM_ROLE_LABEL, type PlatformRole } from '../services/platform';
import { Avatar, Badge, Button, Field, Input, Notice, PageHeader, Segmented } from '../ui';
import { toast } from '../utils/toast';

const ROLE_LABEL: Record<string, string> = {
  platform: 'Novera staff',
  org_admin: 'Organization owner',
  admin: 'Administrator',
  user: 'Member',
};

const MODES: { id: ModePreference; label: ReactNode }[] = [
  { id: 'light', label: <><Sun className="h-4 w-4" aria-hidden /> Light</> },
  { id: 'dark', label: <><Moon className="h-4 w-4" aria-hidden /> Dark</> },
  { id: 'system', label: <><Monitor className="h-4 w-4" aria-hidden /> Device</> },
];

/** A settings row: what it is on the left, the controls on the right (stacked on phones). */
function Row({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="grid gap-4 border-t border-border py-8 lg:grid-cols-[16rem_minmax(0,1fr)] lg:gap-10" aria-label={title}>
      <div>
        <h2 className="font-display text-heading-sm text-ink">{title}</h2>
        {description && <p className="mt-1 text-caption text-ink-muted text-pretty">{description}</p>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

export default function ProfilePage() {
  const { user, updateProfile } = useAuth();
  const { preference, setPreference, darkAvailable } = useAppearance();
  const [fullName, setFullName] = useState(user?.full_name ?? '');
  const [saving, setSaving] = useState(false);
  const [changingPassword, setChangingPassword] = useState(false);
  const [resending, setResending] = useState(false);
  const [resent, setResent] = useState(false);

  if (!user) return null;
  const display = user.full_name || user.username;
  const nameChanged = fullName.trim() !== (user.full_name ?? '');

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!nameChanged) return;
    setSaving(true);
    try {
      await updateProfile({ full_name: fullName.trim() });
      toast.success('Profile saved');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not save your profile'));
    } finally {
      setSaving(false);
    }
  };

  const resend = async () => {
    setResending(true);
    try {
      await api.resendVerificationEmail();
      setResent(true);
    } catch (err) {
      toast.error(errorMessage(err, 'Could not send the email'));
    } finally {
      setResending(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader eyebrow="Account" title="Profile" description="Your details, sign-in and appearance." />

      <div className="mt-10 flex flex-col gap-5 rounded-lg bg-surface p-5 sm:flex-row sm:items-center sm:p-8">
        <Avatar name={display} src={user.avatar_url} size="lg" />
        <div className="min-w-0 flex-1">
          <p className="truncate font-display text-heading-md text-ink">{display}</p>
          <p className="truncate text-caption text-ink-muted">{user.email}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {user.role && (
            <Badge tone="outline">
              {ROLE_LABEL[user.role] ?? user.role}
              {user.organization && ` · ${user.organization.display_name || user.organization.name}`}
            </Badge>
          )}
          {(user.platform_roles ?? []).map((role) => (
            <Badge key={role} tone="info">{PLATFORM_ROLE_LABEL[role as PlatformRole] ?? role}</Badge>
          ))}
          {user.is_verified ? <Badge tone="success">Email verified</Badge> : <Badge tone="warning">Email not verified</Badge>}
        </div>
      </div>

      {!user.is_verified && (
        <Notice
          className="mt-6"
          tone="warning"
          action={!resent && <Button size="sm" variant="outline" loading={resending} onClick={resend}>Send verification email</Button>}
        >
          {resent
            ? `A verification link is on its way to ${user.email}.`
            : 'Verify your email address to change your password and receive account notices.'}
        </Notice>
      )}

      <div className="mt-10">
        <Row title="Details" description="How you appear to others in your organization.">
          <form onSubmit={save} className="max-w-xl space-y-5">
            <Field label="Full name">
              <Input value={fullName} onChange={(e) => setFullName(e.target.value)} maxLength={255} autoComplete="name" />
            </Field>
            <Field label="Username" hint="Usernames cannot be changed.">
              <Input value={user.username} disabled readOnly />
            </Field>
            <Button type="submit" loading={saving} disabled={!nameChanged}>Save changes</Button>
          </form>
        </Row>

        <Row title="Password" description="Use a password you do not use anywhere else.">
          <div className="flex max-w-xl flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-caption text-ink-muted">
              Member since {user.created_at ? formatDistanceToNow(new Date(user.created_at), { addSuffix: true }) : '—'}
            </p>
            <Button
              variant="outline"
              leading={<KeyRound className="h-4 w-4" />}
              onClick={() => setChangingPassword(true)}
              disabled={!user.is_verified}
              title={user.is_verified ? undefined : 'Verify your email first'}
            >
              Change password
            </Button>
          </div>
        </Row>

        {darkAvailable && (
          <Row title="Appearance" description="Saved on this device.">
            <Segmented label="Appearance" value={preference} onChange={setPreference} items={MODES} />
          </Row>
        )}
      </div>

      {changingPassword && <ChangePasswordModal onClose={() => setChangingPassword(false)} />}
    </div>
  );
}
