import type { ReactNode } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { EmptyState, PageLoader } from '../ui';

export default function ProtectedRoute({ children, adminOnly = false }: { children: ReactNode; adminOnly?: boolean }) {
  const { isAuthenticated, isAdmin, loading } = useAuth();
  const location = useLocation();

  if (loading) return <PageLoader />;
  if (!isAuthenticated) return <Navigate to="/login" state={{ from: location }} replace />;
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
