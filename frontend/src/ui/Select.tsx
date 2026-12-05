import {
  Children,
  Fragment,
  forwardRef,
  isValidElement,
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';
import { cn } from './cn';
import { OPTION_ROW, POPUP_SURFACE, usePopover } from './popover';

interface Option {
  value: string;
  label: ReactNode;
  text: string;
  disabled: boolean;
}

/** Collects `<option>` children (through fragments and arrays). */
function readOptions(children: ReactNode): Option[] {
  const options: Option[] = [];
  const visit = (node: ReactNode) => {
    Children.forEach(node, (child) => {
      if (!isValidElement(child)) return;
      if (child.type === Fragment) return visit((child.props as { children?: ReactNode }).children);
      if (child.type !== 'option') return;
      const props = (child as ReactElement<{ value?: string | number; children?: ReactNode; disabled?: boolean }>).props;
      const text = Children.toArray(props.children).filter((c) => typeof c === 'string' || typeof c === 'number').join('');
      options.push({ value: String(props.value ?? text), label: props.children, text, disabled: Boolean(props.disabled) });
    });
  };
  visit(children);
  return options;
}

export interface SelectProps {
  value: string;
  /** Called like a native select's change event, so `e.target.value` works. */
  onChange: (event: { target: { value: string } }) => void;
  children: ReactNode;
  id?: string;
  className?: string;
  disabled?: boolean;
  placeholder?: string;
  'aria-label'?: string;
  'aria-describedby'?: string;
  'aria-invalid'?: boolean;
}

/**
 * Select in the design system (WAI-ARIA select-only combobox). Takes
 * `<option>` children like a native select. Focus stays on the button while
 * the list is open; arrows, Home/End, PageUp/PageDown and typing a letter move
 * the highlight, Enter/Space choose, Escape and Tab close.
 */
export const Select = forwardRef<HTMLButtonElement, SelectProps>(function Select(
  { value, onChange, children, id, className, disabled, placeholder = 'Select…', ...aria },
  ref,
) {
  const options = useMemo(() => readOptions(children), [children]);
  const selectedIndex = options.findIndex((o) => o.value === value);
  const selected = selectedIndex >= 0 ? options[selectedIndex] : null;
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const typed = useRef({ text: '', at: 0 });
  const listId = useId();
  useImperativeHandle(ref, () => button.current as HTMLButtonElement);

  const close = useCallback(() => setOpen(false), []);
  const style = usePopover({ open, anchor: button, popup: list, onClose: close });

  const show = (index: number) => {
    setActive(index);
    setOpen(true);
  };

  useEffect(() => {
    if (!open || active < 0) return;
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [open, active]);

  const enabled = (from: number, step: number) => {
    for (let i = from; i >= 0 && i < options.length; i += step) if (!options[i].disabled) return i;
    return -1;
  };

  const choose = (index: number) => {
    const option = options[index];
    if (!option || option.disabled) return;
    setOpen(false);
    if (option.value !== value) onChange({ target: { value: option.value } });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const start = active >= 0 ? active : selectedIndex;
    const move = (next: number) => {
      event.preventDefault();
      if (next >= 0) show(next);
    };
    switch (event.key) {
      case 'ArrowDown':
        return move(open ? enabled(start + 1, 1) === -1 ? start : enabled(start + 1, 1) : enabled(Math.max(start, 0), 1));
      case 'ArrowUp':
        return move(open ? enabled(start - 1, -1) === -1 ? start : enabled(start - 1, -1) : enabled(Math.max(start, 0), 1));
      case 'Home':
        return open ? move(enabled(0, 1)) : undefined;
      case 'End':
        return open ? move(enabled(options.length - 1, -1)) : undefined;
      case 'PageDown':
        return open ? move(enabled(Math.min(options.length - 1, start + 10), -1)) : undefined;
      case 'PageUp':
        return open ? move(enabled(Math.max(0, start - 10), 1)) : undefined;
      case 'Enter':
      case ' ':
        event.preventDefault();
        if (open) choose(active);
        else show(selectedIndex >= 0 ? selectedIndex : enabled(0, 1));
        return;
      case 'Escape':
        if (open) {
          event.preventDefault();
          event.stopPropagation(); // keep an enclosing dialog open
          setOpen(false);
        }
        return;
      case 'Tab':
        if (open) setOpen(false);
        return;
      default:
        if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
          // Type-ahead: jump to the next option starting with the typed text.
          const now = Date.now();
          typed.current = { text: (now - typed.current.at < 600 ? typed.current.text : '') + event.key.toLowerCase(), at: now };
          const search = typed.current.text;
          const order = options.map((_, i) => (start + 1 + i) % options.length);
          const match = order.find((i) => !options[i].disabled && options[i].text.toLowerCase().startsWith(search))
            ?? order.find((i) => !options[i].disabled && options[i].text.toLowerCase().startsWith(search[0]));
          if (match !== undefined) {
            event.preventDefault();
            if (open) setActive(match);
            else choose(match);
          }
        }
    }
  };

  return (
    <>
      <button
        ref={button}
        id={id}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        aria-label={aria['aria-label']}
        aria-describedby={aria['aria-describedby']}
        aria-invalid={aria['aria-invalid']}
        disabled={disabled}
        onClick={() => (open ? setOpen(false) : show(selectedIndex >= 0 ? selectedIndex : enabled(0, 1)))}
        onKeyDown={onKeyDown}
        className={cn(
          'flex h-control w-full items-center justify-between gap-2 rounded-xs border border-control bg-canvas px-3.5 text-left text-body text-ink transition-colors duration-150',
          'hover:border-ink/70 focus:border-focus focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-focus/40',
          'disabled:cursor-not-allowed disabled:border-border disabled:bg-surface disabled:text-ink-muted aria-[invalid=true]:border-error pointer-coarse:h-12',
          open && 'border-focus',
          className,
        )}
      >
        <span className={cn('min-w-0 truncate', !selected && 'text-ink-muted')}>{selected ? selected.label : placeholder}</span>
        <ChevronDown className={cn('h-4 w-4 shrink-0 text-ink-muted transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && createPortal(
        <ul
          ref={list}
          id={listId}
          role="listbox"
          // Named like its button: an explicit label, or the field label it sits under.
          aria-label={aria['aria-label'] ?? button.current?.labels?.[0]?.textContent?.trim() ?? undefined}
          tabIndex={-1}
          style={{ ...style, minWidth: 160 }}
          className={cn(POPUP_SURFACE, 'max-h-72 overflow-y-auto overscroll-contain')}
          // Keep focus on the button while choosing with the pointer.
          onMouseDown={(event) => event.preventDefault()}
        >
          {options.map((option, index) => {
            const isSelected = index === selectedIndex;
            return (
              <li
                key={`${option.value}-${index}`}
                id={`${listId}-${index}`}
                data-index={index}
                role="option"
                aria-selected={isSelected}
                aria-disabled={option.disabled || undefined}
                onMouseEnter={() => !option.disabled && setActive(index)}
                onClick={() => choose(index)}
                className={cn(
                  OPTION_ROW,
                  index === active && 'bg-surface',
                  isSelected && 'font-medium',
                  option.disabled && 'cursor-not-allowed opacity-45',
                )}
              >
                <span className="min-w-0 flex-1 truncate">{option.label}</span>
                {isSelected && <Check className="h-4 w-4 shrink-0" aria-hidden />}
              </li>
            );
          })}
        </ul>,
        document.body,
      )}
    </>
  );
});
