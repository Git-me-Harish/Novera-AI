/**
 * Theme engine: validation, automatic contrast repair, dark derivation and
 * application as CSS variables (on :root, or on a preview element).
 */
import { contrastRatio, parseHex } from '../utils/color';
import {
  CONTRAST_RULES,
  DEFAULT_DARK,
  DEFAULT_THEME,
  DENSITY,
  PALETTE_ROLES,
  RADIUS,
  STATUS,
  TYPE_SCALE,
  fontStack,
  loadFont,
  type Palette,
  type PaletteRole,
  type ThemeDoc,
} from './tokens';

// ── Colour maths ────────────────────────────────────────────────────────────

const HEX6 = /^#[0-9a-f]{6}$/i;
export const isHex = (value: unknown): value is string => typeof value === 'string' && HEX6.test(value);

function toHsl(hex: string): [number, number, number] {
  const [r, g, b] = (parseHex(hex) ?? [0, 0, 0]).map((v) => v / 255);
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}

function fromHsl(h: number, s: number, l: number): string {
  const k = (n: number) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return '#' + [f(0), f(8), f(4)].map((v) => Math.round(v * 255).toString(16).padStart(2, '0')).join('');
}

export const channels = (hex: string) => (parseHex(hex) ?? [0, 0, 0]).join(' ');

// ── Validation & repair ─────────────────────────────────────────────────────

export interface ContrastIssue {
  fg: PaletteRole;
  bg: PaletteRole;
  label: string;
  ratio: number;
  min: number;
}

export function contrastIssues(palette: Palette): ContrastIssue[] {
  return CONTRAST_RULES.flatMap(({ fg, bg, min, label }) => {
    const ratio = contrastRatio(palette[fg], palette[bg]);
    return ratio >= min ? [] : [{ fg, bg, label, ratio, min }];
  });
}

/**
 * Nudge a colour's lightness (hue and saturation kept) until it reaches the
 * required contrast against ``against``. Moves towards whichever end of the
 * lightness range gives contrast, so a brand colour stays recognisable.
 */
export function adjustForContrast(color: string, against: string, min: number): string {
  if (contrastRatio(color, against) >= min) return color;
  const [h, s, l] = toHsl(color);
  const darker = toHsl(against)[2] > 0.5;
  for (let step = 1; step <= 100; step += 1) {
    const candidate = fromHsl(h, s, Math.max(0, Math.min(1, darker ? l - step / 100 : l + step / 100)));
    if (contrastRatio(candidate, against) >= min) return candidate;
  }
  return darker ? '#000000' : '#ffffff';
}

/** Fix every failing pair by moving the foreground; backgrounds are the author's choice. */
export function autoFix(palette: Palette): Palette {
  const next = { ...palette };
  // Two passes: fixing one pair can affect another sharing a foreground.
  for (let pass = 0; pass < 2; pass += 1) {
    for (const { fg, bg, min } of CONTRAST_RULES) {
      const others = CONTRAST_RULES.filter((r) => r.fg === fg && r.bg !== bg);
      let candidate = adjustForContrast(next[fg], next[bg], min);
      // Keep it valid against the other backgrounds it is used on.
      for (const other of others) candidate = adjustForContrast(candidate, next[other.bg], other.min);
      next[fg] = candidate;
    }
  }
  return next;
}

/**
 * A dark palette for a light one: dark neutral surfaces, the brand's own
 * primary/accent/band hues kept, then repaired to pass every rule.
 */
export function deriveDark(light: Palette): Palette {
  const [ph, ps] = toHsl(light.primary);
  const [lh, ls] = toHsl(light.link);
  const [bh, bs] = toHsl(light.band);
  const neutralPrimary = ps < 0.15;
  const draft: Palette = {
    ...DEFAULT_DARK,
    primary: neutralPrimary ? DEFAULT_DARK.primary : fromHsl(ph, Math.min(ps, 0.7), 0.72),
    on_primary: neutralPrimary ? DEFAULT_DARK.on_primary : '#111114',
    accent: light.accent,
    on_accent: '#17171c',
    link: fromHsl(lh, Math.min(ls, 0.8), 0.76),
    band: fromHsl(bh, Math.min(bs, 0.6), 0.16),
  };
  return autoFix(draft);
}

/** Server JSON (possibly older or partial) → a complete, valid theme. */
export function normalizeTheme(raw: unknown, legacyBrand?: { action_color?: string | null } | null): ThemeDoc {
  const input = (raw && typeof raw === 'object' ? raw : {}) as Partial<ThemeDoc>;
  const colors = { ...DEFAULT_THEME.colors };
  for (const role of PALETTE_ROLES) {
    const value = (input.colors as Partial<Palette> | undefined)?.[role];
    if (isHex(value)) colors[role] = value.toLowerCase();
  }
  // Phase 4 stored only a button colour; carry it over until a theme is saved.
  if (!input.colors && legacyBrand?.action_color && isHex(legacyBrand.action_color)) colors.primary = legacyBrand.action_color;
  const darkColors = input.dark?.colors && typeof input.dark.colors === 'object'
    ? Object.fromEntries(PALETTE_ROLES.map((r) => [r, isHex((input.dark!.colors as Palette)[r]) ? (input.dark!.colors as Palette)[r] : DEFAULT_DARK[r]])) as Palette
    : null;
  return {
    ...DEFAULT_THEME,
    ...input,
    version: 2,
    colors: autoFix(colors),
    typography: { ...DEFAULT_THEME.typography, ...(input.typography ?? {}) },
    dark: { ...DEFAULT_THEME.dark, ...(input.dark ?? {}), colors: darkColors ? autoFix(darkColors) : null },
    sign_in: { ...DEFAULT_THEME.sign_in, ...(input.sign_in ?? {}) },
  };
}

// ── Application ─────────────────────────────────────────────────────────────

export type Mode = 'light' | 'dark';

export function paletteFor(theme: ThemeDoc, mode: Mode): Palette {
  return mode === 'dark' ? theme.dark.colors ?? deriveDark(theme.colors) : theme.colors;
}

/** CSS custom properties for a theme in a mode. Colours are RGB channels for Tailwind alpha. */
export function themeVariables(theme: ThemeDoc, mode: Mode): Record<string, string> {
  const palette = paletteFor(theme, mode);
  const status = STATUS[mode];
  const radius = RADIUS[theme.radius] ?? RADIUS.default;
  const density = DENSITY[theme.density] ?? DENSITY.comfortable;
  const vars: Record<string, string> = {};
  for (const role of PALETTE_ROLES) vars[`--c-${role.replace('_', '-')}`] = channels(palette[role]);
  for (const [name, value] of Object.entries(status)) vars[`--c-${name.replace('_', '-')}`] = channels(value);
  // Derived: a stronger rule for form-control boundaries (3:1 non-text contrast).
  vars['--c-control'] = channels(adjustForContrast(palette.border, palette.canvas, 3));
  vars['--c-surface-strong'] = channels(mix(palette.surface, palette.ink, 0.06));
  vars['--font-display'] = fontStack('display', theme.typography.display);
  vars['--font-body'] = fontStack('body', theme.typography.body);
  vars['--font-mono'] = fontStack('mono', theme.typography.mono);
  vars['--type-scale'] = String(TYPE_SCALE[theme.typography.scale] ?? 1);
  vars['--radius-xs'] = `${radius.xs}px`;
  vars['--radius-sm'] = `${radius.sm}px`;
  vars['--radius-md'] = `${radius.md}px`;
  vars['--radius-lg'] = `${radius.lg}px`;
  vars['--radius-pill'] = `${radius.pill}px`;
  vars['--control-h'] = `${density.control}px`;
  vars['--space'] = String(density.space);
  return vars;
}

function mix(a: string, b: string, amount: number): string {
  const ca = parseHex(a) ?? [0, 0, 0];
  const cb = parseHex(b) ?? [0, 0, 0];
  return '#' + ca.map((v, i) => Math.round(v + (cb[i] - v) * amount).toString(16).padStart(2, '0')).join('');
}

export function applyTheme(element: HTMLElement, theme: ThemeDoc, mode: Mode): void {
  for (const [name, value] of Object.entries(themeVariables(theme, mode))) element.style.setProperty(name, value);
  element.dataset.mode = mode;
  void loadFont('display', theme.typography.display);
  void loadFont('body', theme.typography.body);
  void loadFont('mono', theme.typography.mono);
}
