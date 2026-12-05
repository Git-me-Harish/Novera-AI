import { useLayoutEffect, useRef } from 'react';
import { ArrowUp, FileText, MessageSquare, Plus, Search } from 'lucide-react';
import { applyTheme, type Mode } from '../../../theme/engine';
import type { ThemeDoc } from '../../../theme/tokens';
import { getFullAssetUrl } from '../../../utils/apiBase';
import { DEFAULT_HEADLINE, DEFAULT_SUBHEADLINE } from '../../../components/auth/AuthLayout';
import { cn } from '../../../ui';

export interface PreviewBrand {
  name: string;
  tagline: string;
  logoUrl: string | null;
  logoDarkUrl: string | null;
}

/**
 * A miniature of the product rendered with the draft theme. The theme's CSS
 * variables are set on this element only, so the rest of the editor keeps the
 * saved theme while the preview shows the unsaved one.
 */
export function ThemePreview({ theme, mode, brand, view }: { theme: ThemeDoc; mode: Mode; brand: PreviewBrand; view: 'app' | 'sign-in' }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (ref.current) applyTheme(ref.current, theme, mode);
  }, [theme, mode]);

  return (
    <div
      ref={ref}
      data-testid="theme-preview"
      className="overflow-hidden rounded-md border border-border bg-canvas font-sans text-ink"
      aria-label={view === 'app' ? 'Preview of the workspace' : 'Preview of the sign-in page'}
      role="img"
    >
      {view === 'app' ? <AppPreview brand={brand} mode={mode} /> : <SignInPreview theme={theme} brand={brand} mode={mode} />}
    </div>
  );
}

function Mark({ brand, mode, onBand = false, className }: { brand: PreviewBrand; mode: Mode; onBand?: boolean; className?: string }) {
  const logo = onBand || mode === 'dark' ? brand.logoDarkUrl || brand.logoUrl : brand.logoUrl;
  if (logo) return <img src={getFullAssetUrl(logo)} alt="" className={cn('h-5 w-auto max-w-[120px] object-contain object-left', className)} />;
  return (
    <span className={cn('truncate font-display text-body tracking-[-0.02em]', onBand ? 'text-band-on' : 'text-ink', className)}>
      {brand.name || 'Your product'}
    </span>
  );
}

function AppPreview({ brand, mode }: { brand: PreviewBrand; mode: Mode }) {
  return (
    <div className="flex min-h-[30rem]" aria-hidden>
      <div className="hidden w-36 shrink-0 flex-col gap-3 border-r border-border bg-canvas p-3 xs:flex">
        <Mark brand={brand} mode={mode} />
        <span className="inline-flex h-8 items-center justify-center gap-1 rounded-pill bg-primary text-micro text-primary-on">
          <Plus className="h-3.5 w-3.5" /> New chat
        </span>
        <span className="flex h-8 items-center gap-1.5 rounded-sm border border-control px-2 text-micro text-ink-muted">
          <Search className="h-3.5 w-3.5" /> Search
        </span>
        <p className="mono-label mt-2">Recent</p>
        <span className="flex items-center gap-1.5 rounded-sm bg-surface px-2 py-1.5 text-micro text-ink">
          <MessageSquare className="h-3.5 w-3.5 shrink-0" /> <span className="truncate">Collateral rules</span>
        </span>
        <span className="flex items-center gap-1.5 px-2 py-1.5 text-micro text-ink-muted">
          <MessageSquare className="h-3.5 w-3.5 shrink-0" /> <span className="truncate">Late payments</span>
        </span>
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 space-y-4 p-4">
          <div className="ml-auto w-fit max-w-[85%] rounded-md bg-surface px-3 py-2 text-caption text-ink">
            What collateral does a group loan need?
          </div>
          <div className="space-y-2 text-caption leading-relaxed text-ink">
            <p>
              Group loans need <strong className="font-medium">no physical collateral</strong>
              <sup className="ml-0.5 rounded-xs bg-accent px-1 text-micro text-accent-on">1</sup>. Members guarantee each other and meet weekly
              <sup className="ml-0.5 rounded-xs bg-accent px-1 text-micro text-accent-on">2</sup>.
            </p>
            <p className="text-ink-muted">
              Based on 2 sources · <span className="text-link underline">Lending Policy 2026</span>
            </p>
          </div>
          <div className="flex items-start gap-2 rounded-sm border border-border p-2.5">
            <FileText className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" />
            <div className="min-w-0">
              <p className="mono-label">Source 1 · p.14</p>
              <p className="truncate text-micro text-ink">Lending Policy 2026.pdf</p>
            </div>
          </div>
          <div className="rounded-md bg-band p-4 text-band-on">
            <p className="font-mono text-label uppercase opacity-80">This week</p>
            <p className="mt-1 font-display text-heading-md tracking-[-0.02em]">1,284 answers</p>
            <p className="text-micro opacity-80">97% with citations</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex h-8 items-center rounded-pill bg-primary px-3.5 text-micro text-primary-on">Primary</span>
            <span className="inline-flex h-8 items-center rounded-pill border border-ink/80 px-3.5 text-micro text-ink">Secondary</span>
            <span className="inline-flex h-6 items-center rounded-pill bg-accent px-2.5 font-mono text-label uppercase text-accent-on">Policy</span>
            <span className="rounded-xs outline outline-2 outline-offset-2 outline-focus px-1 text-micro text-ink">Focus</span>
          </div>
        </div>
        <div className="border-t border-border p-3">
          <div className="flex h-control items-center gap-2 rounded-md border border-control bg-canvas px-3 text-caption text-ink-muted">
            <span className="flex-1 truncate">Ask a question…</span>
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-primary text-primary-on">
              <ArrowUp className="h-4 w-4" />
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

function SignInPreview({ theme, brand, mode }: { theme: ThemeDoc; brand: PreviewBrand; mode: Mode }) {
  const { headline, subheadline, layout, panel, image_url } = theme.sign_in;
  const title = headline || DEFAULT_HEADLINE;
  const sub = subheadline || brand.tagline || DEFAULT_SUBHEADLINE;

  const form = (
    <div className="w-full space-y-2.5">
      <Mark brand={brand} mode={mode} />
      <p className="pt-2 font-display text-heading-sm tracking-[-0.02em] text-ink">Sign in</p>
      <div className="space-y-1">
        <p className="text-micro text-ink">Email</p>
        <div className="h-8 rounded-sm border border-control bg-canvas" />
      </div>
      <div className="space-y-1">
        <p className="text-micro text-ink">Password</p>
        <div className="h-8 rounded-sm border border-control bg-canvas" />
      </div>
      <div className="flex h-8 items-center justify-center rounded-pill bg-primary text-micro text-primary-on">Sign in</div>
      <p className="text-center text-micro text-ink-muted">Forgot your password?</p>
    </div>
  );

  if (layout === 'centered') {
    return (
      <div className="flex min-h-[30rem] items-center justify-center bg-surface p-6" aria-hidden>
        <div className="w-full max-w-[15rem] rounded-md border border-border bg-canvas p-5">{form}</div>
      </div>
    );
  }

  return (
    <div className="grid min-h-[30rem] grid-cols-[1fr_1.1fr]" aria-hidden>
      <div
        className={cn(
          'relative flex flex-col justify-end overflow-hidden p-4',
          panel === 'band' && 'bg-band text-band-on',
          panel === 'plain' && 'bg-surface text-ink',
          panel === 'image' && 'bg-band text-[rgb(255_255_255)]',
        )}
      >
        {panel === 'image' && image_url && (
          <>
            <img src={getFullAssetUrl(image_url)} alt="" className="absolute inset-0 h-full w-full object-cover" />
            <span className="absolute inset-0 bg-gradient-to-t from-[rgb(0_0_0/0.72)] to-[rgb(0_0_0/0.25)]" />
          </>
        )}
        <div className="relative space-y-1.5">
          <p className="font-display text-body leading-tight tracking-[-0.02em]">{title}</p>
          <p className="line-clamp-3 text-micro opacity-90">{sub}</p>
        </div>
      </div>
      <div className="flex items-center bg-canvas p-5">{form}</div>
    </div>
  );
}
