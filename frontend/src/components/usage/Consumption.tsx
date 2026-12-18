import { useState } from 'react';
import { format, parseISO } from 'date-fns';
import type { Consumption, UsageFeature } from '../../services/api';
import { Button, Card, Notice, SectionHeader, Segmented, Stat, cn } from '../../ui';

/** Metered usage for one organization: tokens by feature and by day, requests, estimated cost. */

export const PERIODS = [
  { id: '7', label: '7 days' },
  { id: '30', label: '30 days' },
  { id: '90', label: '90 days' },
] as const;
export type Period = (typeof PERIODS)[number]['id'];

const FEATURE_LABEL: Record<UsageFeature, { label: string; hint: string }> = {
  answers: { label: 'Answers', hint: 'Answering questions, with the grounding check' },
  assistant: { label: 'Assistant', hint: 'Titles, follow-up and starter questions, rewording' },
  answer_keys: { label: 'Answer keys', hint: 'Drafting evaluation cases' },
  document_embeddings: { label: 'Document indexing', hint: 'Embedding uploaded documents' },
  query_embeddings: { label: 'Search', hint: 'Embedding questions to search documents' },
  reranking: { label: 'Reranking', hint: 'Ordering search results' },
  voice: { label: 'Voice', hint: 'Transcribing spoken questions' },
};

const REQUEST_LABEL: Record<keyof Consumption['requests'], string> = {
  chat_requests: 'Questions',
  upload_requests: 'Uploads',
  voice_requests: 'Voice',
  export_requests: 'Exports',
  api_requests: 'Other API',
};

const number = (value: number) => value.toLocaleString();
const compact = (value: number) => Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(value);
export const usd = (value: number) =>
  value > 0 && value < 0.01 ? '< $0.01' : value.toLocaleString(undefined, { style: 'currency', currency: 'USD', currencyDisplay: 'narrowSymbol' });
const day = (iso: string, pattern = 'd MMM') => format(parseISO(iso), pattern);

export function ConsumptionPanel({ consumption, period, onPeriodChange }: {
  consumption: Consumption;
  period: Period;
  onPeriodChange: (period: Period) => void;
}) {
  const { features, requests, cost_scope: scope } = consumption;
  const totalRequests = Object.values(requests).reduce((sum, n) => sum + n, 0);
  const ownKeyCalls = features.reduce((sum, f) => sum + f.own_key_calls, 0);
  // A tenant sees a cost only for calls made with its own keys.
  const showCost = scope === 'all' || ownKeyCalls > 0;

  return (
    <Card>
      <SectionHeader
        title="Consumption"
        description={scope === 'all'
          ? 'Model tokens and requests. Costs are estimates from the configured prices.'
          : 'Model tokens and requests by your organization. Novera’s own models are part of your plan; an estimated cost appears only for calls made with your own provider keys.'}
        actions={<Segmented size="sm" label="Period" items={[...PERIODS]} value={period} onChange={onPeriodChange} />}
        className="mb-6"
      />

      <dl className="grid grid-cols-2 gap-6 sm:grid-cols-3">
        <Stat label="Model tokens" value={compact(consumption.tokens)} hint={`${number(consumption.tokens)} in ${consumption.days} days`} />
        <Stat label="Requests" value={compact(totalRequests)} hint="Counted by the rate limiter" />
        <Stat
          label={scope === 'all' ? 'Estimated cost' : 'Own-key cost'}
          value={showCost ? usd(consumption.cost_usd) : '—'}
          hint={showCost ? (scope === 'all' ? 'All models' : `${number(ownKeyCalls)} calls with your keys`) : 'No calls with your own keys'}
        />
      </dl>

      {consumption.unpriced_calls > 0 && (
        <Notice className="mt-6" tone="warning">
          {number(consumption.unpriced_calls)} call{consumption.unpriced_calls === 1 ? '' : 's'} used a model without a configured price, so the cost above leaves {consumption.unpriced_calls === 1 ? 'it' : 'them'} out.
        </Notice>
      )}

      <DailyTokens daily={consumption.daily} />

      <div className="mt-8">
        <h3 className="mono-label mb-3">By feature</h3>
        {features.length === 0 ? (
          <p className="text-caption text-ink-muted">No model calls in this period.</p>
        ) : (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Usage by feature">
            <table className="w-full min-w-[520px] text-left text-caption">
              <thead className="text-ink-muted">
                <tr className="border-b border-border">
                  <th scope="col" className="py-2 pr-4 font-medium">Feature</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Calls</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Input tokens</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Output tokens</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">With own keys</th>
                  {showCost && <th scope="col" className="py-2 text-right font-medium">Est. cost</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-border tabular-nums text-ink">
                {features.map((f) => (
                  <tr key={f.feature}>
                    <th scope="row" className="py-3 pr-4 font-normal">
                      <span className="block font-medium">{FEATURE_LABEL[f.feature]?.label ?? f.feature}</span>
                      <span className="block text-micro text-ink-muted">{FEATURE_LABEL[f.feature]?.hint}</span>
                    </th>
                    <td className="py-3 pr-4 text-right">{number(f.calls)}</td>
                    <td className="py-3 pr-4 text-right">{number(f.prompt_tokens)}</td>
                    <td className="py-3 pr-4 text-right">{number(f.completion_tokens)}</td>
                    <td className="py-3 pr-4 text-right">{number(f.own_key_calls)}</td>
                    {showCost && <td className="py-3 text-right">{f.cost_usd === null ? '—' : usd(f.cost_usd)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="mt-8">
        <h3 className="mono-label mb-3">Requests</h3>
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {(Object.keys(REQUEST_LABEL) as (keyof Consumption['requests'])[]).map((key) => (
            <div key={key} className="rounded-sm bg-surface p-3">
              <dt className="text-micro text-ink-muted">{REQUEST_LABEL[key]}</dt>
              <dd className="mt-1 font-display text-heading-sm tabular-nums text-ink">{number(requests[key] ?? 0)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </Card>
  );
}

/**
 * Tokens per day as thin bars on one baseline. One series, so no legend; hover
 * or focus a day for its figures, and the table view lists every day.
 */
function DailyTokens({ daily }: { daily: Consumption['daily'] }) {
  const [active, setActive] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const peak = Math.max(0, ...daily.map((d) => d.tokens));
  const shown = active !== null ? daily[active] : null;

  return (
    <div className="mt-8">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h3 className="mono-label">Tokens per day</h3>
        <Button size="sm" variant="ghost" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          {asTable ? 'Show chart' : 'Show as table'}
        </Button>
      </div>

      {asTable ? (
        <div className="max-h-72 overflow-y-auto" tabIndex={0} role="region" aria-label="Tokens per day, as a table">
          <table className="w-full text-left text-caption">
            <thead className="sticky top-0 bg-canvas text-ink-muted">
              <tr className="border-b border-border">
                <th scope="col" className="py-2 pr-4 font-medium">Day</th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">Tokens</th>
                <th scope="col" className="py-2 text-right font-medium">Requests</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border tabular-nums text-ink">
              {[...daily].reverse().map((d) => (
                <tr key={d.day}>
                  <th scope="row" className="py-2 pr-4 font-normal">{day(d.day, 'EEE d MMM')}</th>
                  <td className="py-2 pr-4 text-right">{number(d.tokens)}</td>
                  <td className="py-2 text-right">{number(d.requests)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : peak === 0 ? (
        <p className="rounded-sm bg-surface px-4 py-8 text-center text-caption text-ink-muted">No model tokens in this period.</p>
      ) : (
        <figure>
          <div className="mb-2 flex h-5 items-baseline justify-between text-micro tabular-nums text-ink-muted" aria-live="polite">
            {shown ? (
              <span><span className="text-ink">{day(shown.day, 'EEE d MMM')}</span> · {number(shown.tokens)} tokens · {number(shown.requests)} requests</span>
            ) : (
              <span>Peak {number(peak)} tokens</span>
            )}
          </div>
          <div
            className="flex h-40 items-end gap-[2px] border-b border-border"
            onMouseLeave={() => setActive(null)}
            role="list"
            aria-label="Tokens per day"
          >
            {daily.map((d, i) => (
              <button
                key={d.day}
                type="button"
                role="listitem"
                aria-label={`${day(d.day, 'EEE d MMM')}: ${number(d.tokens)} tokens, ${number(d.requests)} requests`}
                onMouseEnter={() => setActive(i)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                // The whole column is the hit target; the bar is drawn inside it.
                className="flex h-full min-w-0 flex-1 items-end focus-visible:outline-offset-0"
              >
                <span
                  className={cn('block w-full rounded-t-xs transition-colors',
                    d.tokens > 0 ? (active === null || active === i ? 'bg-primary' : 'bg-control') : 'bg-transparent')}
                  style={{ height: d.tokens > 0 ? `max(2px, ${(d.tokens / peak) * 100}%)` : 0 }}
                />
              </button>
            ))}
          </div>
          <figcaption className="mt-2 flex justify-between text-micro text-ink-muted">
            <span>{daily.length > 0 && day(daily[0].day)}</span>
            <span>{daily.length > 0 && day(daily[daily.length - 1].day)}</span>
          </figcaption>
        </figure>
      )}
    </div>
  );
}
