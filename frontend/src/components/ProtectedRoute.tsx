import type { ReactNode } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { Building2, ShieldAlert } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { EmptyState, PageLoader } from '../ui';

export default function ProtectedRoute({ children, adminOnly = false }: { children: ReactNode; adminOnly?: boolean }) {
  const { isAuthenticated, isAdmin, loading, user } = useAuth();
  const location = useLocation();

  if (loading) return <PageLoader />;
  if (!isAuthenticated) return <Navigate to="/login" state={{ from: location }} replace />;
  // Platform accounts run Novera itself and hold no access inside any organization.
  if (user?.role === 'super_admin' && location.pathname !== '/profile') {
    return (
      <div className="mx-auto w-full max-w-xl px-4 py-section">
        <EmptyState
          icon={<Building2 className="h-6 w-6" />}
          title="Platform account"
          action={<Link to="/profile" className="text-button text-ink underline">Your profile</Link>}
        >
          This account manages organizations and has no access to any organization&apos;s documents,
          conversations or people. Use an organization account to work inside one.
        </EmptyState>
      </div>
    );
  }
  if (adminOnly && !isAdmin) {
    return (
      <div className="mx-auto w-full max-w-xl px-4 py-section">
        <EmptyState
          icon={<ShieldAlert className="h-6 w-6" />}
          title="Administrators only"
          action={<Link to="/chat" className="text-button text-ink underline">Back to chat</Link>}
        >
          This page is available to your organization&apos;s administrators.
        </EmptyState>
      </div>
    );
  }
  return <>{children}</>;
}
