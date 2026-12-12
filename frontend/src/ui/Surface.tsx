import type { HTMLAttributes, ReactNode } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import { cn } from './cn';

/*
 * Surfaces (Design.md): flat, no shadows. Depth comes from alternating
 * surfaces, thin rules and radius. Many sections are not boxed at all.
 */

type CardTone = 'canvas' | 'surface' | 'band';

/** canvas: bordered white card · surface: warm stone card · band: deep feature band. */
export function Card({
  tone = 'canvas',
  padded = true,
  radius = 'sm',
  className,
  ...rest
}: HTMLAttributes<HTMLDivElement> & { tone?: CardTone; padded?: boolean; radius?: 'sm' | 'md' | 'lg' }) {
  return (
    <div
      className={cn(
        radius === 'sm' && 'rounded-sm',
        radius === 'md' && 'rounded-md',
        radius === 'lg' && 'rounded-lg',
        tone === 'canvas' && 'border border-border bg-canvas',
        tone === 'surface' && 'bg-surface',
        tone === 'band' && 'bg-band text-band-on',
        padded && 'p-5 sm:p-6',
        className,
      )}
      {...rest}
    />
  );
}

/** Uppercase technical marker (Design.md mono label). */
export function MonoLabel({ children, className, as: Tag = 'p' }: { children: ReactNode; className?: string; as?: 'p' | 'span' | 'h2' | 'h3' }) {
  return <Tag className={cn('mono-label', className)}>{children}</Tag>;
}

export type BadgeTone = 'neutral' | 'success' | 'warning' | 'error' | 'info' | 'accent' | 'outline';

const BADGE: Record<BadgeTone, string> = {
  neutral: 'bg-surface text-ink',
  success: 'bg-success-wash text-success',
  warning: 'bg-warning-wash text-warning',
  error: 'bg-error-wash text-error',
  info: 'bg-surface text-link',
  accent: 'bg-accent text-accent-on',
  outline: 'border border-border text-ink',
};

export function Badge({ tone = 'neutral', className, children }: { tone?: BadgeTone; className?: string; children: ReactNode }) {
  return (
    <span className={cn('inline-flex h-6 items-center gap-1 whitespace-nowrap rounded-full px-2.5 text-micro font-medium', BADGE[tone], className)}>
      {children}
    </span>
  );
}

/** Page title block: mono eyebrow, display heading, measured description, actions. */
export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  className,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn('flex flex-col gap-5 md:flex-row md:items-end md:justify-between', className)}>
      <div className="min-w-0 max-w-3xl">
        {eyebrow && <MonoLabel className="mb-3">{eyebrow}</MonoLabel>}
        <h1 className="font-display text-heading-xl text-ink text-balance">{title}</h1>
        {description && <p className="mt-3 text-body-lg text-ink-muted text-pretty">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** Section heading with an optional rule above (Design.md capability sections). */
export function SectionHeader({
  title,
  description,
  actions,
  rule = false,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  rule?: boolean;
  className?: string;
}) {
  return (
    <div className={cn('flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between', rule && 'border-t border-border pt-6', className)}>
      <div className="min-w-0">
        <h2 className="font-display text-heading-md text-ink">{title}</h2>
        {description && <p className="mt-1 text-caption text-ink-muted">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  children,
  action,
  className,
  titleAs: Title = 'p',
}: {
  icon?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
  /** The page's heading when the empty state is the whole page. */
  titleAs?: 'p' | 'h1' | 'h2';
}) {
  return (
    <div className={cn('flex flex-col items-center rounded-lg bg-surface px-6 py-14 text-center sm:py-20', className)}>
      {icon && <div className="mb-5 flex h-12 w-12 items-center justify-center rounded-full bg-canvas text-ink" aria-hidden>{icon}</div>}
      <Title className="font-display text-heading-md text-ink">{title}</Title>
      {children && <p className="mt-2 max-w-md text-body text-ink-muted text-pretty">{children}</p>}
      {action && <div className="mt-6 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('skeleton h-4', className)} aria-hidden />;
}

const NOTICE = {
  error: { box: 'bg-error-wash', icon: <AlertCircle className="h-5 w-5 text-error" />, role: 'alert' },
  warning: { box: 'bg-warning-wash', icon: <AlertTriangle className="h-5 w-5 text-warning" />, role: 'status' },
  info: { box: 'bg-surface', icon: <Info className="h-5 w-5 text-link" />, role: 'status' },
  success: { box: 'bg-success-wash', icon: <CheckCircle2 className="h-5 w-5 text-success" />, role: 'status' },
} as const;

export function Notice({
  tone = 'info',
  title,
  children,
  action,
  className,
}: {
  tone?: keyof typeof NOTICE;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  const style = NOTICE[tone];
  return (
    <div role={style.role} className={cn('flex gap-3 rounded-sm px-4 py-3.5', style.box, className)}>
      <span className="mt-0.5 shrink-0" aria-hidden>{style.icon}</span>
      <div className="min-w-0 flex-1 text-caption text-ink">
        {title && <p className="font-medium">{title}</p>}
        {children && <div className={cn(title && 'mt-0.5', 'text-pretty')}>{children}</div>}
        {action && <div className="mt-3 flex flex-wrap gap-2">{action}</div>}
      </div>
    </div>
  );
}

/** A labelled figure. Numbers use tabular digits so columns align. */
export function Stat({ label, value, hint, className }: { label: ReactNode; value: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <div className={cn('min-w-0', className)}>
      <dt className="mono-label">{label}</dt>
      <dd className="mt-2 font-display text-heading-lg tabular-nums text-ink">{value}</dd>
      {hint && <dd className="mt-1 text-caption text-ink-muted">{hint}</dd>}
    </div>
  );
}

export function Avatar({ name, src, size = 'md', className }: { name: string; src?: string | null; size?: 'sm' | 'md' | 'lg'; className?: string }) {
  const initials = name.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join('') || '?';
  const box = size === 'sm' ? 'h-8 w-8 text-micro' : size === 'lg' ? 'h-14 w-14 text-body-lg' : 'h-10 w-10 text-caption';
  if (src) return <img src={src} alt="" referrerPolicy="no-referrer" className={cn('shrink-0 rounded-full object-cover', box, className)} />;
  return (
    <span aria-hidden className={cn('inline-flex shrink-0 items-center justify-center rounded-full bg-surface-strong font-medium text-ink', box, className)}>
      {initials}
    </span>
  );
}
