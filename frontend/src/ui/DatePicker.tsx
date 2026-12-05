import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import {
  addDays,
  addMonths,
  endOfMonth,
  endOfWeek,
  format,
  isSameDay,
  isSameMonth,
  isValid,
  parseISO,
  startOfMonth,
  startOfWeek,
} from 'date-fns';
import { CalendarDays, ChevronLeft, ChevronRight, X } from 'lucide-react';
import { cn } from './cn';
import { POPUP_SURFACE, usePopover } from './popover';

const ISO = 'yyyy-MM-dd';
const toDate = (value?: string) => {
  if (!value) return null;
  const date = parseISO(value);
  return isValid(date) ? date : null;
};

/**
 * Date field with a calendar in the design system, replacing the browser's
 * date popup. Value and bounds are `yyyy-MM-dd` strings like a native date
 * input. Keyboard (WAI-ARIA date picker dialog): arrows move a day or a week,
 * PageUp/PageDown a month, Home/End the week, Enter picks, Escape closes.
 */
export function DatePicker({
  value,
  onChange,
  min,
  max,
  placeholder = 'Any date',
  id,
  className,
  disabled,
  'aria-describedby': describedBy,
  'aria-invalid': invalid,
  'aria-label': ariaLabel,
}: {
  value: string;
  onChange: (value: string) => void;
  min?: string;
  max?: string;
  placeholder?: string;
  id?: string;
  className?: string;
  disabled?: boolean;
  'aria-describedby'?: string;
  'aria-invalid'?: boolean;
  'aria-label'?: string;
}) {
  const selected = toDate(value);
  const lower = toDate(min);
  const upper = toDate(max);
  const today = new Date();
  const [open, setOpen] = useState(false);
  const [focused, setFocused] = useState<Date>(selected ?? today);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const titleId = useId();

  const close = useCallback((returnFocus = false) => {
    setOpen(false);
    if (returnFocus) trigger.current?.focus();
  }, []);
  const style = usePopover({ open, anchor: trigger, popup: panel, onClose: close, width: 296 });

  const outOfRange = (day: Date) =>
    (lower !== null && day < startOfDay(lower)) || (upper !== null && day > startOfDay(upper));

  const openCalendar = () => {
    setFocused(selected ?? (upper && today > upper ? upper : lower && today < lower ? lower : today));
    setOpen(true);
  };

  // Move focus to the focused day whenever it changes while open.
  useEffect(() => {
    if (!open) return;
    grid.current?.querySelector<HTMLElement>(`[data-day="${format(focused, ISO)}"]`)?.focus();
  }, [open, focused]);

  const pick = (day: Date) => {
    if (outOfRange(day)) return;
    onChange(format(day, ISO));
    close(true);
  };

  const onGridKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, () => Date> = {
      ArrowLeft: () => addDays(focused, -1),
      ArrowRight: () => addDays(focused, 1),
      ArrowUp: () => addDays(focused, -7),
      ArrowDown: () => addDays(focused, 7),
      PageUp: () => addMonths(focused, event.shiftKey ? -12 : -1),
      PageDown: () => addMonths(focused, event.shiftKey ? 12 : 1),
      Home: () => startOfWeek(focused),
      End: () => endOfWeek(focused),
    };
    if (moves[event.key]) {
      event.preventDefault();
      setFocused(moves[event.key]());
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      pick(focused);
    }
  };

  const onPanelKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation(); // keep an enclosing dialog open
      close(true);
    } else if (event.key === 'Tab') {
      // Keep Tab inside the calendar while it is open.
      const items = Array.from(panel.current?.querySelectorAll<HTMLElement>('button:not([disabled])[tabindex="0"], button:not([disabled]):not([tabindex])') ?? []);
      if (!items.length) return;
      const index = items.indexOf(document.activeElement as HTMLElement);
      event.preventDefault();
      items[(index + (event.shiftKey ? -1 : 1) + items.length) % items.length].focus();
    }
  };

  const month = startOfMonth(focused);
  const days: Date[] = [];
  for (let day = startOfWeek(month); day <= endOfWeek(endOfMonth(month)); day = addDays(day, 1)) days.push(day);
  const weekdays = days.slice(0, 7).map((d) => format(d, 'EEEEEE'));
  const canPrev = !lower || startOfMonth(lower) < month;
  const canNext = !upper || startOfMonth(upper) > month;

  return (
    <div className={cn('relative', className)}>
      <button
        ref={trigger}
        id={id}
        type="button"
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-describedby={describedBy}
        aria-invalid={invalid}
        aria-label={ariaLabel}
        onClick={() => (open ? close() : openCalendar())}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' && !open) {
            event.preventDefault();
            openCalendar();
          }
        }}
        className={cn(
          'flex h-control w-full items-center gap-2.5 rounded-xs border border-control bg-canvas pl-3.5 pr-10 text-left text-body transition-colors duration-150',
          'hover:border-ink/70 focus:border-focus focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-focus/40',
          'disabled:cursor-not-allowed disabled:border-border disabled:bg-surface disabled:text-ink-muted aria-[invalid=true]:border-error pointer-coarse:h-12',
          open && 'border-focus',
        )}
      >
        <CalendarDays className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden />
        <span className={cn('truncate', selected ? 'text-ink' : 'text-ink-muted')}>
          {selected ? format(selected, 'd MMM yyyy') : placeholder}
        </span>
      </button>
      {selected && !disabled && (
        <button
          type="button"
          aria-label="Clear date"
          onClick={() => {
            onChange('');
            trigger.current?.focus();
          }}
          className="absolute right-1 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-xs text-ink-muted hover:bg-surface hover:text-ink"
        >
          <X className="h-4 w-4" aria-hidden />
        </button>
      )}

      {open && createPortal(
        <div
          ref={panel}
          role="dialog"
          aria-modal="false"
          aria-labelledby={titleId}
          style={style}
          className={cn(POPUP_SURFACE, 'p-3')}
          onKeyDown={onPanelKey}
        >
          <div className="mb-2 flex items-center justify-between">
            <button type="button" aria-label="Previous month" disabled={!canPrev} onClick={() => setFocused(addMonths(focused, -1))}
              className="flex h-9 w-9 items-center justify-center rounded-xs text-ink hover:bg-surface disabled:opacity-30">
              <ChevronLeft className="h-4 w-4" aria-hidden />
            </button>
            <p id={titleId} aria-live="polite" className="text-caption font-medium text-ink">{format(month, 'MMMM yyyy')}</p>
            <button type="button" aria-label="Next month" disabled={!canNext} onClick={() => setFocused(addMonths(focused, 1))}
              className="flex h-9 w-9 items-center justify-center rounded-xs text-ink hover:bg-surface disabled:opacity-30">
              <ChevronRight className="h-4 w-4" aria-hidden />
            </button>
          </div>
          <div ref={grid} role="grid" aria-labelledby={titleId} onKeyDown={onGridKey}>
            <div role="row" className="grid grid-cols-7">
              {weekdays.map((d) => (
                <span key={d} role="columnheader" className="flex h-8 items-center justify-center font-mono text-micro text-ink-muted">{d}</span>
              ))}
            </div>
            {Array.from({ length: days.length / 7 }).map((_, week) => (
              <div role="row" key={week} className="grid grid-cols-7">
                {days.slice(week * 7, week * 7 + 7).map((day) => {
                  const inMonth = isSameMonth(day, month);
                  const isSelected = selected !== null && isSameDay(day, selected);
                  const isFocused = isSameDay(day, focused);
                  const blocked = outOfRange(day);
                  return (
                    <span role="gridcell" key={day.toISOString()} aria-selected={isSelected}>
                      <button
                        type="button"
                        data-day={format(day, ISO)}
                        tabIndex={isFocused ? 0 : -1}
                        disabled={blocked}
                        aria-label={format(day, 'EEEE d MMMM yyyy')}
                        aria-current={isSameDay(day, today) ? 'date' : undefined}
                        onClick={() => pick(day)}
                        className={cn(
                          'mx-auto flex h-9 w-9 items-center justify-center rounded-xs font-mono text-micro tabular-nums transition-colors pointer-coarse:h-10 pointer-coarse:w-10',
                          isSelected ? 'bg-ink text-canvas' : 'text-ink hover:bg-surface',
                          !inMonth && !isSelected && 'text-ink-muted',
                          isSameDay(day, today) && !isSelected && 'underline decoration-2 underline-offset-4',
                          blocked && 'cursor-not-allowed opacity-30 hover:bg-transparent',
                        )}
                      >
                        {format(day, 'd')}
                      </button>
                    </span>
                  );
                })}
              </div>
            ))}
          </div>
          <div className="mt-2 flex items-center justify-between border-t border-border pt-2">
            <button type="button" className="rounded-xs px-2 py-1.5 text-caption text-ink hover:bg-surface disabled:opacity-30"
              disabled={outOfRange(startOfDay(today))} onClick={() => pick(startOfDay(today))}>
              Today
            </button>
            {selected && (
              <button type="button" className="rounded-xs px-2 py-1.5 text-caption text-ink-muted hover:bg-surface hover:text-ink"
                onClick={() => { onChange(''); close(true); }}>
                Clear
              </button>
            )}
          </div>
        </div>,
        document.body,
      )}
    </div>
  );
}

function startOfDay(date: Date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}
