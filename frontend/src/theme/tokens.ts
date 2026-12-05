/**
 * Design tokens for the Novera design system (docs/Design.md).
 *
 * Every themeable value lives here: the palette roles, the curated presets,
 * the self-hosted font catalogue, roundness and density. The backend enforces
 * the same contrast rules (app/services/branding/theme.py), and its tests use
 * the same default palettes, so the two cannot drift silently.
 */

export const PALETTE_ROLES = [
  'canvas', 'surface', 'ink', 'ink_muted', 'border', 'primary', 'on_primary',
  'accent', 'on_accent', 'link', 'band', 'on_band', 'focus',
] as const;
export type PaletteRole = (typeof PALETTE_ROLES)[number];
export type Palette = Record<PaletteRole, string>;

export const ROLE_LABELS: Record<PaletteRole, { label: string; hint: string }> = {
  canvas: { label: 'Page background', hint: 'The main surface. Design.md keeps it white.' },
  surface: { label: 'Card surface', hint: 'Cards, chips and quiet blocks (warm stone).' },
  ink: { label: 'Text', hint: 'Headings and body copy.' },
  ink_muted: { label: 'Secondary text', hint: 'Metadata, hints and captions.' },
  border: { label: 'Dividers', hint: 'Rules between rows and around cards.' },
  primary: { label: 'Primary button', hint: 'The single most important action on a screen.' },
  on_primary: { label: 'Primary button text', hint: 'Label on the primary button.' },
  accent: { label: 'Accent', hint: 'Small markers and category chips, never large fills.' },
  on_accent: { label: 'Accent text', hint: 'Text on accent chips.' },
  link: { label: 'Links', hint: 'Inline links and secondary emphasis.' },
  band: { label: 'Feature band', hint: 'Deep full-width sections (sign-in panel, overviews).' },
  on_band: { label: 'Feature band text', hint: 'Text on feature bands.' },
  focus: { label: 'Focus ring', hint: 'Keyboard focus outline.' },
};

/** Mirrors CONTRAST_RULES in app/services/branding/theme.py. */
export const CONTRAST_RULES: { fg: PaletteRole; bg: PaletteRole; min: number; label: string }[] = [
  { fg: 'ink', bg: 'canvas', min: 4.5, label: 'Text on the page' },
  { fg: 'ink', bg: 'surface', min: 4.5, label: 'Text on cards' },
  { fg: 'ink_muted', bg: 'canvas', min: 4.5, label: 'Secondary text on the page' },
  { fg: 'ink_muted', bg: 'surface', min: 4.5, label: 'Secondary text on cards' },
  { fg: 'on_primary', bg: 'primary', min: 4.5, label: 'Button label' },
  { fg: 'primary', bg: 'canvas', min: 3.0, label: 'Button against the page' },
  { fg: 'link', bg: 'canvas', min: 4.5, label: 'Links' },
  { fg: 'on_accent', bg: 'accent', min: 4.5, label: 'Text on accent chips' },
  { fg: 'on_band', bg: 'band', min: 4.5, label: 'Text on feature bands' },
  { fg: 'focus', bg: 'canvas', min: 3.0, label: 'Keyboard focus ring' },
];

/** docs/Design.md: white canvas, soft stone, near-black pill actions, deep green bands. */
export const DEFAULT_LIGHT: Palette = {
  canvas: '#ffffff', surface: '#eeece7', ink: '#212121', ink_muted: '#616161',
  border: '#d9d9dd', primary: '#17171c', on_primary: '#ffffff', accent: '#ff7759', on_accent: '#212121',
  link: '#1863dc', band: '#003c33', on_band: '#ffffff', focus: '#4c6ee6',
};

/** Derived from the system's own dark surfaces (near-black, deep green). */
export const DEFAULT_DARK: Palette = {
  canvas: '#111114', surface: '#1c1c21', ink: '#f2f2f4', ink_muted: '#b0b0bc',
  border: '#2e2e36', primary: '#f2f2f4', on_primary: '#17171c', accent: '#ff7759', on_accent: '#17171c',
  link: '#8fb0ff', band: '#0b3d35', on_band: '#ffffff', focus: '#8ea2f2',
};

/** Status colours are fixed: their meaning must not change per organization. */
export const STATUS = {
  light: { error: '#b30000', error_wash: '#fdecec', success: '#0d5c3f', success_wash: '#edfce9', warning: '#7a4a00', warning_wash: '#fff1ea' },
  dark: { error: '#ff8f8a', error_wash: '#3a1616', success: '#7fd9a8', success_wash: '#10291f', warning: '#ffc28a', warning_wash: '#33230f' },
} as const;

// ── Fonts (self-hosted via Fontsource; loaded on first use) ────────────────

export interface FontOption {
  id: string;
  label: string;
  family: string; // CSS family name registered by the package
  fallback: string;
  load: () => Promise<unknown>;
}

const SANS = "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Arial, sans-serif";
const SERIF = "ui-serif, Georgia, 'Times New Roman', serif";
const MONO = "ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace";

export const FONTS: Record<'display' | 'body' | 'mono', FontOption[]> = {
  display: [
    { id: 'space-grotesk', label: 'Space Grotesk', family: 'Space Grotesk Variable', fallback: SANS, load: () => import('@fontsource-variable/space-grotesk') },
    { id: 'inter', label: 'Inter', family: 'Inter Variable', fallback: SANS, load: () => import('@fontsource-variable/inter') },
    { id: 'manrope', label: 'Manrope', family: 'Manrope Variable', fallback: SANS, load: () => import('@fontsource-variable/manrope') },
    { id: 'sora', label: 'Sora', family: 'Sora Variable', fallback: SANS, load: () => import('@fontsource-variable/sora') },
    { id: 'dm-sans', label: 'DM Sans', family: 'DM Sans Variable', fallback: SANS, load: () => import('@fontsource-variable/dm-sans') },
    { id: 'ibm-plex-sans', label: 'IBM Plex Sans', family: 'IBM Plex Sans Variable', fallback: SANS, load: () => import('@fontsource-variable/ibm-plex-sans') },
    { id: 'fraunces', label: 'Fraunces (serif)', family: 'Fraunces Variable', fallback: SERIF, load: () => import('@fontsource-variable/fraunces') },
    { id: 'playfair-display', label: 'Playfair Display (serif)', family: 'Playfair Display Variable', fallback: SERIF, load: () => import('@fontsource-variable/playfair-display') },
  ],
  body: [
    { id: 'inter', label: 'Inter', family: 'Inter Variable', fallback: SANS, load: () => import('@fontsource-variable/inter') },
    { id: 'ibm-plex-sans', label: 'IBM Plex Sans', family: 'IBM Plex Sans Variable', fallback: SANS, load: () => import('@fontsource-variable/ibm-plex-sans') },
    { id: 'dm-sans', label: 'DM Sans', family: 'DM Sans Variable', fallback: SANS, load: () => import('@fontsource-variable/dm-sans') },
    { id: 'manrope', label: 'Manrope', family: 'Manrope Variable', fallback: SANS, load: () => import('@fontsource-variable/manrope') },
    { id: 'source-sans-3', label: 'Source Sans 3', family: 'Source Sans 3 Variable', fallback: SANS, load: () => import('@fontsource-variable/source-sans-3') },
    { id: 'nunito-sans', label: 'Nunito Sans', family: 'Nunito Sans Variable', fallback: SANS, load: () => import('@fontsource-variable/nunito-sans') },
    { id: 'space-grotesk', label: 'Space Grotesk', family: 'Space Grotesk Variable', fallback: SANS, load: () => import('@fontsource-variable/space-grotesk') },
  ],
  mono: [
    { id: 'ibm-plex-mono', label: 'IBM Plex Mono', family: 'IBM Plex Mono', fallback: MONO, load: () => Promise.all([import('@fontsource/ibm-plex-mono/400.css'), import('@fontsource/ibm-plex-mono/500.css')]) },
    { id: 'jetbrains-mono', label: 'JetBrains Mono', family: 'JetBrains Mono Variable', fallback: MONO, load: () => import('@fontsource-variable/jetbrains-mono') },
    { id: 'space-mono', label: 'Space Mono', family: 'Space Mono', fallback: MONO, load: () => import('@fontsource/space-mono/400.css') },
    { id: 'roboto-mono', label: 'Roboto Mono', family: 'Roboto Mono Variable', fallback: MONO, load: () => import('@fontsource-variable/roboto-mono') },
  ],
};

export function fontStack(kind: keyof typeof FONTS, id: string): string {
  const font = FONTS[kind].find((f) => f.id === id) ?? FONTS[kind][0];
  return `'${font.family}', ${font.fallback}`;
}

const loaded = new Map<string, Promise<unknown>>();
/** Load a font's files once; failures fall back to the system stack. */
export function loadFont(kind: keyof typeof FONTS, id: string): Promise<unknown> {
  const font = FONTS[kind].find((f) => f.id === id) ?? FONTS[kind][0];
  const key = `${kind}:${font.id}`;
  if (!loaded.has(key)) loaded.set(key, font.load().catch(() => undefined));
  return loaded.get(key)!;
}

// ── Shape, density, type scale ──────────────────────────────────────────────

export type Radius = 'sharp' | 'default' | 'round';
export type Density = 'compact' | 'comfortable' | 'spacious';
export type TypeScale = 'compact' | 'default' | 'large';

/** Design.md radii: xs 4 · sm 8 · md 16 · lg 22 · pill 32. "sharp"/"round" shift the scale. */
export const RADIUS: Record<Radius, { xs: number; sm: number; md: number; lg: number; pill: number }> = {
  sharp: { xs: 2, sm: 4, md: 8, lg: 12, pill: 8 },
  default: { xs: 4, sm: 8, md: 16, lg: 22, pill: 32 },
  round: { xs: 8, sm: 12, md: 20, lg: 28, pill: 9999 },
};

/** Control height and spacing multiplier. 44px stays the comfortable touch target. */
export const DENSITY: Record<Density, { control: number; space: number }> = {
  compact: { control: 36, space: 0.85 },
  comfortable: { control: 44, space: 1 },
  spacious: { control: 52, space: 1.15 },
};

export const TYPE_SCALE: Record<TypeScale, number> = { compact: 0.94, default: 1, large: 1.08 };

// ── Theme document (custom_settings.theme, version 2) ───────────────────────

export interface ThemeDoc {
  version: 2;
  preset: string | null;
  colors: Palette;
  typography: { display: string; body: string; mono: string; scale: TypeScale };
  radius: Radius;
  density: Density;
  dark: { enabled: boolean; default: 'light' | 'system'; colors: Palette | null };
  sign_in: { headline: string; subheadline: string; layout: 'split' | 'centered'; panel: 'band' | 'image' | 'plain'; image_url: string | null };
}

export const DEFAULT_THEME: ThemeDoc = {
  version: 2,
  preset: 'novera',
  colors: DEFAULT_LIGHT,
  typography: { display: 'space-grotesk', body: 'inter', mono: 'ibm-plex-mono', scale: 'default' },
  radius: 'default',
  density: 'comfortable',
  dark: { enabled: false, default: 'light', colors: null },
  sign_in: { headline: '', subheadline: '', layout: 'split', panel: 'band', image_url: null },
};

/** Curated starting points; each passes every contrast rule (checked in e2e). */
export const PRESETS: { id: string; label: string; description: string; colors: Palette }[] = [
  { id: 'novera', label: 'Novera', description: 'White canvas, stone cards, near-black actions, deep green bands.', colors: DEFAULT_LIGHT },
  {
    id: 'navy', label: 'Navy', description: 'Dark navy bands and actions for finance and security teams.',
    colors: { ...DEFAULT_LIGHT, surface: '#f1f5ff', primary: '#071829', band: '#071829', link: '#1556c4', accent: '#9fb7ff', on_accent: '#071829' },
  },
  {
    id: 'forest', label: 'Forest', description: 'Deep green actions on a pale green wash.',
    colors: { ...DEFAULT_LIGHT, surface: '#edfce9', primary: '#003c33', band: '#003c33', link: '#0b6b5a', ink_muted: '#4f5b57', accent: '#8fd9b6', on_accent: '#0b2620' },
  },
  {
    id: 'stone', label: 'Stone', description: 'Warm neutrals throughout, ink actions.',
    colors: { ...DEFAULT_LIGHT, canvas: '#fbfaf7', surface: '#eeece7', primary: '#2b2622', band: '#2b2622', border: '#dedad2', ink_muted: '#5e5853', link: '#7a3e12', accent: '#e8c9a8', on_accent: '#2b2622' },
  },
  {
    id: 'coral', label: 'Coral', description: 'Near-black actions with a stronger coral accent.',
    colors: { ...DEFAULT_LIGHT, surface: '#fff1ec', accent: '#ff7759', on_accent: '#1a1a1a', link: '#b23a1d', band: '#17171c' },
  },
];
