import { forwardRef, useEffect, useState } from 'react';
import { ArrowUpRight, ChevronDown } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { Source } from '../../services/api';
import { cn } from '../../ui';

/** "Module_3_Operational_Processes.pdf" → name "Module 3 Operational Processes", kind "PDF". */
export function describeDocument(filename: string): { name: string; kind: string | null } {
  const match = /\.([a-z0-9]{2,5})$/i.exec(filename);
  const base = match ? filename.slice(0, -match[0].length) : filename;
  const name = base.replace(/[_]+/g, ' ').replace(/\s+/g, ' ').trim() || filename;
  return { name, kind: match ? match[1].toUpperCase() : null };
}

/** The last, most specific part of a "Chapter › Section" trail. */
function shortSection(section: string | null): string | null {
  if (!section) return null;
  const parts = section.split(/\s*[›>]\s*/).filter(Boolean);
  return parts[parts.length - 1] ?? null;
}

/**
 * One passage the answer relied on, numbered exactly as the answer cites it
 * so "[2]" and source 2 are the same evidence. Compact by default (document,
 * page, section); opening it shows the passage and a link to the document.
 */
export const SourceCard = forwardRef<HTMLLIElement, {
  source: Source;
  number: number;
  active?: boolean;
  canOpen?: boolean;
  index?: number;
}>(function SourceCard({ source, number, active, canOpen, index = 0 }, ref) {
  const [expanded, setOpen] = useState(false);
  // A citation chip in the answer opens its source.
  useEffect(() => {
    if (active) setOpen(true);
  }, [active]);
  const { name, kind } = describeDocument(source.document);
  const section = shortSection(source.section);
  const detailsId = `source-details-${source.chunk_id}-${number}`;

  return (
    <li
      ref={ref}
      id={`source-${source.chunk_id}`}
      className={cn(
        'animate-rise-in overflow-hidden rounded-md border bg-canvas transition-colors [animation-fill-mode:both]',
        active ? 'border-ink' : 'border-border',
      )}
      style={{ animationDelay: `${Math.min(index, 6) * 60}ms` }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={expanded}
        aria-controls={detailsId}
        className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left transition-colors hover:bg-surface"
      >
        <span
          className={cn(
            'flex h-5 min-w-5 shrink-0 items-center justify-center rounded-xs px-1 font-mono text-micro',
            active ? 'bg-primary text-primary-on' : 'bg-surface-strong text-ink',
          )}
          aria-label={`Source ${number}`}
        >
          {number}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-caption font-medium text-ink" title={source.document}>{name}</span>
          {section && <span className="block truncate text-micro text-ink-muted" title={source.section ?? undefined}>{section}</span>}
        </span>
        {source.page != null && <span className="shrink-0 font-mono text-micro text-ink-muted">p. {source.page}</span>}
        <ChevronDown className={cn('h-3.5 w-3.5 shrink-0 text-ink-muted transition-transform', expanded && 'rotate-180')} aria-hidden />
      </button>

      {expanded && (
        <div id={detailsId} className="animate-fade-in border-t border-border px-3 pb-3 pt-2.5">
          {source.excerpt && <p className="line-clamp-4 text-caption text-ink-muted">{source.excerpt}</p>}
          {canOpen && source.document_id && (
            <Link
              to={`/documents/${source.document_id}/edit`}
              className="mt-2.5 inline-flex h-7 max-w-full items-center gap-1.5 rounded-pill bg-surface px-2.5 text-micro font-medium text-ink transition-colors hover:bg-surface-strong"
            >
              {kind && <span className="rounded-xs bg-ink px-1 font-mono text-micro text-canvas">{kind}</span>}
              <span className="truncate">Open document</span>
              <ArrowUpRight className="h-3 w-3 shrink-0" aria-hidden />
            </Link>
          )}
        </div>
      )}
    </li>
  );
});

export default SourceCard;
