import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { LifeBuoy, ShieldAlert } from 'lucide-react';
import { format } from 'date-fns';
import { useAuth } from '../../contexts/AuthContext';
import supportAccessApi, { SUPPORT_LEVEL_LABEL, type SupportGrant } from '../../services/support';
import { Button } from '../../ui';

const until = (iso: string) => format(new Date(iso), 'd MMM, HH:mm');

/**
 * Says whenever Novera's support is inside the organization.
 *
 * In a support session, the staff member sees where they are, at which
 * level, until when, and how to leave. Administrators of the organization
 * see that support access is active (owners can manage it), so nobody finds
 * Novera inside unannounced.
 */
export default function SupportBanner() {
  const { user, isSupport, can, endSupport } = useAuth();
  const { pathname } = useLocation();
  const [active, setActive] = useState<SupportGrant[]>([]);
  const [leaving, setLeaving] = useState(false);
  const watches = !isSupport && can('audit.read');

  useEffect(() => {
    if (!watches) return;
    let cancelled = false;
    const load = () => supportAccessApi.active()
      .then((items) => { if (!cancelled) setActive(items); })
      .catch(() => undefined);
    load();
    const timer = window.setInterval(load, 60_000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [watches, pathname]);

  if (isSupport && user?.support) {
    const s = user.support;
    const leave = () => {
      setLeaving(true);
      endSupport();
    };
    return (
      <div role="status" className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 bg-band px-4 py-2.5 text-caption text-band-on sm:px-6">
        {s.break_glass ? <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden /> : <LifeBuoy className="h-4 w-4 shrink-0" aria-hidden />}
        <p className="min-w-0 flex-1">
          <span className="font-medium">{s.break_glass ? 'Emergency access' : 'Support session'} · {s.organization_name}</span>
          {' · '}{SUPPORT_LEVEL_LABEL[s.level]} access until {until(s.expires_at)}
          {s.level === 'view' && ' · changes are refused'}
          {' · '}everything you do is in the organization’s audit log
        </p>
        <Button size="sm" variant="outline" className="border-band-on/80 text-band-on hover:bg-band-on/10" loading={leaving} onClick={leave}>
          End session
        </Button>
      </div>
    );
  }

  if (!watches || active.length === 0) return null;
  const emergency = active.some((g) => g.break_glass);
  return (
    <div role="status" className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 bg-warning-wash px-4 py-2.5 text-caption text-ink sm:px-6">
      <ShieldAlert className="h-4 w-4 shrink-0 text-warning" aria-hidden />
      <p className="min-w-0 flex-1">
        <span className="font-medium">{emergency ? 'Novera has emergency access' : 'Novera support has access'}</span>
        {' · '}
        {active.map((g) => `${g.requested_by_email} (${SUPPORT_LEVEL_LABEL[g.level ?? 'view']}, until ${until(g.expires_at!)})`).join(', ')}
      </p>
      {can('support.approve') && (
        <Link to="/admin/support" className="font-medium text-ink underline">Manage</Link>
      )}
    </div>
  );
}
