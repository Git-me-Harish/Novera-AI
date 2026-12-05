import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { cn } from './cn';

export interface TabItem<T extends string> {
  id: T;
  label: ReactNode;
  count?: number | null;
}

function roving<T extends string>(event: KeyboardEvent, index: number, items: TabItem<T>[], refs: (HTMLButtonElement | null)[], onChange: (id: T) => void) {
  const last = items.length - 1;
  const next =
    event.key === 'ArrowRight' || event.key === 'ArrowDown' ? (index === last ? 0 : index + 1)
    : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? (index === 0 ? last : index - 1)
    : event.key === 'Home' ? 0
    : event.key === 'End' ? last
    : null;
  if (next === null) return;
  event.preventDefault();
  refs[next]?.focus();
  onChange(items[next].id);
}

/** Underline tabs on a rule. Arrow keys move between tabs (roving tabindex). */
export function Tabs<T extends string>({ items, value, onChange, label, className, idPrefix }: {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  className?: string;
  /** When set, tabs get ids and aria-controls pointing at `${idPrefix}-panel-${id}`. */
  idPrefix?: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  return (
    <div role="tablist" aria-label={label} className={cn('scrollbar-none flex gap-6 overflow-x-auto border-b border-border', className)}>
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(el) => { refs.current[index] = el; }}
            role="tab"
            type="button"
            id={idPrefix ? `${idPrefix}-tab-${item.id}` : undefined}
            aria-controls={idPrefix ? `${idPrefix}-panel-${item.id}` : undefined}
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => roving(event, index, items, refs.current, onChange)}
            className={cn(
              '-mb-px inline-flex min-h-11 items-center gap-2 whitespace-nowrap border-b-2 text-button transition-colors',
              selected ? 'border-ink text-ink' : 'border-transparent text-ink-muted hover:text-ink',
            )}
          >
            {item.label}
            {item.count != null && (
              <span className={cn('rounded-full px-1.5 font-mono text-micro tabular-nums', selected ? 'bg-ink text-canvas' : 'bg-surface text-ink-muted')}>
                {item.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Design.md taxonomy chips: outlined pills; the active one inverts. Single choice. */
export function FilterChips<T extends string>({ items, value, onChange, label, className }: {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  className?: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  return (
    <div role="radiogroup" aria-label={label} className={cn('flex flex-wrap gap-2', className)}>
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(el) => { refs.current[index] = el; }}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => roving(event, index, items, refs.current, onChange)}
            className={cn(
              'inline-flex min-h-9 items-center gap-2 rounded-pill border px-3.5 text-button transition-colors pointer-coarse:min-h-11',
              selected ? 'border-ink bg-ink text-canvas' : 'border-control text-ink hover:border-ink',
            )}
          >
            {item.label}
            {item.count != null && <span className={cn('font-mono text-micro tabular-nums', selected ? 'text-canvas/80' : 'text-ink-muted')}>{item.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

/** Segmented control for a small set of exclusive options. */
export function Segmented<T extends string>({ items, value, onChange, label, className, size = 'md' }: {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  className?: string;
  size?: 'sm' | 'md';
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  return (
    <div role="radiogroup" aria-label={label} className={cn('inline-flex rounded-pill border border-control p-1', className)}>
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(el) => { refs.current[index] = el; }}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => roving(event, index, items, refs.current, onChange)}
            className={cn(
              'inline-flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-pill px-3.5 text-button transition-colors',
              size === 'sm' ? 'min-h-8' : 'min-h-9 pointer-coarse:min-h-10',
              selected ? 'bg-primary text-primary-on' : 'text-ink-muted hover:text-ink',
            )}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}
