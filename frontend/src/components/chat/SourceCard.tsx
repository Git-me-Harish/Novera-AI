import { forwardRef } from 'react';
import { ArrowUpRight, FileText } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { Source } from '../../services/api';
import { cn } from '../../ui';

/**
 * A retrieved passage the answer relied on. Numbered exactly as the answer
 * cites it, so "[2]" and card 2 are the same evidence.
 */
export const SourceCard = forwardRef<HTMLLIElement, {
  source: Source;
  number: number;
  cited: boolean;
  active?: boolean;
  canOpen?: boolean;
}>(function SourceCard({ source, number, cited, active, canOpen }, ref) {
  const location = [source.page ? `p. ${source.page}` : null, source.section].filter(Boolean).join(' · ');
  return (
    <li
      ref={ref}
      id={`source-${source.chunk_id}`}
      className={cn('flex flex-col rounded-md border bg-canvas p-4 transition-colors', active ? 'border-ink' : 'border-border')}
    >
      <div className="flex items-center gap-2.5">
        <span
          className={cn(
            'flex h-6 min-w-6 items-center justify-center rounded-xs px-1 font-mono text-micro',
            active ? 'bg-primary text-primary-on' : 'bg-surface-strong text-ink',
          )}
          aria-hidden
        >
          {number}
        </span>
        <p className="min-w-0 flex-1 truncate text-caption font-medium text-ink" title={source.document}>
          <FileText className="mr-1.5 inline h-3.5 w-3.5 -translate-y-px text-ink-muted" aria-hidden />
          {source.document}
        </p>
      </div>
      {location && <p className="mono-label mt-2 truncate">{location}</p>}
      {source.excerpt && (
        <blockquote className="mt-2 line-clamp-5 border-l-2 border-border pl-3 text-caption text-ink-muted">
          {source.excerpt}
        </blockquote>
      )}
      {(!cited || (canOpen && source.document_id)) && (
        <div className="mt-auto flex items-center justify-between gap-3 pt-3 text-caption">
          {!cited ? <span className="text-ink-muted">Retrieved, not cited</span> : <span />}
          {canOpen && source.document_id && (
            <Link to={`/documents/${source.document_id}/edit`} className="inline-flex items-center gap-1 font-medium text-ink underline-offset-4 hover:underline">
              Open document <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
            </Link>
          )}
        </div>
      )}
    </li>
  );
});

export default SourceCard;
