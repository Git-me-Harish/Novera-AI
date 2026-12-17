import { memo, useCallback, useMemo, useRef, useState, type AnchorHTMLAttributes } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { AlertTriangle, Check, ChevronDown, ChevronUp, Copy, Info, Lock, ShieldCheck } from 'lucide-react';
import type { ChatMessage, Grounding, Source } from '../../services/api';
import { IconButton, cn } from '../../ui';
import { CITE_PREFIX, citedNumbers, linkCitations } from './citations';
import { SourceCard } from './SourceCard';

const ABSTAIN_PREFIX = "I don't have enough information";
const REMARK_PLUGINS = [remarkGfm];

/** Renders [n] as an interactive chip linked to source card n. */

/** Outage notices, not answers: shown as an error, without sources. */
const UNAVAILABLE = new Set(['provider_unavailable', 'error']);
function CitationChip({ number, source, onActivate }: { number: number; source?: Source; onActivate: (n: number) => void }) {
  return (
    <button
      type="button"
      onClick={() => onActivate(number)}
      className="mx-0.5 inline-flex h-5 min-w-5 -translate-y-px items-center justify-center rounded-xs bg-surface-strong px-1 align-middle font-mono text-micro text-ink transition-colors hover:bg-primary hover:text-primary-on"
      aria-label={source ? `Source ${number}: ${source.document}${source.page ? `, page ${source.page}` : ''}` : `Source ${number}`}
      title={source ? `${source.document}${source.page ? ` · p. ${source.page}` : ''}` : undefined}
    >
      {number}
    </button>
  );
}

/**
 * How the answer was verified. Every statement in a document answer is checked
 * against the passage it cites before it is shown; this makes that visible.
 */
function Verification({ grounding }: { grounding: Grounding }) {
  // Members get the verdict without the per-source detail.
  const checked = grounding.sources_checked;
  const complete = !grounding.doubtful;
  const label = !complete
    ? 'Partly checked'
    : checked == null
      ? 'Checked against your documents'
      : `Checked against ${checked} source${checked === 1 ? '' : 's'}`;
  const detail = complete
    ? 'Every statement in this answer was checked against the documents it relies on.'
    : checked == null
      ? 'Some statements could not be fully confirmed against the documents.'
      : 'Some statements could not be fully confirmed against their sources. Open the sources to review them.';
  return (
    <span
      className="inline-flex min-h-8 items-center gap-1.5 px-2 font-mono text-label uppercase text-ink-muted"
      title={detail}
    >
      <ShieldCheck className={cn('h-3.5 w-3.5', complete ? 'text-success' : 'text-warning')} aria-hidden />
      {label}
      <span className="sr-only">. {detail}</span>
    </span>
  );
}

function UserMessage({ content }: { content: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-lg bg-surface px-4 py-3 text-body text-ink sm:px-5">
        {content}
      </div>
    </div>
  );
}

function AssistantMessage({ message }: { message: ChatMessage }) {
  const sources = (message.metadata?.sources ?? []) as Source[];
  const isError = Boolean(message.metadata?.error) || UNAVAILABLE.has(message.metadata?.finish_reason ?? '');
  const grounding = message.metadata?.grounding ?? null;
  const abstained = message.content.startsWith(ABSTAIN_PREFIX)
    || grounding?.verdict === 'abstained' || grounding?.verdict === 'ungrounded';
  const verified = !isError && (grounding?.verdict === 'grounded' || grounding?.verdict === 'repaired');
  const removed = grounding?.verdict === 'repaired' ? grounding.removed ?? 0 : 0;
  const cited = useMemo(() => new Set(citedNumbers(message.content)), [message.content]);
  const markdown = useMemo(() => linkCitations(message.content), [message.content]);
  const [showSources, setShowSources] = useState(false);
  const [showSearched, setShowSearched] = useState(false);
  // Cited passages are the evidence; the rest were only searched.
  const citedSources = sources.map((source, i) => ({ source, number: i + 1 })).filter(({ number }) => cited.has(number));
  const searchedSources = sources.map((source, i) => ({ source, number: i + 1 })).filter(({ number }) => !cited.has(number));
  const primary = citedSources.length > 0 ? citedSources : searchedSources;
  const secondary = citedSources.length > 0 ? searchedSources : [];
  const [active, setActive] = useState<number | null>(null);
  const [copied, setCopied] = useState(false);
  const cardRefs = useRef<Record<number, HTMLLIElement | null>>({});

  const activate = useCallback((number: number) => {
    setShowSources(true);
    if (!cited.has(number)) setShowSearched(true);
    setActive(number);
    // Wait for the panel to render before scrolling the card into view.
    requestAnimationFrame(() =>
      cardRefs.current[number]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    );
  }, [cited]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable (insecure context) */
    }
  };

  // Stable across renders: a new component type each render would remount the
  // chips and drop keyboard focus right after a citation is activated.
  const markdownComponents = useMemo(() => ({
    a: ({ href, children, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement>) => {
      if (href?.startsWith(CITE_PREFIX)) {
        const number = Number(href.slice(CITE_PREFIX.length));
        return <CitationChip number={number} source={sources[number - 1]} onActivate={activate} />;
      }
      return (
        <a href={href} target="_blank" rel="noopener noreferrer" {...rest}>
          {children}
        </a>
      );
    },
  }), [sources, activate]);

  return (
    <article className="group animate-rise-in" aria-label="Answer">
      {(isError || abstained) && (
        <p className={cn('mb-3 inline-flex items-center gap-1.5 rounded-pill px-2.5 py-1 font-mono text-label uppercase', isError ? 'bg-error-wash text-error' : 'bg-warning-wash text-warning')}>
          <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
          {isError ? 'Something went wrong' : 'Not found in your documents'}
        </p>
      )}
      <div className="prose-answer">
        <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={markdownComponents}>
          {markdown}
        </ReactMarkdown>
      </div>

      {removed > 0 && (
        <p className="mt-3 flex items-start gap-1.5 text-caption text-ink-muted">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          {removed === 1
            ? 'One statement was removed because the documents do not support it.'
            : `${removed} statements were removed because the documents do not support them.`}
        </p>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-1">
        {sources.length > 0 && !isError && (
          <button
            type="button"
            onClick={() => setShowSources((v) => !v)}
            aria-expanded={showSources}
            className="inline-flex min-h-8 items-center gap-1.5 rounded-pill border border-border px-3 font-mono text-label uppercase text-ink transition-colors hover:border-ink pointer-coarse:min-h-10"
          >
            {citedSources.length > 0
              ? `${citedSources.length} source${citedSources.length === 1 ? '' : 's'}`
              : `Searched ${sources.length} passage${sources.length === 1 ? '' : 's'}`}
            {showSources ? <ChevronUp className="h-3.5 w-3.5" aria-hidden /> : <ChevronDown className="h-3.5 w-3.5" aria-hidden />}
          </button>
        )}
        {verified && grounding && <Verification grounding={grounding} />}
        <IconButton label={copied ? 'Copied' : 'Copy answer'} size="sm" onClick={copy}
          className="opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:focus-visible:opacity-100">
          {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
        </IconButton>
      </div>

      {showSources && sources.length > 0 && !isError && (
        <div className="mt-3 max-w-2xl">
          <ol className="grid items-start gap-2 sm:grid-cols-2" aria-label={citedSources.length > 0 ? 'Sources for this answer' : 'Passages searched'}>
            {primary.map(({ source, number }, index) => (
              <SourceCard
                key={`${source.chunk_id}-${number}`}
                ref={(el) => { cardRefs.current[number] = el; }}
                source={source}
                number={number}
                index={index}
                active={active === number}
                canOpen
              />
            ))}
          </ol>
          {secondary.length > 0 && (
            <>
              <button
                type="button"
                onClick={() => setShowSearched((v) => !v)}
                aria-expanded={showSearched}
                className="mt-2.5 inline-flex items-center gap-1 text-micro text-ink-muted underline-offset-4 hover:text-ink hover:underline"
              >
                {showSearched ? 'Hide' : 'Show'} {secondary.length} other passage{secondary.length === 1 ? '' : 's'} searched
              </button>
              {showSearched && (
                <ol className="mt-2 grid items-start gap-2 sm:grid-cols-2" aria-label="Other passages searched">
                  {secondary.map(({ source, number }, index) => (
                    <SourceCard
                      key={`${source.chunk_id}-${number}`}
                      ref={(el) => { cardRefs.current[number] = el; }}
                      source={source}
                      number={number}
                      index={index}
                      active={active === number}
                      canOpen
                    />
                  ))}
                </ol>
              )}
            </>
          )}
        </div>
      )}
    </article>
  );
}

/** An earlier answer from documents this person can no longer read: the server sent only a notice. */
function WithheldAnswer({ content }: { content: string }) {
  return (
    <article className="animate-rise-in" aria-label="Answer hidden">
      <p className="flex items-start gap-2.5 rounded-md bg-surface px-4 py-3 text-body text-ink-muted">
        <Lock className="mt-1 h-4 w-4 shrink-0" aria-hidden />
        <span>{content}</span>
      </p>
    </article>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  if (message.role === 'user') return <UserMessage content={message.content} />;
  if (message.metadata?.withheld) return <WithheldAnswer content={message.content} />;
  return <AssistantMessage message={message} />;
}

export default memo(MessageBubble);
