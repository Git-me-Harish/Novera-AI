import { useAppearance } from '../../contexts/AppearanceContext';
import { getFullAssetUrl } from '../../utils/apiBase';
import { cn } from '../../ui';

/**
 * The organization's mark: its logo (the dark-theme logo on dark surfaces,
 * when provided), otherwise the product name set in the display face.
 */
export function Wordmark({ size = 'md', onBand = false, className }: { size?: 'sm' | 'md' | 'lg'; onBand?: boolean; className?: string }) {
  const { brand, mode } = useAppearance();
  const dark = onBand || mode === 'dark';
  const logo = dark ? brand.logoDarkUrl || brand.logoUrl : brand.logoUrl;
  const height = size === 'lg' ? 'h-10' : size === 'sm' ? 'h-6' : 'h-7';
  if (logo) {
    return <img src={getFullAssetUrl(logo)} alt={brand.appName} className={cn('w-auto max-w-[180px] object-contain object-left', height, className)} />;
  }
  return (
    <span
      className={cn(
        'font-display tracking-[-0.02em]',
        size === 'lg' ? 'text-heading-lg' : size === 'sm' ? 'text-body-lg' : 'text-heading-sm',
        onBand ? 'text-band-on' : 'text-ink',
        className,
      )}
    >
      {brand.appName}
    </span>
  );
}
