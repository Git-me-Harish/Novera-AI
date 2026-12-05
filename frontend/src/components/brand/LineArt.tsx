import { cn } from '../../ui';

/**
 * Thin-line geometric illustration (Design.md capability art): concentric
 * arcs over a sparse grid. Decorative only; drawn in currentColor.
 */
export function LineArt({ className }: { className?: string }) {
  const arcs = [60, 100, 140, 180, 220, 260];
  return (
    <svg viewBox="0 0 400 400" fill="none" aria-hidden className={cn('pointer-events-none', className)}>
      <g stroke="currentColor" strokeWidth="1" opacity="0.18">
        {Array.from({ length: 9 }).map((_, i) => (
          <line key={`v${i}`} x1={i * 50} y1="0" x2={i * 50} y2="400" />
        ))}
        {Array.from({ length: 9 }).map((_, i) => (
          <line key={`h${i}`} x1="0" y1={i * 50} x2="400" y2={i * 50} />
        ))}
      </g>
      <g stroke="currentColor" strokeWidth="1.25" opacity="0.55">
        {arcs.map((r) => (
          <path key={r} d={`M ${400 - r} 400 A ${r} ${r} 0 0 1 400 ${400 - r}`} />
        ))}
      </g>
      <circle cx="400" cy="400" r="6" fill="currentColor" opacity="0.8" />
    </svg>
  );
}
