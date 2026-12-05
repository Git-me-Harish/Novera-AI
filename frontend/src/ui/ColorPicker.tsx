import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react';
import { createPortal } from 'react-dom';
import { cn } from './cn';
import { POPUP_SURFACE, usePopover } from './popover';

type Hsv = { h: number; s: number; v: number };

const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

export function hexToHsv(hex: string): Hsv {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  const n = m ? parseInt(m[1], 16) : 0;
  const r = ((n >> 16) & 255) / 255;
  const g = ((n >> 8) & 255) / 255;
  const b = (n & 255) / 255;
  const max = Math.max(r, g, b);
  const d = max - Math.min(r, g, b);
  let h = 0;
  if (d) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h = (h * 60 + 360) % 360;
  }
  return { h, s: max ? d / max : 0, v: max };
}

export function hsvToHex({ h, s, v }: Hsv): string {
  const f = (k: number) => {
    const x = (k + h / 60) % 6;
    return v - v * s * Math.max(0, Math.min(x, 4 - x, 1));
  };
  return '#' + [f(5), f(3), f(1)].map((c) => Math.round(c * 255).toString(16).padStart(2, '0')).join('');
}

/**
 * Colour swatch that opens a picker in the design system (saturation/
 * brightness area and hue slider), replacing the operating system's colour
 * dialog. Both parts are keyboard operable: arrows adjust by 1, Shift+arrows
 * by 10. The hex field next to the swatch remains the precise input.
 */
export function ColorPicker({ value, onChange, label, className }: {
  value: string;
  onChange: (hex: string) => void;
  label: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  // Hue is kept while dragging through greys, where the hex alone loses it.
  const [hsv, setHsv] = useState<Hsv>(() => hexToHsv(value));
  const swatch = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const hueBar = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (hsvToHex(hsv) !== value.toLowerCase()) setHsv(hexToHsv(value));
    // Only external changes resync; our own edits already match.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  const close = useCallback(() => setOpen(false), []);
  const style = usePopover({ open, anchor: swatch, popup: panel, onClose: close, width: 248 });

  const update = (next: Hsv) => {
    setHsv(next);
    onChange(hsvToHex(next));
  };

  const drag = (apply: (x: number, y: number) => void) => (event: ReactPointerEvent<HTMLDivElement>) => {
    const target = event.currentTarget;
    event.preventDefault();
    target.setPointerCapture(event.pointerId);
    target.focus();
    const at = (e: { clientX: number; clientY: number }) => {
      const rect = target.getBoundingClientRect();
      apply(clamp((e.clientX - rect.left) / rect.width, 0, 1), clamp((e.clientY - rect.top) / rect.height, 0, 1));
    };
    at(event);
    const move = (e: PointerEvent) => at(e);
    const up = () => {
      target.removeEventListener('pointermove', move);
      target.removeEventListener('pointerup', up);
    };
    target.addEventListener('pointermove', move);
    target.addEventListener('pointerup', up);
  };

  const onAreaKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = (event.shiftKey ? 10 : 1) / 100;
    const moves: Record<string, Partial<Hsv>> = {
      ArrowLeft: { s: clamp(hsv.s - step, 0, 1) },
      ArrowRight: { s: clamp(hsv.s + step, 0, 1) },
      ArrowUp: { v: clamp(hsv.v + step, 0, 1) },
      ArrowDown: { v: clamp(hsv.v - step, 0, 1) },
    };
    if (moves[event.key]) {
      event.preventDefault();
      update({ ...hsv, ...moves[event.key] });
    }
  };

  const onHueKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 10 : 1;
    const delta = event.key === 'ArrowRight' || event.key === 'ArrowUp' ? step : event.key === 'ArrowLeft' || event.key === 'ArrowDown' ? -step : 0;
    if (delta) {
      event.preventDefault();
      update({ ...hsv, h: clamp(hsv.h + delta, 0, 359) });
    }
  };

  const hueColor = hsvToHex({ h: hsv.h, s: 1, v: 1 });

  return (
    <>
      <button
        ref={swatch}
        type="button"
        aria-label={`${label} colour picker`}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={cn('h-11 w-11 shrink-0 rounded-sm border border-control bg-canvas p-1 transition-colors hover:border-ink/70', open && 'border-focus', className)}
      >
        <span className="block h-full w-full rounded-xs border border-border" style={{ backgroundColor: value }} />
      </button>
      {open && createPortal(
        <div
          ref={panel}
          role="dialog"
          aria-label={`${label} colour`}
          style={style}
          className={cn(POPUP_SURFACE, 'space-y-3 p-3')}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault();
              event.stopPropagation(); // keep an enclosing dialog open
              setOpen(false);
              swatch.current?.focus();
            }
          }}
        >
          <div
            ref={area}
            role="slider"
            tabIndex={0}
            aria-label="Saturation and brightness"
            aria-valuetext={`Saturation ${Math.round(hsv.s * 100)}%, brightness ${Math.round(hsv.v * 100)}%`}
            aria-valuenow={Math.round(hsv.s * 100)}
            aria-valuemin={0}
            aria-valuemax={100}
            onPointerDown={drag((x, y) => update({ ...hsv, s: x, v: 1 - y }))}
            onKeyDown={onAreaKey}
            className="relative h-36 w-full cursor-crosshair touch-none rounded-xs focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            style={{ backgroundColor: hueColor, backgroundImage: 'linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, transparent)' }}
          >
            <span
              aria-hidden
              className="pointer-events-none absolute h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-canvas outline outline-1 outline-ink/40"
              style={{ left: `${hsv.s * 100}%`, top: `${(1 - hsv.v) * 100}%`, backgroundColor: value }}
            />
          </div>
          <div
            ref={hueBar}
            role="slider"
            tabIndex={0}
            aria-label="Hue"
            aria-valuenow={Math.round(hsv.h)}
            aria-valuemin={0}
            aria-valuemax={359}
            onPointerDown={drag((x) => update({ ...hsv, h: Math.round(x * 359) }))}
            onKeyDown={onHueKey}
            className="relative h-3 w-full cursor-pointer touch-none rounded-pill focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            style={{ backgroundImage: 'linear-gradient(to right, #f00, #ff0, #0f0, #0ff, #00f, #f0f, #f00)' }}
          >
            <span
              aria-hidden
              className="pointer-events-none absolute top-1/2 h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-canvas outline outline-1 outline-ink/40"
              style={{ left: `${(hsv.h / 359) * 100}%`, backgroundColor: hueColor }}
            />
          </div>
          <p className="flex items-center justify-between font-mono text-micro uppercase text-ink-muted">
            <span>{label}</span>
            <span className="text-ink">{value}</span>
          </p>
        </div>,
        document.body,
      )}
    </>
  );
}
