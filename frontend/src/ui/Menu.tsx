import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Check } from 'lucide-react';
import { cn } from './cn';

export interface MenuItem {
  label: ReactNode;
  icon?: ReactNode;
  onSelect: () => void;
  danger?: boolean;
  disabled?: boolean;
  /** A radio-style choice (e.g. theme); announced as checked/unchecked. */
  checked?: boolean;
  /** Draw a rule above this item. */
  separated?: boolean;
}

type TriggerProps = {
  onClick: () => void;
  'aria-haspopup': 'menu';
  'aria-expanded': boolean;
  'aria-controls': string;
  ref: (el: HTMLButtonElement | null) => void;
};

/**
 * Menu button (WAI-ARIA): opens with click/Enter/Space, arrows move, Escape
 * closes and returns focus to the trigger. Rendered in a portal with fixed
 * positioning so scroll containers never clip it; flips above the trigger
 * when there is no room below.
 */
export function Menu({ trigger, items, label, align = 'end', width = 224 }: {
  trigger: (props: TriggerProps) => ReactNode;
  items: MenuItem[];
  label: string;
  align?: 'start' | 'end';
  width?: number;
}) {
  const [open, setOpen] = useState(false);
  const [style, setStyle] = useState<CSSProperties>({});
  const menuId = useId();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useLayoutEffect(() => {
    if (!open || !triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const height = menuRef.current?.offsetHeight ?? 0;
    const below = window.innerHeight - rect.bottom;
    const top = below < height + 12 && rect.top > height + 12 ? rect.top - height - 6 : rect.bottom + 6;
    const left = align === 'end' ? rect.right - width : rect.left;
    setStyle({ top, left: Math.max(8, Math.min(left, window.innerWidth - width - 8)), width });
  }, [open, align, width]);

  useEffect(() => {
    if (!open) return;
    itemRefs.current.find((el) => el && !el.disabled)?.focus();
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!menuRef.current?.contains(target) && !triggerRef.current?.contains(target)) setOpen(false);
    };
    const onScroll = (event: Event) => {
      if (!menuRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onScroll);
    return () => {
      document.removeEventListener('mousedown', onDown);
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onScroll);
    };
  }, [open]);

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  const onKey = (event: KeyboardEvent) => {
    const enabled = itemRefs.current.filter((el): el is HTMLButtonElement => !!el && !el.disabled);
    const index = enabled.indexOf(document.activeElement as HTMLButtonElement);
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    } else if (event.key === 'ArrowDown') {
      event.preventDefault();
      enabled[(index + 1) % enabled.length]?.focus();
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      enabled[(index - 1 + enabled.length) % enabled.length]?.focus();
    } else if (event.key === 'Home') {
      event.preventDefault();
      enabled[0]?.focus();
    } else if (event.key === 'End') {
      event.preventDefault();
      enabled[enabled.length - 1]?.focus();
    } else if (event.key === 'Tab') {
      setOpen(false);
    }
  };

  return (
    <>
      {trigger({
        onClick: () => setOpen((v) => !v),
        'aria-haspopup': 'menu',
        'aria-expanded': open,
        'aria-controls': menuId,
        ref: (el) => { triggerRef.current = el; },
      })}
      {open && createPortal(
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={label}
          onKeyDown={onKey}
          style={style}
          className="fixed z-[60] rounded-sm border border-border bg-canvas p-1 animate-fade-in"
        >
          {items.map((item, i) => (
            <div key={i}>
              {item.separated && <div className="my-1 border-t border-border" role="separator" />}
              <button
                ref={(el) => { itemRefs.current[i] = el; }}
                role={item.checked === undefined ? 'menuitem' : 'menuitemradio'}
                aria-checked={item.checked}
                type="button"
                disabled={item.disabled}
                onClick={() => {
                  setOpen(false);
                  item.onSelect();
                }}
                className={cn(
                  'flex min-h-10 w-full items-center gap-3 rounded-xs px-3 text-left text-caption transition-colors',
                  'hover:bg-surface focus:bg-surface focus:outline-none disabled:opacity-45 disabled:hover:bg-transparent',
                  item.danger ? 'text-error' : 'text-ink',
                )}
              >
                {item.icon && <span className="inline-flex h-4 w-4 shrink-0" aria-hidden>{item.icon}</span>}
                <span className="flex-1">{item.label}</span>
                {item.checked && <Check className="h-4 w-4" aria-hidden />}
              </button>
            </div>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}
