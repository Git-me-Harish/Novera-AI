import {
  forwardRef,
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type InputHTMLAttributes,
  type KeyboardEvent,
} from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';
import { cn } from './cn';
import { OPTION_ROW, POPUP_SURFACE, usePopover } from './popover';

export interface ComboboxHandle {
  focus: () => void;
  /** Open the list showing every option (e.g. right after options load). */
  open: () => void;
}

const MAX_SHOWN = 200;

/** Splits `text` around the first case-insensitive match of `query`. */
function highlight(text: string, query: string) {
  const at = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1;
  if (at < 0) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark className="bg-transparent font-semibold text-ink">{text.slice(at, at + query.length)}</mark>
      {text.slice(at + query.length)}
    </>
  );
}

/**
 * Text input with suggestions in the design system (WAI-ARIA combobox with
 * list autocomplete), replacing the browser's datalist popup. Free text is
 * allowed; suggestions filter as the user types. Arrow keys move, Enter
 * picks, Escape closes.
 */
export const Combobox = forwardRef<ComboboxHandle, Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'list'> & {
  value: string;
  onValueChange: (value: string) => void;
  options: string[];
  /** Shown at the top of the list, e.g. "24 models". */
  listLabel?: string;
  /** Show options in the monospace face (identifiers such as model ids). */
  mono?: boolean;
}>(function Combobox({ value, onValueChange, options, listLabel, mono, className, onKeyDown: onKeyDownProp, ...inputProps }, ref) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState<string | null>(null); // null: show everything
  const [active, setActive] = useState(-1);
  const input = useRef<HTMLInputElement>(null);
  const wrapper = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const listId = useId();

  const matches = useMemo(() => {
    const q = (query ?? '').trim().toLowerCase();
    const found = q ? options.filter((o) => o.toLowerCase().includes(q)) : options;
    // Prefix matches first, then the rest in their original order.
    return q ? [...found.filter((o) => o.toLowerCase().startsWith(q)), ...found.filter((o) => !o.toLowerCase().startsWith(q))] : found;
  }, [options, query]);
  const shown = matches.slice(0, MAX_SHOWN);

  const close = useCallback(() => {
    setOpen(false);
    setQuery(null);
    setActive(-1);
  }, []);
  const style = usePopover({ open: open && options.length > 0, anchor: wrapper, popup: list, onClose: close });

  const showAll = useCallback(() => {
    if (!options.length) return;
    setQuery(null);
    setActive(Math.max(0, options.indexOf(value)));
    setOpen(true);
  }, [options, value]);

  useImperativeHandle(ref, () => ({
    focus: () => input.current?.focus(),
    open: () => {
      input.current?.focus();
      showAll();
    },
  }), [showAll]);

  useEffect(() => {
    if (!open || active < 0) return;
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [open, active]);

  const pick = (option: string) => {
    onValueChange(option);
    close();
    input.current?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    onKeyDownProp?.(event);
    if (event.defaultPrevented) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!open) return showAll();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      setActive((i) => (shown.length ? (i + step + shown.length) % shown.length : -1));
    } else if (event.key === 'Enter' && open && active >= 0 && shown[active]) {
      event.preventDefault();
      pick(shown[active]);
    } else if (event.key === 'Escape' && open) {
      event.preventDefault();
      event.stopPropagation(); // keep an enclosing dialog open
      close();
    } else if (event.key === 'Tab' && open) {
      close();
    }
  };

  const expanded = open && options.length > 0;

  return (
    <div ref={wrapper} className="relative">
      <input
        ref={input}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={expanded && active >= 0 && shown[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={value}
        onChange={(event) => {
          onValueChange(event.target.value);
          setQuery(event.target.value);
          setActive(-1);
          if (options.length) setOpen(true);
        }}
        onClick={() => !open && showAll()}
        onKeyDown={onKeyDown}
        className={cn(
          'h-control w-full rounded-xs border border-control bg-canvas px-3.5 text-body text-ink transition-colors duration-150',
          'hover:border-ink/70 focus:border-focus focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-focus/40',
          'disabled:cursor-not-allowed disabled:border-border disabled:bg-surface disabled:text-ink-muted aria-[invalid=true]:border-error pointer-coarse:h-12',
          options.length > 0 && 'pr-10',
          className,
        )}
        {...inputProps}
      />
      {options.length > 0 && (
        <button
          type="button"
          tabIndex={-1}
          aria-label={expanded ? 'Hide suggestions' : 'Show suggestions'}
          disabled={inputProps.disabled}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => (expanded ? close() : (input.current?.focus(), showAll()))}
          className="absolute right-1 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-xs text-ink-muted hover:text-ink"
        >
          <ChevronDown className={cn('h-4 w-4 transition-transform', expanded && 'rotate-180')} aria-hidden />
        </button>
      )}
      {expanded && createPortal(
        <div ref={list} style={style} className={POPUP_SURFACE} onMouseDown={(event) => event.preventDefault()}>
          {listLabel && <p className="px-3 pb-1 pt-1.5 font-mono text-label uppercase text-ink-muted">{listLabel}</p>}
          <ul id={listId} role="listbox" aria-label={listLabel ?? 'Suggestions'} className="max-h-72 overflow-y-auto overscroll-contain">
            {shown.length === 0 ? (
              <li className="px-3 py-2.5 text-caption text-ink-muted" role="presentation">No matches. You can still use what you typed.</li>
            ) : shown.map((option, index) => (
              <li
                key={option}
                id={`${listId}-${index}`}
                data-index={index}
                role="option"
                aria-selected={option === value}
                onMouseEnter={() => setActive(index)}
                onClick={() => pick(option)}
                className={cn(OPTION_ROW, mono && 'font-mono', index === active && 'bg-surface')}
              >
                <span className="min-w-0 flex-1 truncate" title={option}>{highlight(option, query ?? '')}</span>
                {option === value && <Check className="h-4 w-4 shrink-0" aria-hidden />}
              </li>
            ))}
          </ul>
          {matches.length > MAX_SHOWN && (
            <p className="px-3 pb-1.5 pt-1 text-micro text-ink-muted">Showing {MAX_SHOWN} of {matches.length}. Keep typing to narrow the list.</p>
          )}
        </div>,
        document.body,
      )}
    </div>
  );
});
