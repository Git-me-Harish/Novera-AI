import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { errorMessage } from '../../services/api';
import platformApi, { type PlatformOrganization, type PlatformTotals, type UsageRanking } from '../../services/platform';
import { PERIODS, usd, type Period } from '../../components/usage/Consumption';
import { formatBytes } from '../../components/admin/QuotaMeter';
import { Badge, Button, Card, Notice, PageHeader, SectionHeader, Segmented, Skeleton, Stat } from '../../ui';

/** The service at a glance: how many organizations, people and documents, and what needs attention. */
export default function PlatformOverviewPage() {
  const [totals, setTotals] = useState<PlatformTotals | null>(null);
  const [suspended, setSuspended] = useState<PlatformOrganization[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    platformApi.overview().then(setTotals).catch((err) => setError(errorMessage(err, 'Could not load the overview')));
    platformApi.listOrganizations({ status: 'suspended', limit: 5 })
      .then((page) => setSuspended(page.items))
      .catch(() => setSuspended([]));
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Platform"
        title="Overview"
        description="Every organization on this Novera service. Figures are counts only: the console never shows an organization’s documents, conversations or settings."
        actions={<Link to="/platform/organizations" className="text-button text-ink underline">All organizations</Link>}
      />

      {error && (
        <Notice className="mt-6" tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
      )}

      <div className="mt-8 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {totals ? (
          <>
            <Card><Stat label="Organizations" value={totals.organizations.toLocaleString()} hint={`${totals.active_organizations} active · ${totals.suspended_organizations} suspended`} /></Card>
            <Card><Stat label="Members" value={totals.members.toLocaleString()} /></Card>
            <Card><Stat label="Documents" value={totals.documents.toLocaleString()} /></Card>
            <Card><Stat label="Storage" value={formatBytes(totals.storage_bytes)} /></Card>
          </>
        ) : !error ? (
          [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-28" />)
        ) : null}
      </div>

      {totals && totals.organizations_without_owner > 0 && (
        <Notice
          className="mt-6"
          tone="warning"
          title={`${totals.organizations_without_owner} organization${totals.organizations_without_owner === 1 ? ' has' : 's have'} no active owner`}
        >
          Without an owner nobody there can approve support access or manage administrators. Open the organization and appoint or invite one.
        </Notice>
      )}

      <UsageRankingCard />

      <Card className="mt-6">
        <SectionHeader title="Suspended" className="mb-4"
          actions={<Link to="/platform/organizations?status=suspended" className="text-caption font-medium text-ink underline">See all</Link>} />
        {suspended === null ? (
          <div className="space-y-2">{[0, 1].map((i) => <Skeleton key={i} className="h-10" />)}</div>
        ) : suspended.length === 0 ? (
          <p className="text-caption text-ink-muted">No organization is suspended.</p>
        ) : (
          <ul className="divide-y divide-border">
            {suspended.map((org) => (
              <li key={org.id}>
                <Link to={`/platform/organizations/${org.id}`} className="group flex items-center gap-3 py-3 text-ink hover:no-underline">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{org.display_name}</span>
                    <span className="block truncate text-caption text-ink-muted">{org.suspended_reason ?? 'No reason recorded'}</span>
                  </span>
                  <Badge tone="error">Suspended</Badge>
                  <ArrowRight className="h-4 w-4 opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

/** Which organizations use the most: estimated cost first, then tokens. */
function UsageRankingCard() {
  const [period, setPeriod] = useState<Period>('30');
  const [ranking, setRanking] = useState<UsageRanking | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    platformApi.usage(Number(period)).then(setRanking).catch((err) => setError(errorMessage(err, 'Could not load usage')));
  }, [period]);

  const rows = ranking?.organizations.slice(0, 10) ?? [];
  const unpriced = rows.reduce((sum, row) => sum + row.unpriced_calls, 0);

  return (
    <Card className="mt-6">
      <SectionHeader
        title="Usage"
        description="Model tokens, estimated cost and requests per organization. Open one for its usage by feature."
        actions={<Segmented size="sm" label="Period" items={[...PERIODS]} value={period} onChange={setPeriod} />}
        className="mb-4"
      />
      {error ? (
        <Notice tone="error">{error}</Notice>
      ) : !ranking ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
      ) : rows.length === 0 ? (
        <p className="text-caption text-ink-muted">No usage recorded in this period.</p>
      ) : (
        <>
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Usage by organization">
            <table className="w-full min-w-[560px] text-left text-caption">
              <thead className="text-ink-muted">
                <tr className="border-b border-border">
                  <th scope="col" className="py-2 pr-4 font-medium">Organization</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Tokens</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Est. cost</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Requests</th>
                  <th scope="col" className="py-2 text-right font-medium">Storage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border tabular-nums text-ink">
                {rows.map((row) => (
                  <tr key={row.organization_id}>
                    <th scope="row" className="py-3 pr-4 font-normal">
                      <Link to={`/platform/organizations/${row.organization_id}`} className="font-medium text-ink underline">
                        {row.display_name ?? 'Deleted organization'}
                      </Link>
                    </th>
                    <td className="py-3 pr-4 text-right">{row.tokens.toLocaleString()}</td>
                    <td className="py-3 pr-4 text-right">{usd(row.cost_usd)}</td>
                    <td className="py-3 pr-4 text-right">{row.requests.toLocaleString()}</td>
                    <td className="py-3 text-right">{formatBytes(row.storage_bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {unpriced > 0 && (
            <p className="mt-3 text-caption text-ink-muted">
              {unpriced.toLocaleString()} call{unpriced === 1 ? '' : 's'} used a model without a configured price and {unpriced === 1 ? 'is' : 'are'} not in the cost.
            </p>
          )}
        </>
      )}
    </Card>
  );
}
