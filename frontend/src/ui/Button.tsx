import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { cn } from './cn';
import { Spinner } from './Loader';

/**
 * Design.md actions:
 *  primary    near-black pill — the single most important action on a screen
 *  outline    1px pill outline — filters, secondary actions next to a primary
 *  quiet      text action with an underline on hover (button-secondary)
 *  ghost      neutral fill on hover — toolbars and rows
 *  danger     destructive confirmation
 */
export type ButtonVariant = 'primary' | 'outline' | 'quiet' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  leading?: ReactNode;
  trailing?: ReactNode;
  block?: boolean;
}

const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'rounded-pill bg-primary text-primary-on hover:bg-primary/90 active:bg-primary/80',
  outline: 'rounded-pill border border-ink/80 text-ink hover:bg-surface active:bg-surface-strong',
  quiet: 'rounded-xs text-ink underline-offset-4 decoration-1 hover:underline',
  ghost: 'rounded-sm text-ink hover:bg-surface active:bg-surface-strong',
  danger: 'rounded-pill bg-error text-canvas hover:bg-error/90 active:bg-error/80',
};

const SIZES: Record<ButtonSize, string> = {
  sm: 'min-h-9 px-3.5 gap-1.5 text-button',
  md: 'min-h-control px-5 gap-2 text-button',
  lg: 'min-h-12 px-6 gap-2 text-body',
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'primary', size = 'md', loading, leading, trailing, block, className, children, disabled, type = 'button', ...rest },
  ref,
) {
  const quiet = variant === 'quiet';
  // Filled actions turn into a quiet stone pill when unavailable (a faded
  // near-black reads as broken); while loading they keep their colour.
  const inactive = disabled && !loading;
  const filled = variant === 'primary' || variant === 'danger';
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        'relative inline-flex select-none items-center justify-center whitespace-nowrap font-medium transition-colors duration-150',
        'disabled:cursor-not-allowed',
        inactive && filled ? 'rounded-pill bg-surface-strong text-ink-muted' : VARIANTS[variant],
        inactive && !filled && 'opacity-45',
        quiet ? 'min-h-9 gap-1.5 px-0 text-button' : SIZES[size],
        'pointer-coarse:min-h-11',
        block && 'w-full',
        className,
      )}
      {...rest}
    >
      {loading && (
        <span className="absolute inset-0 flex items-center justify-center" aria-hidden>
          <Spinner className="h-4 w-4 border-current border-t-transparent" />
        </span>
      )}
      <span className={cn('inline-flex items-center justify-center gap-[inherit]', loading && 'invisible')}>
        {leading && <span className="-ml-0.5 inline-flex shrink-0" aria-hidden>{leading}</span>}
        {children}
        {trailing && <span className="-mr-0.5 inline-flex shrink-0" aria-hidden>{trailing}</span>}
      </span>
    </button>
  );
});

/** Icon-only button. ``label`` is required: it is the accessible name and tooltip. */
export const IconButton = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { label: string; size?: 'sm' | 'md'; tone?: 'ghost' | 'outline' | 'primary' | 'danger' }
>(function IconButton({ label, size = 'md', tone = 'ghost', className, children, type = 'button', ...rest }, ref) {
  return (
    <button
      ref={ref}
      type={type}
      aria-label={label}
      title={label}
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-full transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45',
        size === 'sm' ? 'h-8 w-8' : 'h-10 w-10',
        'pointer-coarse:h-11 pointer-coarse:w-11',
        tone === 'ghost' && 'text-ink hover:bg-surface active:bg-surface-strong',
        tone === 'outline' && 'border border-border text-ink hover:border-ink/60 hover:bg-surface',
        tone === 'primary' && 'bg-primary text-primary-on hover:bg-primary/90',
        tone === 'danger' && 'text-error hover:bg-error-wash',
        className,
      )}
      {...rest}
    >
      <span aria-hidden className="inline-flex">{children}</span>
    </button>
  );
});
