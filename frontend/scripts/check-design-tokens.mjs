#!/usr/bin/env node
/**
 * Fails when source uses classes outside the Novera design system
 * (docs/Design.md, tailwind.config.js): colours, type sizes, radii, font
 * families/weights that are not tokens, shadows, and hard-coded hex colours
 * in class names (except the few documented media-overlay values).
 *
 *   npm run check:tokens
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const ROOT = new URL('../src/', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');

const COLORS = new Set([
  'transparent', 'current', 'inherit',
  'canvas', 'surface', 'surface-strong', 'ink', 'ink-muted', 'border', 'control',
  'primary', 'primary-on', 'accent', 'accent-on', 'link', 'band', 'band-on', 'focus',
  'error', 'error-wash', 'success', 'success-wash', 'warning', 'warning-wash',
]);
const SIZES = new Set(['display-xl', 'display-lg', 'display-md', 'heading-xl', 'heading-lg', 'heading-md', 'heading-sm',
  'body-lg', 'body', 'button', 'caption', 'label', 'micro']);
const RADII = new Set(['none', 'xs', 'sm', 'md', 'lg', 'pill', 'full']);
const WEIGHTS = new Set(['normal', 'medium', 'semibold']);
const FAMILIES = new Set(['display', 'sans', 'mono']);
// Literal colours allowed in classes: the black/white legibility scrim over
// photographs on the sign-in panel and its fixed preview swatches.
const LITERALS = new Set(['rgb(0_0_0/0.72)', 'rgb(0_0_0/0.25)', 'rgb(255_255_255)', 'rgb(255_255_255/0.85)']);

const COLOR_UTILS = ['bg', 'text', 'border', 'border-t', 'border-b', 'border-l', 'border-r', 'border-x', 'border-y', 'ring',
  'outline', 'divide', 'from', 'via', 'to', 'fill', 'stroke', 'placeholder', 'accent', 'decoration', 'caret'];
const TEXT_NON_COLOR = new Set(['left', 'right', 'center', 'justify', 'start', 'end', 'wrap', 'nowrap', 'ellipsis', 'clip',
  'balance', 'pretty', 'base', 'xs', 'sm', 'lg', 'xl', '2xl', '3xl', '4xl', '5xl']);
const BORDER_NON_COLOR = new Set(['0', '2', '4', '8', 'solid', 'dashed', 'dotted', 'none', 'collapse', 'separate', 'x', 'y', 't', 'b', 'l', 'r']);

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) yield* files(path);
    else if (/\.(tsx?|jsx?)$/.test(name) && !name.endsWith('.d.ts')) yield path;
  }
}

const problems = [];
const report = (file, line, cls, why) => problems.push(`${relative(ROOT, file)}:${line}  ${cls}  (${why})`);

for (const file of files(ROOT)) {
  readFileSync(file, 'utf8').split(/\r?\n/).forEach((text, i) => {
    if (/^\s*(\/\/|\*|\/\*)/.test(text)) return;
    for (const raw of text.match(/[\w:/.[\]()#%_-]+/g) ?? []) {
      const cls = raw.split(':').pop();
      const bare = cls.replace(/^-/, '').replace(/\/[\d.]+$/, '').replace(/\/\[[^\]]+\]$/, '');
      if (/^shadow(-|$)/.test(bare) && bare !== 'shadow-none') report(file, i + 1, raw, 'shadows are not part of the system');
      if (/^dark:[a-z]/.test(raw)) report(file, i + 1, raw, 'use theme variables, not dark: variants');
      const arbitrary = /\[(#[0-9a-fA-F]{3,8}|rgb\([^\]]*\))\]/.exec(cls);
      if (arbitrary && !LITERALS.has(arbitrary[1]) && !arbitrary[1].includes('var(--c-')) report(file, i + 1, raw, 'hard-coded colour');
      let m = /^font-([a-z]+)$/.exec(bare);
      if (m && !FAMILIES.has(m[1]) && !WEIGHTS.has(m[1])) report(file, i + 1, raw, 'font not in the system');
      m = /^rounded(?:-[trbl]{1,2})?-([a-z0-9]+)$/.exec(bare);
      if (m && !RADII.has(m[1])) report(file, i + 1, raw, 'radius not in the scale');
      const util = [...COLOR_UTILS].sort((a, b) => b.length - a.length).find((u) => bare.startsWith(`${u}-`));
      if (util) {
        const value = bare.slice(util.length + 1);
        const skip =
          !value || value.startsWith('[') || /^\d/.test(value) || value.startsWith('opacity') ||
          (util === 'text' && (TEXT_NON_COLOR.has(value) || SIZES.has(value))) ||
          (util.startsWith('border') && BORDER_NON_COLOR.has(value)) ||
          (util === 'ring' && /^(offset|inset)/.test(value)) ||
          (util === 'outline' && /^(none|dashed|dotted|double|offset)/.test(value)) ||
          (util === 'decoration' && /^(solid|double|dotted|dashed|wavy|clone|slice)$/.test(value)) ||
          (['to', 'from', 'via'].includes(util) && value === 'transparent') ||
          (util === 'divide' && /^[xy]/.test(value)) ||
          (util === 'accent' && value === 'auto') ||
          (util === 'bg' && /^(gradient-|none$|cover$|contain$|center$|fixed$|clip-|origin-|no-repeat$|repeat)/.test(value));
        if (!skip && !COLORS.has(value)) report(file, i + 1, raw, 'colour not in the palette');
      }
      m = /^text-([a-z0-9-]+)$/.exec(bare);
      if (m && /^(xs|sm|base|lg|xl|\dxl)$/.test(m[1])) report(file, i + 1, raw, 'use the type scale');
    }
  });
}

if (problems.length) {
  console.log(problems.slice(0, 400).join('\n'));
  console.log(`\n${problems.length} off-system class${problems.length === 1 ? '' : 'es'}`);
  process.exit(1);
}
console.log('Design tokens: clean');
