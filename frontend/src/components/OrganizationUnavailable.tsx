import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Building2 } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { errorMessage } from '../services/api';
import { Button, EmptyState, Notice } from '../ui';

/**
 * The organization this session acts in can no longer be used: the person's
 * membership was deactivated or ended, or the organization is suspended. The
 * account itself is fine, so offer their other organizations, or sign out.
 */
export default function OrganizationUnavailable() {
  const { user, switchOrganization, logout } = useAuth();
  const navigate = useNavigate();
  const [switching, setSwitching] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const others = user?.organizations ?? [];

  const go = async (organizationId: string) => {
    setError(null);
    setSwitching(organizationId);
    try {
      await switchOrganization(organizationId);
    } catch (err) {
      setError(errorMessage(err, 'Could not switch organization'));
      setSwitching(null);
    }
  };

  return (
    <div className="mx-auto w-full max-w-xl px-4 py-section">
      <EmptyState
        icon={<Building2 className="h-6 w-6" />}
        title="This organization is not available"
        titleAs="h1"
        action={
          <div className="flex flex-col items-center gap-3">
            {others.map((org) => (
              <Button key={org.id} loading={switching === org.id} disabled={Boolean(switching)} onClick={() => void go(org.id)}>
                Continue in {org.display_name || org.name}
              </Button>
            ))}
            <Button variant="outline" onClick={() => { void logout(); navigate('/login'); }}>Sign out</Button>
          </div>
        }
      >
        {user?.organization_problem?.message ?? 'You can no longer act in this organization.'}
        {others.length === 0 && ' Contact its administrator if you think this is a mistake.'}
      </EmptyState>
      {error && <div className="mt-4"><Notice tone="error">{error}</Notice></div>}
    </div>
  );
}
