import type { ReactNode } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { Building2, ShieldAlert } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { PLATFORM_PROFILE, platformHome } from './platform/PlatformLayout';
import { EmptyState, PageLoader } from '../ui';
import OrganizationUnavailable from './OrganizationUnavailable';

// Pages a support session has no access to: its home is the organization's administration.
const SUPPORT_ELSEWHERE = /^\/(?:$|chat|conversations|profile)/;

function Refusal({ icon, title, back, backLabel, children }: {
  icon: ReactNode; title: string; back: string; backLabel: string; children: ReactNode;
}) {
  return (
    <div className="mx-auto w-full max-w-xl px-4 py-section">
      <EmptyState icon={icon} title={title} action={<Link to={back} className="text-button text-ink underline">{backLabel}</Link>}>
        {children}
      </EmptyState>
    </div>
  );
}

/**
 * Signed-in pages. The organization workspace (default) and the platform
 * console are separate areas: Novera's staff hold no access inside any
 * organization, so they are sent to the console; organization accounts are
 * refused there. A member of staff in a support session works inside one
 * organization's administration only (never chat, conversations or the
 * console) until they end the session. The server enforces all of it; this
 * only avoids dead ends.
 */
export default function ProtectedRoute({ children, adminOnly = false, area = 'workspace' }: {
  children: ReactNode;
  adminOnly?: boolean;
  area?: 'workspace' | 'platform';
}) {
  const { user, isAuthenticated, isAdmin, isPlatform, isSupport, can, loading } = useAuth();
  const location = useLocation();

  if (loading) return <PageLoader />;
  if (!isAuthenticated) return <Navigate to="/login" state={{ from: location }} replace />;

  if (isSupport && (area === 'platform' || SUPPORT_ELSEWHERE.test(location.pathname))) {
    return <Navigate to="/admin" replace />;
  }

  if (area === 'platform') {
    if (!isPlatform) {
      return (
        <Refusal icon={<ShieldAlert className="h-6 w-6" />} title="Novera staff only" back="/chat" backLabel="Back to chat">
          The platform console is where Novera&apos;s staff run the service. It is not part of your organization.
        </Refusal>
      );
    }
    return <>{children}</>;
  }

  if (isPlatform) {
    return <Navigate to={location.pathname === '/profile' ? PLATFORM_PROFILE : platformHome(can)} replace />;
  }
  // The organization the session acts in can no longer be used: nothing of
  // the workspace renders (its pages would only be refused).
  if (user?.organization_problem && !isSupport) {
    return <OrganizationUnavailable />;
  }
  if (adminOnly && !isAdmin) {
    return (
      <Refusal icon={<ShieldAlert className="h-6 w-6" />} title="Administrators only" back="/chat" backLabel="Back to chat">
        This page is available to your organization&apos;s administrators.
      </Refusal>
    );
  }
  return <>{children}</>;
}

/** A console page that needs one platform permission; staff without it are told so. */
export function PlatformPermission({ permission, children }: { permission: string; children: ReactNode }) {
  const { can } = useAuth();
  if (can(permission)) return <>{children}</>;
  return (
    <Refusal icon={<Building2 className="h-6 w-6" />} title="Not part of your role" back={platformHome(can)} backLabel="Back to the console">
      Your platform roles do not include this page. A platform owner can change your roles.
    </Refusal>
  );
}
