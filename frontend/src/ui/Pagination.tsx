import { ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from './cn';

/** Page numbers to show: first, last, and a window around the current page. */
export function pageWindow(page: number, pages: number): (number | 'gap')[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const around = [page - 1, page, page + 1].filter((p) => p > 1 && p < pages);
  const list: (number | 'gap')[] = [1];
  if (around[0] > 2) list.push('gap');
  list.push(...around);
  if (around[around.length - 1] < pages - 1) list.push('gap');
  list.push(pages);
  return list;
}

/**
 * Page controls under a list: "21–40 of 132", previous/next and page
 * numbers. Pages are 1-based. When the total is unknown (cursor-paged
 * lists), pass `hasMore` and `count` (rows on this page) instead of `total`;
 * then only previous/next show.
 */
export function Pagination({ page, pageSize, total, hasMore, count, onChange, label = 'Pagination', className }: {
  page: number;
  pageSize: number;
  total?: number;
  hasMore?: boolean;
  count?: number;
  onChange: (page: number) => void;
  label?: string;
  className?: string;
}) {
  const pages = total != null ? Math.max(1, Math.ceil(total / pageSize)) : null;
  const canNext = pages != null ? page < pages : Boolean(hasMore);
  if (pages === 1 && page === 1) return null;
  if (pages == null && page === 1 && !hasMore) return null;

  const first = (page - 1) * pageSize + 1;
  const last = total != null ? Math.min(total, page * pageSize) : first + (count ?? pageSize) - 1;
  const step = 'flex h-9 min-w-9 items-center justify-center rounded-sm px-2 font-mono text-micro tabular-nums transition-colors pointer-coarse:h-11 pointer-coarse:min-w-11';

  return (
    <nav aria-label={label} className={cn('flex flex-wrap items-center justify-between gap-3', className)}>
      <p className="font-mono text-micro text-ink-muted tabular-nums">
        {total != null ? `${first}–${last} of ${total}` : `${first}–${last}`}
      </p>
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => onChange(page - 1)}
          disabled={page <= 1}
          aria-label="Previous page"
          className={cn(step, 'text-ink hover:bg-surface disabled:pointer-events-none disabled:opacity-40')}
        >
          <ChevronLeft className="h-4 w-4" aria-hidden />
        </button>
        {pages != null && (
          <ul className="hidden items-center gap-1 sm:flex">
            {pageWindow(page, pages).map((item, i) => (
              <li key={item === 'gap' ? `gap-${i}` : item}>
                {item === 'gap' ? (
                  <span className={cn(step, 'text-ink-muted')} aria-hidden>…</span>
                ) : (
                  <button
                    type="button"
                    onClick={() => onChange(item)}
                    aria-label={`Page ${item}`}
                    aria-current={item === page ? 'page' : undefined}
                    className={cn(step, item === page ? 'bg-ink text-canvas' : 'text-ink hover:bg-surface')}
                  >
                    {item}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {pages != null && (
          <span className="px-2 font-mono text-micro text-ink-muted tabular-nums sm:hidden">{page} / {pages}</span>
        )}
        <button
          type="button"
          onClick={() => onChange(page + 1)}
          disabled={!canNext}
          aria-label="Next page"
          className={cn(step, 'text-ink hover:bg-surface disabled:pointer-events-none disabled:opacity-40')}
        >
          <ChevronRight className="h-4 w-4" aria-hidden />
        </button>
      </div>
    </nav>
  );
}
