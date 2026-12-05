import { useEffect, useId, useState } from 'react';
import { Check, Wand2, X } from 'lucide-react';
import { contrastRatio } from '../../../utils/color';
import { isHex } from '../../../theme/engine';
import { CONTRAST_RULES, ROLE_LABELS, type Palette, type PaletteRole } from '../../../theme/tokens';
import { Button, MonoLabel, cn } from '../../../ui';

export const ROLE_GROUPS: { title: string; roles: PaletteRole[] }[] = [
  { title: 'Page', roles: ['canvas', 'surface', 'border'] },
  { title: 'Text', roles: ['ink', 'ink_muted', 'link'] },
  { title: 'Actions', roles: ['primary', 'on_primary', 'focus'] },
  { title: 'Bands and accents', roles: ['band', 'on_band', 'accent', 'on_accent'] },
];

/** One palette role: native colour picker plus a hex field that only commits valid values. */
function ColorRow({ role, value, onChange, failing }: { role: PaletteRole; value: string; onChange: (hex: string) => void; failing: boolean }) {
  const id = useId();
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const invalid = text !== value && !isHex(text.startsWith('#') ? text : `#${text}`);
  const { label, hint } = ROLE_LABELS[role];

  const commit = (raw: string) => {
    const next = (raw.startsWith('#') ? raw : `#${raw}`).toLowerCase();
    setText(raw);
    if (isHex(next)) onChange(next);
  };

  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 gap-y-1 py-3 sm:grid-cols-[auto_minmax(0,1fr)_8.5rem] sm:items-center">
      <input
        type="color"
        value={value}
        onChange={(e) => commit(e.target.value)}
        aria-label={`${label} colour picker`}
        className="row-span-2 h-11 w-11 cursor-pointer rounded-sm border border-control bg-canvas p-1 sm:row-span-1"
      />
      <div className="min-w-0">
        <label htmlFor={id} className="flex items-center gap-2 text-caption font-medium text-ink">
          {label}
          {failing && <span className="h-1.5 w-1.5 rounded-full bg-error" aria-label="has a contrast problem" />}
        </label>
        <p className="text-micro text-ink-muted">{hint}</p>
      </div>
      <div className="col-start-2 sm:col-start-3">
        <input
          id={id}
          value={text}
          onChange={(e) => commit(e.target.value.trim())}
          onBlur={() => setText(value)}
          maxLength={7}
          spellCheck={false}
          aria-invalid={invalid || undefined}
          className={cn(
            'h-9 w-full rounded-sm border bg-canvas px-2.5 font-mono text-caption uppercase text-ink',
            invalid ? 'border-error' : 'border-control',
          )}
        />
        {invalid && <p className="mt-1 text-micro text-error">Six hex digits, like #1a2b3c.</p>}
      </div>
    </div>
  );
}

export function PaletteEditor({ palette, onChange }: { palette: Palette; onChange: (role: PaletteRole, hex: string) => void }) {
  const failing = new Set(
    CONTRAST_RULES.filter((r) => contrastRatio(palette[r.fg], palette[r.bg]) < r.min).flatMap((r) => [r.fg]),
  );
  return (
    <div className="grid gap-x-10 lg:grid-cols-2">
      {ROLE_GROUPS.map((group) => (
        <section key={group.title} className="py-2" aria-label={group.title}>
          <MonoLabel as="h3" className="border-b border-border pb-2">{group.title}</MonoLabel>
          <div className="divide-y divide-border">
            {group.roles.map((role) => (
              <ColorRow key={role} role={role} value={palette[role]} failing={failing.has(role)} onChange={(hex) => onChange(role, hex)} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

/** Every readability rule with its live ratio, and a one-click repair. */
export function ContrastReport({ palette, onFix, title = 'Readability' }: { palette: Palette; onFix: () => void; title?: string }) {
  const rows = CONTRAST_RULES.map((rule) => ({ ...rule, ratio: contrastRatio(palette[rule.fg], palette[rule.bg]) }));
  const failures = rows.filter((r) => r.ratio < r.min).length;
  return (
    <section aria-label={title} className={cn('rounded-md p-4 sm:p-5', failures ? 'bg-error-wash' : 'bg-surface')}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <MonoLabel as="h3">{title}</MonoLabel>
          <p className="mt-1 text-caption text-ink" aria-live="polite">
            {failures
              ? `${failures} pair${failures === 1 ? '' : 's'} below the WCAG AA minimum. Fix them to save.`
              : 'Every pair meets WCAG AA contrast.'}
          </p>
        </div>
        {failures > 0 && (
          <Button size="sm" leading={<Wand2 className="h-4 w-4" />} onClick={onFix}>
            Fix automatically
          </Button>
        )}
      </div>
      <ul className="mt-4 grid gap-x-6 gap-y-2 sm:grid-cols-2">
        {rows.map((r) => {
          const ok = r.ratio >= r.min;
          return (
            <li key={`${r.fg}-${r.bg}`} className="flex items-center gap-2.5 text-caption">
              {/* Text pairs show sample text; non-text pairs (3:1) show the shape itself. */}
              <span
                className="flex h-7 w-10 shrink-0 items-center justify-center rounded-xs border border-border font-display text-caption"
                style={{ backgroundColor: palette[r.bg], color: palette[r.fg] }}
                aria-hidden
              >
                {r.min >= 4.5 ? 'Aa' : <span className="h-3 w-5 rounded-xs" style={{ backgroundColor: palette[r.fg] }} />}
              </span>
              <span className="min-w-0 flex-1 truncate text-ink">{r.label}</span>
              <span className="font-mono text-micro tabular-nums text-ink-muted">{r.ratio.toFixed(1)}:1</span>
              {ok
                ? <Check className="h-4 w-4 shrink-0 text-success" aria-label="passes" />
                : <X className="h-4 w-4 shrink-0 text-error" aria-label={`needs ${r.min}:1`} />}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
