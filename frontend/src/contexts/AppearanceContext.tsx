/**
 * The organization's brand and theme, applied to the whole app.
 *
 * Light is the primary theme. Dark exists only when the organization enables
 * it in Customization; then each member may choose light, dark or system
 * (the organization picks the default). The last resolved appearance is cached
 * so index.html can paint the right colours before React loads.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import api, { type OrganizationBranding } from '../services/api';
import { useAuth } from './AuthContext';
import { applyTheme, normalizeTheme, themeVariables, type Mode } from '../theme/engine';
import { DEFAULT_THEME, type ThemeDoc } from '../theme/tokens';
import { getFullAssetUrl } from '../utils/apiBase';

export type ModePreference = 'light' | 'dark' | 'system';

export interface Brand {
  appName: string;
  tagline: string | null;
  logoUrl: string | null;
  logoDarkUrl: string | null;
  faviconUrl: string | null;
}

export const DEFAULT_BRAND: Brand = { appName: 'Novera', tagline: null, logoUrl: null, logoDarkUrl: null, faviconUrl: null };

interface AppearanceValue {
  brand: Brand;
  theme: ThemeDoc;
  mode: Mode;
  preference: ModePreference;
  darkAvailable: boolean;
  setPreference: (preference: ModePreference) => void;
  /** Re-read branding after an admin saves changes. */
  refresh: () => Promise<void>;
  /** Raw server record, for the customization editor. */
  record: OrganizationBranding | null;
}

const PREFERENCE_KEY = 'novera:mode';
export const APPEARANCE_CACHE_KEY = 'novera:appearance';
const AppearanceContext = createContext<AppearanceValue | null>(null);

function readPreference(): ModePreference | null {
  try {
    const value = localStorage.getItem(PREFERENCE_KEY);
    return value === 'light' || value === 'dark' || value === 'system' ? value : null;
  } catch {
    return null;
  }
}

function brandFrom(record: OrganizationBranding | null): Brand {
  const b = record?.branding;
  return {
    appName: b?.app_name?.trim() || DEFAULT_BRAND.appName,
    tagline: b?.app_tagline?.trim() || null,
    logoUrl: b?.logo_url || null,
    logoDarkUrl: b?.logo_dark_url || null,
    faviconUrl: b?.favicon_url || null,
  };
}

const osDark = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches;

export function AppearanceProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [record, setRecord] = useState<OrganizationBranding | null>(null);
  const [preference, setPreferenceState] = useState<ModePreference | null>(readPreference);
  const [systemDark, setSystemDark] = useState(osDark);

  const refresh = useCallback(async () => {
    try {
      setRecord(await api.getCurrentCustomization());
    } catch {
      setRecord(null);
    }
  }, []);

  // Re-read when the signed-in organization changes.
  useEffect(() => { refresh(); }, [refresh, user?.id]);

  useEffect(() => {
    const query = window.matchMedia?.('(prefers-color-scheme: dark)');
    if (!query) return;
    const onChange = () => setSystemDark(query.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);

  const theme = useMemo(
    () => (record ? normalizeTheme(record.advanced?.custom_settings?.theme, record.advanced?.custom_settings?.brand) : DEFAULT_THEME),
    [record],
  );
  const brand = useMemo(() => brandFrom(record), [record]);
  const darkAvailable = theme.dark.enabled;
  const effectivePreference: ModePreference = darkAvailable ? preference ?? theme.dark.default : 'light';
  const mode: Mode = effectivePreference === 'dark' || (effectivePreference === 'system' && systemDark) ? 'dark' : 'light';

  useEffect(() => {
    const root = document.documentElement;
    applyTheme(root, theme, mode);
    document.title = brand.appName;
    const favicon = document.getElementById('app-favicon') as HTMLLinkElement | null;
    if (favicon) favicon.href = brand.faviconUrl ? getFullAssetUrl(brand.faviconUrl) : '/Novera.jpg';
    try {
      localStorage.setItem(APPEARANCE_CACHE_KEY, JSON.stringify({ mode, vars: themeVariables(theme, mode) }));
    } catch {
      /* storage unavailable: the next load paints defaults first */
    }
  }, [theme, mode, brand]);

  const setPreference = useCallback((next: ModePreference) => {
    setPreferenceState(next);
    try {
      localStorage.setItem(PREFERENCE_KEY, next);
    } catch {
      /* not persisted in private mode */
    }
  }, []);

  const value = useMemo<AppearanceValue>(
    () => ({ brand, theme, mode, preference: effectivePreference, darkAvailable, setPreference, refresh, record }),
    [brand, theme, mode, effectivePreference, darkAvailable, setPreference, refresh, record],
  );
  return <AppearanceContext.Provider value={value}>{children}</AppearanceContext.Provider>;
}

export function useAppearance(): AppearanceValue {
  const value = useContext(AppearanceContext);
  if (!value) throw new Error('useAppearance must be used inside AppearanceProvider');
  return value;
}
