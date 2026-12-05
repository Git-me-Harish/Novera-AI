import { useEffect, useState } from 'react';
import { cn } from './cn';

export function Spinner({ className, label = 'Loading' }: { className?: string; label?: string }) {
  return (
    <span
      role="status"
      aria-label={label}
      className={cn('inline-block h-5 w-5 animate-spin rounded-full border-2 border-border border-t-ink', className)}
    />
  );
}

/**
 * Working indicator for answers: a small grid pulsing in sequence, a label
 * and elapsed seconds, so a slow answer reads as progress, not a freeze.
 */
export function WorkingIndicator({ label = 'Working', startedAt, className }: { label?: string; startedAt?: number; className?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!startedAt) return;
    const timer = window.setInterval(() => setNow(Date.now()), 200);
    return () => window.clearInterval(timer);
  }, [startedAt]);
  const seconds = startedAt ? Math.max(0, (now - startedAt) / 1000) : null;
  return (
    <div className={cn('inline-flex items-center gap-3 text-caption text-ink-muted', className)} role="status" aria-live="polite">
      <span className="grid grid-cols-3 gap-[3px]" aria-hidden>
        {Array.from({ length: 9 }).map((_, i) => (
          <span key={i} className="h-[5px] w-[5px] rounded-[1px] bg-ink animate-pulse" style={{ animationDelay: `${((i % 3) + Math.floor(i / 3)) * 120}ms` }} />
        ))}
      </span>
      <span>{label}</span>
      {seconds !== null && <span className="font-mono tabular-nums text-micro">{seconds.toFixed(1)}s</span>}
    </div>
  );
}

export function PageLoader({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="flex min-h-[50vh] w-full items-center justify-center">
      <Spinner label={label} />
    </div>
  );
}
