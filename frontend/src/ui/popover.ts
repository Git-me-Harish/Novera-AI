import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type RefObject } from 'react';

/**
 * Placement and dismissal for a popup anchored to a control (listbox,
 * suggestions, calendar). The popup is rendered in a portal with fixed
 * positioning so scroll containers and dialogs never clip it. It matches the
 * anchor's width (or `width`), flips above when there is no room below,
 * follows the anchor when the page scrolls or resizes (a phone keyboard
 * opening resizes the viewport), and closes on a press outside.
 */
export function usePopover({
  open,
  anchor,
  popup,
  onClose,
  width,
  align = 'start',
}: {
  open: boolean;
  anchor: RefObject<HTMLElement>;
  popup: RefObject<HTMLElement>;
  onClose: () => void;
  width?: number;
  align?: 'start' | 'end';
}): CSSProperties {
  const [style, setStyle] = useState<CSSProperties>({ position: 'fixed', top: -9999, left: -9999 });
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useLayoutEffect(() => {
    if (!open || !anchor.current) return;
    const place = () => {
      const el = anchor.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const viewport = window.visualViewport?.height ?? window.innerHeight;
      const w = Math.min(width ?? rect.width, window.innerWidth - 16);
      const height = popup.current?.offsetHeight ?? 0;
      const below = viewport - rect.bottom;
      const top = below < height + 12 && rect.top > below ? Math.max(8, rect.top - height - 6) : rect.bottom + 6;
      const left = align === 'end' ? rect.right - w : rect.left;
      setStyle({ position: 'fixed', top, left: Math.max(8, Math.min(left, window.innerWidth - w - 8)), width: w, zIndex: 60 });
    };
    place();
    // Content can change height after the first paint (filtering, month change).
    const observer = new ResizeObserver(place);
    if (popup.current) observer.observe(popup.current);
    window.addEventListener('scroll', place, true);
    window.addEventListener('resize', place);
    window.visualViewport?.addEventListener('resize', place);
    return () => {
      observer.disconnect();
      window.removeEventListener('scroll', place, true);
      window.removeEventListener('resize', place);
      window.visualViewport?.removeEventListener('resize', place);
    };
  }, [open, anchor, popup, width, align]);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: PointerEvent) => {
      const target = event.target;
      if (target instanceof Node && (popup.current?.contains(target) || anchor.current?.contains(target))) return;
      closeRef.current();
    };
    document.addEventListener('pointerdown', onDown, true);
    return () => document.removeEventListener('pointerdown', onDown, true);
  }, [open, anchor, popup]);

  return style;
}

/** Popup surface shared by listbox, suggestions and calendar (Design.md: bordered, no shadow). */
export const POPUP_SURFACE = 'animate-fade-in rounded-sm border border-border bg-canvas p-1';

/** One row in a listbox or suggestion list. */
export const OPTION_ROW =
  'flex min-h-10 cursor-pointer select-none items-center gap-2 rounded-xs px-3 text-caption text-ink pointer-coarse:min-h-11';
