/** @type {import('tailwindcss').Config} */
/*
 * Novera design system (docs/Design.md). Every colour, font, radius and the
 * control height come from CSS variables set by the theme engine
 * (src/theme/engine.ts), so an organization's theme restyles the whole app
 * without a rebuild. The default Tailwind palette is removed on purpose:
 * only semantic roles exist. There are no shadows (Design.md: depth comes
 * from surfaces, rules and radius).
 */
import plugin from 'tailwindcss/plugin';

const c = (name) => `rgb(var(--c-${name}) / <alpha-value>)`;
const scaled = (px) => `calc(${px / 16}rem * var(--type-scale, 1))`;

export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    screens: {
      // Design.md responsive table
      xs: '425px',
      sm: '640px',
      md: '768px',
      lg: '1024px',
      xl: '1440px',
      '2xl': '1920px',
    },
    colors: {
      transparent: 'transparent',
      current: 'currentColor',
      inherit: 'inherit',
      canvas: c('canvas'),
      surface: { DEFAULT: c('surface'), strong: c('surface-strong') },
      ink: { DEFAULT: c('ink'), muted: c('ink-muted') },
      border: c('border'),
      control: c('control'),
      primary: { DEFAULT: c('primary'), on: c('on-primary') },
      accent: { DEFAULT: c('accent'), on: c('on-accent') },
      link: c('link'),
      band: { DEFAULT: c('band'), on: c('on-band') },
      focus: c('focus'),
      error: { DEFAULT: c('error'), wash: c('error-wash') },
      success: { DEFAULT: c('success'), wash: c('success-wash') },
      warning: { DEFAULT: c('warning'), wash: c('warning-wash') },
    },
    fontFamily: {
      display: 'var(--font-display)',
      sans: 'var(--font-body)',
      mono: 'var(--font-mono)',
    },
    fontSize: {
      // [size, { lineHeight, letterSpacing }] — Design.md hierarchy, app-scaled
      'display-xl': [`clamp(2.75rem, 6vw, ${96 / 16}rem)`, { lineHeight: '1', letterSpacing: '-0.02em' }],
      'display-lg': [`clamp(2.25rem, 4.6vw, ${72 / 16}rem)`, { lineHeight: '1', letterSpacing: '-0.02em' }],
      'display-md': [`clamp(2rem, 3.6vw, ${60 / 16}rem)`, { lineHeight: '1.02', letterSpacing: '-0.02em' }],
      'heading-xl': [`clamp(1.875rem, 3vw, ${48 / 16}rem)`, { lineHeight: '1.1', letterSpacing: '-0.01em' }],
      'heading-lg': [scaled(32), { lineHeight: '1.2', letterSpacing: '-0.01em' }],
      'heading-md': [scaled(24), { lineHeight: '1.3', letterSpacing: '0' }],
      'heading-sm': [scaled(20), { lineHeight: '1.35', letterSpacing: '0' }],
      'body-lg': [scaled(18), { lineHeight: '1.5' }],
      body: [scaled(16), { lineHeight: '1.55' }],
      button: [scaled(14), { lineHeight: '1.7', letterSpacing: '0' }],
      caption: [scaled(14), { lineHeight: '1.45' }],
      label: [scaled(12), { lineHeight: '1.4', letterSpacing: '0.06em' }],
      micro: [scaled(12), { lineHeight: '1.4' }],
    },
    fontWeight: {
      normal: '400',
      medium: '500',
      semibold: '600',
    },
    borderRadius: {
      none: '0',
      xs: 'var(--radius-xs)',
      sm: 'var(--radius-sm)',
      md: 'var(--radius-md)',
      lg: 'var(--radius-lg)',
      pill: 'var(--radius-pill)',
      full: '9999px',
    },
    boxShadow: { none: 'none' },
    extend: {
      spacing: {
        section: '5rem',
        control: 'var(--control-h)',
      },
      height: { control: 'var(--control-h)' },
      minHeight: { control: 'var(--control-h)' },
      maxWidth: {
        reading: '46rem',
        content: '72rem',
        wide: '90rem',
      },
      transitionTimingFunction: { out: 'cubic-bezier(0.2, 0.8, 0.2, 1)' },
      keyframes: {
        'fade-in': { from: { opacity: '0' }, to: { opacity: '1' } },
        'rise-in': { from: { opacity: '0', transform: 'translateY(6px)' }, to: { opacity: '1', transform: 'none' } },
        'sheet-in': { from: { transform: 'translateY(100%)' }, to: { transform: 'none' } },
        'drawer-in': { from: { transform: 'translateX(-100%)' }, to: { transform: 'none' } },
        shimmer: { '100%': { transform: 'translateX(100%)' } },
        pulse: { '0%,100%': { opacity: '0.35' }, '50%': { opacity: '1' } },
      },
      animation: {
        'fade-in': 'fade-in 160ms ease-out',
        'rise-in': 'rise-in 200ms cubic-bezier(0.2,0.8,0.2,1)',
        'sheet-in': 'sheet-in 240ms cubic-bezier(0.2,0.8,0.2,1)',
        'drawer-in': 'drawer-in 220ms cubic-bezier(0.2,0.8,0.2,1)',
        shimmer: 'shimmer 1.4s infinite',
        pulse: 'pulse 1.2s ease-in-out infinite',
      },
    },
  },
  plugins: [
    plugin(({ addVariant }) => {
      addVariant('pointer-coarse', '@media (pointer: coarse)');
      addVariant('mode-dark', '[data-mode="dark"] &');
    }),
  ],
};
