import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Wordmark } from '../brand/Wordmark';
import { LineArt } from '../brand/LineArt';
import { useAppearance } from '../../contexts/AppearanceContext';
import { getFullAssetUrl } from '../../utils/apiBase';
import { cn } from '../../ui';

export const DEFAULT_HEADLINE = 'Answers from your documents, with the evidence attached.';
export const DEFAULT_SUBHEADLINE = 'Every answer cites the passages it relies on, so your team can trust it and check it.';

/**
 * Sign-in family layout, driven by the organization's theme (sign_in):
 *  split     form on the white canvas, a feature panel beside it (laptop+)
 *  centered  a single form card on a stone page
 * The panel is a deep feature band, the organization's image, or plain stone.
 */
export function AuthLayout({ title, subtitle, children, footer }: {
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const { brand, theme } = useAppearance();
  const signIn = theme.sign_in;
  const headline = signIn.headline || DEFAULT_HEADLINE;
  const subheadline = signIn.subheadline || brand.tagline || DEFAULT_SUBHEADLINE;
  const year = new Date().getFullYear();

  const form = (
    <div className="w-full max-w-[420px]">
      <h1 className="font-display text-heading-xl text-ink text-balance">{title}</h1>
      {subtitle && <p className="mt-3 text-body-lg text-ink-muted text-pretty">{subtitle}</p>}
      <div className="mt-8">{children}</div>
      {footer && <div className="mt-8 border-t border-border pt-6 text-caption text-ink-muted">{footer}</div>}
    </div>
  );

  if (signIn.layout === 'centered') {
    return (
      <div className="flex min-h-dvh flex-col bg-surface px-4 py-8 sm:px-6">
        <header className="mx-auto flex w-full max-w-content items-center">
          <Link to="/login" className="hover:no-underline" aria-label={`${brand.appName} sign in`}><Wordmark /></Link>
        </header>
        <main className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-[520px] rounded-lg border border-border bg-canvas p-6 sm:p-10">
            <p className="mb-8 max-w-md font-display text-heading-md text-ink text-balance">{headline}</p>
            {form}
          </div>
        </main>
        <p className="text-center text-micro text-ink-muted">© {year} {brand.appName}</p>
      </div>
    );
  }

  return (
    <div className="flex min-h-dvh bg-canvas">
      <div className="flex min-w-0 flex-1 flex-col px-5 py-6 sm:px-10 sm:py-8 xl:px-16">
        <header>
          <Link to="/login" className="inline-flex hover:no-underline" aria-label={`${brand.appName} sign in`}>
            <Wordmark />
          </Link>
        </header>
        <main className="flex flex-1 items-start pb-10 pt-12 sm:items-center sm:py-10 lg:py-14">{form}</main>
        <p className="text-micro text-ink-muted">© {year} {brand.appName}</p>
      </div>

      <aside className="hidden w-[min(52%,880px)] shrink-0 p-4 lg:block" aria-hidden>
        <SignInPanel panel={signIn.panel} imageUrl={signIn.image_url} headline={headline} subheadline={subheadline} />
      </aside>
    </div>
  );
}

function SignInPanel({ panel, imageUrl, headline, subheadline }: { panel: 'band' | 'image' | 'plain'; imageUrl: string | null; headline: string; subheadline: string }) {
  const showImage = panel === 'image' && imageUrl;
  return (
    <div
      className={cn(
        'relative flex h-full flex-col justify-end overflow-hidden rounded-lg p-10 xl:p-14',
        panel === 'plain' ? 'bg-surface text-ink' : 'bg-band text-band-on',
      )}
    >
      {showImage ? (
        <>
          <img src={getFullAssetUrl(imageUrl)} alt="" className="absolute inset-0 h-full w-full object-cover" />
          {/* Legibility scrim: text stays readable on any photograph. */}
          <div className="absolute inset-0 bg-gradient-to-t from-[rgb(0_0_0/0.72)] via-[rgb(0_0_0/0.25)] to-transparent" />
        </>
      ) : (
        <LineArt className={cn('absolute -right-10 -top-10 h-[70%] w-auto', panel === 'plain' ? 'text-ink' : 'text-band-on')} />
      )}
      <div className={cn('relative max-w-xl', showImage && 'text-[rgb(255_255_255)]')}>
        <p className="font-display text-display-md text-balance">{headline}</p>
        <p className={cn('mt-6 max-w-md text-body-lg text-pretty', showImage ? 'text-[rgb(255_255_255/0.85)]' : panel === 'plain' ? 'text-ink-muted' : 'text-band-on/80')}>
          {subheadline}
        </p>
      </div>
    </div>
  );
}
