import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { LifeBuoy } from 'lucide-react';
import { errorMessage } from '../../services/api';
import platformApi from '../../services/platform';
import { SUPPORT_NEVER, type SupportGrant } from '../../services/support';
import { useAuth } from '../../contexts/AuthContext';
import GrantSummary from '../../components/support/GrantSummary';
import { Button, EmptyState, Notice, PageHeader, SectionHeader, Skeleton } from '../../ui';
import { toast } from '../../utils/toast';

/**
 * A staff member's own support grants. Access is personal: only the person who
 * asked can open a session, and only while the owner's approval lasts. A
 * session opens the organization's workspace with exactly the approved level.
 */
export default function SupportPage() {
  const { startSupport } = useAuth();
  const navigate = useNavigate();
  const [grants, setGrants] = useState<SupportGrant[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    platformApi.mySupportGrants().then(setGrants).catch((err) => setError(errorMessage(err, 'Could not load your support access')));
  }, []);
  useEffect(() => { load(); }, [load]);

  const open = async (grant: SupportGrant) => {
    setWorking(grant.id);
    try {
      await startSupport(grant.id);
      navigate('/admin');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not open a support session'));
      setWorking(null);
      load();
    }
  };

  const withdraw = async (grant: SupportGrant) => {
    setWorking(grant.id);
    try {
      const updated = await platformApi.cancelSupportGrant(grant.id);
      setGrants((prev) => prev?.map((g) => (g.id === updated.id ? updated : g)) ?? prev);
      toast.success('Request withdrawn');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not withdraw the request'));
    } finally {
      setWorking(null);
    }
  };

  const heading = (grant: SupportGrant) => (
    <Link to={`/platform/organizations/${grant.organization_id}`} className="hover:underline">
      {grant.organization_name ?? 'Organization'}
    </Link>
  );

  const usable = grants?.filter((g) => g.status === 'approved') ?? [];
  const waiting = grants?.filter((g) => g.status === 'pending') ?? [];
  const history = grants?.filter((g) => g.status !== 'approved' && g.status !== 'pending') ?? [];

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Platform"
        title="Support access"
        description="Your requests to work inside customers’ organizations. An owner approves each one at a level and for a time they choose. Ask from the organization’s Support tab."
      />

      <Notice className="mt-8" tone="info">
        Everything you do in a session is recorded in the organization’s audit log and in Novera’s. {SUPPORT_NEVER}
      </Notice>

      <div className="mt-8">
        {error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : grants === null ? (
          <div className="space-y-4">{[0, 1].map((i) => <Skeleton key={i} className="h-32" />)}</div>
        ) : grants.length === 0 ? (
          <EmptyState
            icon={<LifeBuoy className="h-8 w-8" />}
            title="No support access yet"
            action={<Button variant="outline" onClick={() => navigate('/platform/organizations')}>Find an organization</Button>}
          >
            Open an organization and ask its owners for access from the Support tab.
          </EmptyState>
        ) : (
          <div className="space-y-10">
            {usable.length > 0 && (
              <section aria-labelledby="support-usable">
                <SectionHeader title={<span id="support-usable">Ready to use</span>} className="mb-4" />
                <div className="space-y-4">
                  {usable.map((g) => (
                    <GrantSummary key={g.id} grant={g} heading={heading(g)}>
                      <Button onClick={() => open(g)} loading={working === g.id} disabled={working !== null}>Open session</Button>
                    </GrantSummary>
                  ))}
                </div>
              </section>
            )}
            {waiting.length > 0 && (
              <section aria-labelledby="support-waiting">
                <SectionHeader title={<span id="support-waiting">Waiting for the owner</span>} className="mb-4" />
                <div className="space-y-4">
                  {waiting.map((g) => (
                    <GrantSummary key={g.id} grant={g} heading={heading(g)}>
                      <Button variant="ghost" onClick={() => withdraw(g)} loading={working === g.id} disabled={working !== null}>Withdraw</Button>
                    </GrantSummary>
                  ))}
                </div>
              </section>
            )}
            {history.length > 0 && (
              <section aria-labelledby="support-history">
                <SectionHeader title={<span id="support-history">History</span>} className="mb-4" />
                <div className="space-y-4">
                  {history.map((g) => <GrantSummary key={g.id} grant={g} heading={heading(g)} />)}
                </div>
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
