/**
 * Customization: a guarded theme editor. Organizations change every themeable
 * token (palette, fonts, shape, density, sign-in page, dark mode) through
 * curated controls, with a live preview, undo/redo and contrast checks. There
 * is no raw CSS: whatever is saved stays readable and on-system.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Eye, ImagePlus, Redo2, RotateCcw, Trash2, Undo2, Upload } from 'lucide-react';
import api, { errorMessage, type BrandAssetKind, type OrganizationBranding } from '../../services/api';
import { useAppearance } from '../../contexts/AppearanceContext';
import { useAuth } from '../../contexts/AuthContext';
import { autoFix, contrastIssues, deriveDark, normalizeTheme, type Mode } from '../../theme/engine';
import {
  DEFAULT_THEME, DENSITY, FONTS, PRESETS, RADIUS, loadFont, fontStack,
  type Density, type Palette, type PaletteRole, type Radius, type ThemeDoc, type TypeScale,
} from '../../theme/tokens';
import { getFullAssetUrl } from '../../utils/apiBase';
import { toast } from '../../utils/toast';
import {
  Button, Drawer, Field, IconButton, Input, MonoLabel, Notice, PageHeader, Segmented, Skeleton, Switch, Tabs, Textarea, cn,
} from '../../ui';
import { ContrastReport, PaletteEditor } from './customization/ColorEditor';
import { ThemePreview, type PreviewBrand } from './customization/ThemePreview';

// ── Draft state with undo/redo ──────────────────────────────────────────────

interface Draft {
  name: string;
  tagline: string;
  theme: ThemeDoc;
}

interface History {
  past: Draft[];
  present: Draft | null;
  future: Draft[];
  /** Consecutive edits with the same key (typing, dragging a picker) merge into one undo step. */
  key: string | null;
  at: number;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function useDraftHistory() {
  const [h, setH] = useState<History>({ past: [], present: null, future: [], key: null, at: 0 });
  const update = useCallback((fn: (d: Draft) => Draft, key?: string) => {
    setH((s) => {
      if (!s.present) return s;
      const next = fn(s.present);
      if (same(next, s.present)) return s;
      const now = Date.now();
      const merge = !!key && key === s.key && now - s.at < 1000;
      return { past: merge ? s.past : [...s.past, s.present].slice(-100), present: next, future: [], key: key ?? null, at: now };
    });
  }, []);
  const undo = useCallback(() => setH((s) => (s.past.length && s.present
    ? { past: s.past.slice(0, -1), present: s.past[s.past.length - 1], future: [s.present, ...s.future], key: null, at: 0 } : s)), []);
  const redo = useCallback(() => setH((s) => (s.future.length && s.present
    ? { past: [...s.past, s.present], present: s.future[0], future: s.future.slice(1), key: null, at: 0 } : s)), []);
  const reset = useCallback((d: Draft) => setH({ past: [], present: d, future: [], key: null, at: 0 }), []);
  return { draft: h.present, canUndo: h.past.length > 0, canRedo: h.future.length > 0, update, undo, redo, reset };
}

function draftFrom(record: OrganizationBranding): Draft {
  return {
    name: record.branding.app_name ?? '',
    tagline: record.branding.app_tagline ?? '',
    theme: normalizeTheme(record.advanced?.custom_settings?.theme, record.advanced?.custom_settings?.brand),
  };
}

// ── Small building blocks ───────────────────────────────────────────────────

type Section = 'brand' | 'colors' | 'type' | 'layout' | 'sign-in' | 'dark';
const SECTIONS: Section[] = ['brand', 'colors', 'type', 'layout', 'sign-in', 'dark'];

function Block({ title, description, children, className }: { title: string; description?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('border-t border-border pt-6', className)} aria-label={title}>
      <h2 className="font-display text-heading-sm text-ink">{title}</h2>
      {description && <p className="mt-1 max-w-reading text-caption text-ink-muted text-pretty">{description}</p>}
      <div className="mt-5">{children}</div>
    </section>
  );
}

interface Option<T extends string> {
  id: T;
  label: string;
  description?: string;
  visual?: ReactNode;
}

/** Radio cards built on native radios: arrow keys, labels and forms work for free. */
function OptionCards<T extends string>({ name, value, onChange, options, columns = 'sm:grid-cols-3', legend }: {
  name: string; value: T | null; onChange: (id: T) => void; options: Option<T>[]; columns?: string; legend: string;
}) {
  return (
    <fieldset>
      <legend className="sr-only">{legend}</legend>
      <div className={cn('grid gap-3', columns)}>
        {options.map((o) => (
          <label
            key={o.id}
            className={cn(
              'flex cursor-pointer flex-col gap-3 rounded-md border p-4 transition-colors',
              'has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus',
              value === o.id ? 'border-ink bg-canvas' : 'border-border bg-canvas hover:border-control',
            )}
          >
            <input type="radio" name={name} value={o.id} checked={value === o.id} onChange={() => onChange(o.id)} className="sr-only" />
            {o.visual}
            <span className="flex items-start justify-between gap-2">
              <span className="min-w-0">
                <span className="block text-caption font-medium text-ink">{o.label}</span>
                {o.description && <span className="mt-0.5 block text-micro text-ink-muted">{o.description}</span>}
              </span>
              <span
                className={cn('mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border', value === o.id ? 'border-ink' : 'border-control')}
                aria-hidden
              >
                {value === o.id && <span className="h-2 w-2 rounded-full bg-ink" />}
              </span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Swatches({ colors }: { colors: Palette }) {
  return (
    <span className="flex h-16 overflow-hidden rounded-sm border border-border" aria-hidden>
      <span className="flex flex-1 flex-col justify-between p-2" style={{ backgroundColor: colors.canvas }}>
        <span className="h-1.5 w-10 rounded-full" style={{ backgroundColor: colors.ink }} />
        <span className="h-4 w-12 rounded-full" style={{ backgroundColor: colors.primary }} />
      </span>
      <span className="w-6" style={{ backgroundColor: colors.surface }} />
      <span className="flex w-10 items-end p-1.5" style={{ backgroundColor: colors.band }}>
        <span className="h-2 w-2 rounded-full" style={{ backgroundColor: colors.accent }} />
      </span>
    </span>
  );
}

const MAX_ASSET_MB = 5;

function ImagePicker({ accept, busy, label, onPick }: { accept: string; busy: boolean; label: string; onPick: (file: File) => void }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <Button size="sm" variant="outline" leading={<Upload className="h-4 w-4" />} loading={busy} onClick={() => input.current?.click()}>
        {label}
      </Button>
      <input
        ref={input}
        type="file"
        accept={accept}
        className="sr-only"
        tabIndex={-1}
        aria-hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = '';
          if (!file) return;
          if (file.size > MAX_ASSET_MB * 1024 * 1024) toast.error(`Images must be under ${MAX_ASSET_MB} MB`);
          else onPick(file);
        }}
      />
    </>
  );
}

const ASSETS: { kind: BrandAssetKind; label: string; hint: string; accept: string; dark?: boolean; square?: boolean }[] = [
  { kind: 'light', label: 'Logo', hint: 'Replaces the name in the sidebar and on sign-in. A wide PNG or SVG with a transparent background, at least 56 px tall.', accept: '.png,.svg,.webp,.jpg,.jpeg' },
  { kind: 'dark', label: 'Logo on dark', hint: 'Light artwork for feature bands and dark mode. Optional: the logo above is used otherwise.', accept: '.png,.svg,.webp', dark: true },
  { kind: 'favicon', label: 'Browser icon', hint: 'Square, 32 × 32 px or larger. ICO, PNG or SVG.', accept: '.ico,.png,.svg', square: true },
];

// ── Page ────────────────────────────────────────────────────────────────────

export default function CustomizationPage() {
  // View-only support access reads the branding but cannot save it.
  const canChange = useAuth().can('settings.branding');
  const { refresh } = useAppearance();
  const [params, setParams] = useSearchParams();
  const section: Section = SECTIONS.includes(params.get('section') as Section) ? (params.get('section') as Section) : 'brand';
  const setSection = (next: Section) => setParams((p) => { p.set('section', next); return p; }, { replace: true });

  const [record, setRecord] = useState<OrganizationBranding | null>(null);
  const [baseline, setBaseline] = useState<Draft | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [busyAsset, setBusyAsset] = useState<BrandAssetKind | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewMode, setPreviewMode] = useState<Mode>('light');
  const [previewView, setPreviewView] = useState<'app' | 'sign-in'>('app');
  const { draft, canUndo, canRedo, update, undo, redo, reset } = useDraftHistory();

  const adopt = useCallback((next: OrganizationBranding) => {
    setRecord(next);
    const d = draftFrom(next);
    setBaseline(d);
    reset(d);
  }, [reset]);

  useEffect(() => {
    api.getBranding().then(adopt).catch((err) => setLoadError(errorMessage(err, 'Could not load customization')));
  }, [adopt]);

  // The preview follows the section being edited.
  useEffect(() => {
    if (section === 'sign-in') setPreviewView('sign-in');
    else if (section !== 'dark') setPreviewView('app');
    if (section === 'dark' && draft?.theme.dark.enabled) setPreviewMode('dark');
  }, [section]); // eslint-disable-line react-hooks/exhaustive-deps

  const darkEnabled = !!draft?.theme.dark.enabled;
  useEffect(() => { if (!darkEnabled) setPreviewMode('light'); }, [darkEnabled]);

  const dirty = !!draft && !!baseline && !same(draft, baseline);

  // Unsaved-changes guard for reloads and closing the tab.
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', onUnload);
    return () => window.removeEventListener('beforeunload', onUnload);
  }, [dirty]);

  // Undo/redo shortcuts, except while typing (fields keep their own undo).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (target.closest('input, textarea, select, [contenteditable="true"]')) return;
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'z' && e.key.toLowerCase() !== 'y') return;
      e.preventDefault();
      if (e.key.toLowerCase() === 'y' || e.shiftKey) redo(); else undo();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [undo, redo]);

  // Font cards show each face in itself.
  useEffect(() => {
    if (section !== 'type') return;
    (Object.keys(FONTS) as (keyof typeof FONTS)[]).forEach((kind) => FONTS[kind].forEach((f) => void loadFont(kind, f.id)));
  }, [section]);

  const theme = draft?.theme ?? DEFAULT_THEME;
  const setTheme = (fn: (t: ThemeDoc) => ThemeDoc, key?: string) => update((d) => ({ ...d, theme: fn(d.theme) }), key);
  const setColor = (role: PaletteRole, hex: string) =>
    setTheme((t) => ({ ...t, preset: null, colors: { ...t.colors, [role]: hex } }), `color:${role}`);
  const setDarkColor = (role: PaletteRole, hex: string) =>
    setTheme((t) => ({ ...t, dark: { ...t.dark, colors: { ...(t.dark.colors ?? deriveDark(t.colors)), [role]: hex } } }), `dark:${role}`);

  const lightIssues = useMemo(() => contrastIssues(theme.colors), [theme.colors]);
  const darkIssues = useMemo(() => (theme.dark.enabled && theme.dark.colors ? contrastIssues(theme.dark.colors) : []), [theme.dark]);
  const nameError = draft && !draft.name.trim() ? 'Enter a product name.' : null;
  const imageError = theme.sign_in.layout === 'split' && theme.sign_in.panel === 'image' && !theme.sign_in.image_url
    ? 'Upload an image, or choose another panel style.' : null;
  const problems = [
    nameError && { section: 'brand' as Section, text: nameError },
    lightIssues.length > 0 && { section: 'colors' as Section, text: `${lightIssues.length} colour pair${lightIssues.length === 1 ? ' is' : 's are'} hard to read` },
    imageError && { section: 'sign-in' as Section, text: imageError },
    darkIssues.length > 0 && { section: 'dark' as Section, text: `${darkIssues.length} dark colour pair${darkIssues.length === 1 ? ' is' : 's are'} hard to read` },
  ].filter(Boolean) as { section: Section; text: string }[];

  const save = async () => {
    if (!draft || !record || problems.length) return;
    setSaving(true);
    setSaveError(null);
    try {
      // custom_settings is replaced whole on the server: keep other keys.
      const custom = { ...(record.advanced?.custom_settings ?? {}), theme: draft.theme };
      const saved = await api.updateBranding({ app_name: draft.name.trim(), app_tagline: draft.tagline.trim(), custom_settings: custom });
      setRecord(saved);
      const next = draftFrom(saved);
      setBaseline(next);
      update(() => next);
      await refresh();
      toast.success('Customization saved. Everyone in your organization sees it now.');
    } catch (err) {
      setSaveError(errorMessage(err, 'Could not save customization'));
    } finally {
      setSaving(false);
    }
  };

  const discard = () => { if (baseline) update(() => baseline); };

  const resetToDefaults = () => {
    update((d) => ({ ...d, theme: { ...DEFAULT_THEME, sign_in: d.theme.sign_in } }));
    toast.withAction('Theme reset to the Novera defaults. Nothing is saved until you choose Save.', { label: 'Undo', onClick: undo });
  };

  const uploadAsset = async (kind: BrandAssetKind, file: File) => {
    setBusyAsset(kind);
    try {
      const next = await api.uploadBrandAsset(file, kind);
      setRecord((prev) => (prev ? { ...prev, branding: next.branding } : next));
      await refresh();
      toast.success('Image updated');
    } catch (err) {
      toast.error(errorMessage(err, 'Upload failed'));
    } finally {
      setBusyAsset(null);
    }
  };

  const removeAsset = async (kind: BrandAssetKind) => {
    setBusyAsset(kind);
    try {
      await api.deleteBrandAsset(kind);
      const key = kind === 'light' ? 'logo_url' : kind === 'dark' ? 'logo_dark_url' : 'favicon_url';
      setRecord((prev) => (prev ? { ...prev, branding: { ...prev.branding, [key]: null } } : prev));
      await refresh();
      toast.success('Image removed');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not remove the image'));
    } finally {
      setBusyAsset(null);
    }
  };

  const uploadSignInImage = async (file: File) => {
    setBusyAsset('sign_in');
    try {
      const url = await api.uploadSignInImage(file);
      setTheme((t) => ({ ...t, sign_in: { ...t.sign_in, image_url: url, panel: 'image', layout: 'split' } }));
      toast.success('Image uploaded. Save to publish it.');
    } catch (err) {
      toast.error(errorMessage(err, 'Upload failed'));
    } finally {
      setBusyAsset(null);
    }
  };

  const assetUrl = (kind: BrandAssetKind) =>
    kind === 'light' ? record?.branding.logo_url : kind === 'dark' ? record?.branding.logo_dark_url : record?.branding.favicon_url;

  const previewBrand: PreviewBrand = {
    name: draft?.name.trim() ?? '',
    tagline: draft?.tagline.trim() ?? '',
    logoUrl: record?.branding.logo_url ?? null,
    logoDarkUrl: record?.branding.logo_dark_url ?? null,
  };

  const preview = (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Segmented
          size="sm"
          label="Preview screen"
          value={previewView}
          onChange={setPreviewView}
          items={[{ id: 'app', label: 'Workspace' }, { id: 'sign-in', label: 'Sign-in' }]}
        />
        {darkEnabled && (
          <Segmented
            size="sm"
            label="Preview mode"
            value={previewMode}
            onChange={setPreviewMode}
            items={[{ id: 'light', label: 'Light' }, { id: 'dark', label: 'Dark' }]}
          />
        )}
      </div>
      <ThemePreview theme={theme} mode={previewMode} brand={previewBrand} view={previewView} />
      <p className="text-micro text-ink-muted">Unsaved changes show here first. Status colours (errors, success) stay fixed so their meaning never changes.</p>
    </div>
  );

  const tabCount = (s: Section) => problems.filter((p) => p.section === s).length || null;

  return (
    <div className="mx-auto w-full max-w-wide px-4 pt-8 sm:px-6 lg:px-10 lg:pt-12">
      <PageHeader
        eyebrow="Administration"
        title="Customization"
        description="Make the workspace yours: name, logo, colours, type, shape and the sign-in page. Every change is checked for readability before it can be saved."
        actions={draft && canChange && (
          <Button variant="outline" size="sm" leading={<RotateCcw className="h-4 w-4" />} onClick={resetToDefaults}>
            Reset to defaults
          </Button>
        )}
      />

      {loadError ? (
        <Notice tone="error" className="mt-8">{loadError}</Notice>
      ) : !draft ? (
        <div className="mt-8 grid gap-8 xl:grid-cols-[minmax(0,1fr)_28rem]">
          <div className="space-y-4"><Skeleton className="h-11" /><Skeleton className="h-72" /><Skeleton className="h-72" /></div>
          <Skeleton className="hidden h-[32rem] xl:block" />
        </div>
      ) : (
        <>
          <div className="mt-8 grid gap-10 xl:grid-cols-[minmax(0,1fr)_28rem]">
            <div className="min-w-0">
              <Tabs
                label="Customization sections"
                idPrefix="custom"
                value={section}
                onChange={setSection}
                items={[
                  { id: 'brand', label: 'Brand', count: tabCount('brand') },
                  { id: 'colors', label: 'Colours', count: tabCount('colors') },
                  { id: 'type', label: 'Typography' },
                  { id: 'layout', label: 'Shape & density' },
                  { id: 'sign-in', label: 'Sign-in page', count: tabCount('sign-in') },
                  { id: 'dark', label: 'Dark mode', count: tabCount('dark') },
                ]}
              />

              <div role="tabpanel" id={`custom-panel-${section}`} aria-labelledby={`custom-tab-${section}`} className="space-y-10 pb-12 pt-8 [&>section:first-child]:border-t-0 [&>section:first-child]:pt-0">
                {section === 'brand' && (
                  <>
                    <Block title="Name" description="Shown in the sidebar, on the sign-in page and in the browser tab.">
                      <div className="grid gap-5 lg:grid-cols-2">
                        <Field label="Product name" error={nameError}>
                          <Input value={draft.name} maxLength={60} onChange={(e) => update((d) => ({ ...d, name: e.target.value }), 'name')} />
                        </Field>
                        <Field label="Tagline" optional hint="One line under the headline on the sign-in page.">
                          <Input value={draft.tagline} maxLength={140} onChange={(e) => update((d) => ({ ...d, tagline: e.target.value }), 'tagline')} />
                        </Field>
                      </div>
                    </Block>
                    <Block title="Logos and icon" description="Saved as soon as you upload. PNG, SVG, WebP, JPG or ICO, up to 5 MB.">
                      <ul className="divide-y divide-border border-y border-border">
                        {ASSETS.map((a) => {
                          const url = assetUrl(a.kind);
                          return (
                            <li key={a.kind} className="flex flex-col gap-4 py-5 sm:flex-row sm:items-center">
                              <div className={cn('flex h-20 w-full shrink-0 items-center justify-center rounded-sm sm:w-44', a.dark ? 'bg-band' : 'border border-border bg-canvas')}>
                                {url ? (
                                  <img src={getFullAssetUrl(url)} alt={`Current ${a.label.toLowerCase()}`} className={cn('object-contain', a.square ? 'h-8 w-8' : 'max-h-12 max-w-[85%]')} />
                                ) : (
                                  <span className={cn('text-caption', a.dark ? 'text-band-on' : 'text-ink-muted')}>Not set</span>
                                )}
                              </div>
                              <div className="min-w-0 flex-1">
                                <p className="text-caption font-medium text-ink">{a.label}</p>
                                <p className="mt-0.5 text-micro text-ink-muted text-pretty">{a.hint}</p>
                                <div className="mt-3 flex flex-wrap gap-2">
                                  <ImagePicker accept={a.accept} busy={busyAsset === a.kind} label={url ? 'Replace' : 'Upload'} onPick={(f) => uploadAsset(a.kind, f)} />
                                  {url && (
                                    <Button size="sm" variant="ghost" leading={<Trash2 className="h-4 w-4" />} disabled={busyAsset === a.kind} onClick={() => removeAsset(a.kind)}>
                                      Remove
                                    </Button>
                                  )}
                                </div>
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    </Block>
                  </>
                )}

                {section === 'colors' && (
                  <>
                    <Block title="Start from a preset" description="Each preset passes every readability check. Choosing one replaces your colours; you can undo.">
                      <OptionCards
                        name="preset"
                        legend="Colour preset"
                        columns="grid-cols-1 xs:grid-cols-2 2xl:grid-cols-3"
                        value={theme.preset}
                        onChange={(id) => {
                          const preset = PRESETS.find((p) => p.id === id)!;
                          setTheme((t) => ({ ...t, preset: id, colors: preset.colors, dark: { ...t.dark, colors: null } }));
                        }}
                        options={PRESETS.map((p) => ({ id: p.id, label: p.label, description: p.description, visual: <Swatches colors={p.colors} /> }))}
                      />
                      {!theme.preset && <p className="mt-3 text-micro text-ink-muted">Custom colours: no preset selected.</p>}
                    </Block>
                    <Block title="Colours" description="Pick each role. Text and buttons are checked against their backgrounds as you go.">
                      <ContrastReport palette={theme.colors} onFix={() => setTheme((t) => ({ ...t, preset: null, colors: autoFix(t.colors) }))} />
                      <div className="mt-6"><PaletteEditor palette={theme.colors} onChange={setColor} /></div>
                    </Block>
                  </>
                )}

                {section === 'type' && (
                  <>
                    {(['display', 'body', 'mono'] as const).map((kind) => (
                      <Block
                        key={kind}
                        title={kind === 'display' ? 'Headings' : kind === 'body' ? 'Body text' : 'Labels and code'}
                        description={
                          kind === 'display' ? 'Page titles, large numbers and feature bands.'
                            : kind === 'body' ? 'Answers, forms and everything people read at length.'
                              : 'Small uppercase labels, IDs and code.'
                        }
                      >
                        <OptionCards
                          name={`font-${kind}`}
                          legend={`${kind} font`}
                          columns="grid-cols-1 xs:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4"
                          value={theme.typography[kind]}
                          onChange={(id) => setTheme((t) => ({ ...t, typography: { ...t.typography, [kind]: id } }))}
                          options={FONTS[kind].map((f) => ({
                            id: f.id,
                            label: f.label,
                            visual: (
                              <span
                                className={cn('block truncate text-ink', kind === 'display' ? 'text-heading-md' : kind === 'body' ? 'text-body' : 'text-caption uppercase')}
                                style={{ fontFamily: fontStack(kind, f.id) }}
                                aria-hidden
                              >
                                {kind === 'display' ? 'Ag Evidence' : kind === 'body' ? 'Answers you can verify.' : 'SOURCE 1 · P.14'}
                              </span>
                            ),
                          }))}
                        />
                      </Block>
                    ))}
                    <Block title="Text size" description="Scales every size in the type ramp together.">
                      <Segmented<TypeScale>
                        label="Text size"
                        value={theme.typography.scale}
                        onChange={(scale) => setTheme((t) => ({ ...t, typography: { ...t.typography, scale } }))}
                        items={[{ id: 'compact', label: 'Compact' }, { id: 'default', label: 'Default' }, { id: 'large', label: 'Large' }]}
                      />
                    </Block>
                  </>
                )}

                {section === 'layout' && (
                  <>
                    <Block title="Roundness" description="Corners of cards, fields and buttons.">
                      <OptionCards<Radius>
                        name="radius"
                        legend="Roundness"
                        value={theme.radius}
                        onChange={(radius) => setTheme((t) => ({ ...t, radius }))}
                        options={([['sharp', 'Sharp', 'Crisp, technical'], ['default', 'Balanced', 'The Novera default'], ['round', 'Round', 'Soft and friendly']] as const).map(([id, label, description]) => ({
                          id, label, description,
                          visual: (
                            <span className="flex h-16 items-end gap-2 border border-border bg-surface p-2.5" style={{ borderRadius: RADIUS[id].md }} aria-hidden>
                              <span className="h-6 w-16 bg-primary" style={{ borderRadius: RADIUS[id].pill }} />
                              <span className="h-6 flex-1 border border-control bg-canvas" style={{ borderRadius: RADIUS[id].sm }} />
                            </span>
                          ),
                        }))}
                      />
                    </Block>
                    <Block title="Density" description="Height of fields and buttons, and the space between things.">
                      <OptionCards<Density>
                        name="density"
                        legend="Density"
                        value={theme.density}
                        onChange={(density) => setTheme((t) => ({ ...t, density }))}
                        options={([['compact', 'Compact', 'More on screen'], ['comfortable', 'Comfortable', 'The default'], ['spacious', 'Spacious', 'Larger touch targets']] as const).map(([id, label, description]) => ({
                          id, label, description,
                          visual: (
                            <span className="flex h-16 items-center" aria-hidden>
                              <span className="w-full rounded-sm border border-control bg-canvas" style={{ height: DENSITY[id].control * 0.8 }} />
                            </span>
                          ),
                        }))}
                      />
                    </Block>
                  </>
                )}

                {section === 'sign-in' && (
                  <>
                    <Block title="Message" description="The first thing people read. Leave empty to use the default.">
                      <div className="space-y-5">
                        <Field label="Headline" optional hint={`${theme.sign_in.headline.length}/80`}>
                          <Input
                            value={theme.sign_in.headline}
                            maxLength={80}
                            placeholder="Answers from your documents, with the evidence attached."
                            onChange={(e) => setTheme((t) => ({ ...t, sign_in: { ...t.sign_in, headline: e.target.value } }), 'headline')}
                          />
                        </Field>
                        <Field label="Supporting line" optional hint={`${theme.sign_in.subheadline.length}/200 · falls back to your tagline`}>
                          <Textarea
                            rows={2}
                            value={theme.sign_in.subheadline}
                            maxLength={200}
                            onChange={(e) => setTheme((t) => ({ ...t, sign_in: { ...t.sign_in, subheadline: e.target.value } }), 'subheadline')}
                          />
                        </Field>
                      </div>
                    </Block>
                    <Block title="Layout">
                      <OptionCards
                        name="sign-in-layout"
                        legend="Sign-in layout"
                        columns="sm:grid-cols-2"
                        value={theme.sign_in.layout}
                        onChange={(layout) => setTheme((t) => ({ ...t, sign_in: { ...t.sign_in, layout } }))}
                        options={[
                          { id: 'split', label: 'Split', description: 'Form beside a feature panel on large screens.' },
                          { id: 'centered', label: 'Centred', description: 'A single card on a quiet background.' },
                        ]}
                      />
                    </Block>
                    {theme.sign_in.layout === 'split' && (
                      <Block title="Feature panel" description="Phones show the form only.">
                        <OptionCards
                          name="sign-in-panel"
                          legend="Feature panel"
                          value={theme.sign_in.panel}
                          onChange={(panel) => setTheme((t) => ({ ...t, sign_in: { ...t.sign_in, panel } }))}
                          options={[
                            { id: 'band', label: 'Brand band', description: 'Your band colour.' },
                            { id: 'image', label: 'Photograph', description: 'Darkened so text stays readable.' },
                            { id: 'plain', label: 'Quiet', description: 'Card surface colour.' },
                          ]}
                        />
                        {theme.sign_in.panel === 'image' && (
                          <div className="mt-5 flex flex-col gap-4 sm:flex-row sm:items-center">
                            <div className="flex h-24 w-full shrink-0 items-center justify-center overflow-hidden rounded-sm bg-surface sm:w-40">
                              {theme.sign_in.image_url
                                ? <img src={getFullAssetUrl(theme.sign_in.image_url)} alt="Sign-in image" className="h-full w-full object-cover" />
                                : <ImagePlus className="h-6 w-6 text-ink-muted" aria-hidden />}
                            </div>
                            <div className="space-y-2">
                              <p className="text-micro text-ink-muted">Landscape JPG, PNG or WebP, at least 1600 px wide, under 5 MB.</p>
                              <div className="flex flex-wrap gap-2">
                                <ImagePicker
                                  accept=".jpg,.jpeg,.png,.webp"
                                  busy={busyAsset === 'sign_in'}
                                  label={theme.sign_in.image_url ? 'Replace image' : 'Upload image'}
                                  onPick={uploadSignInImage}
                                />
                                {theme.sign_in.image_url && (
                                  <Button size="sm" variant="ghost" leading={<Trash2 className="h-4 w-4" />}
                                    onClick={() => setTheme((t) => ({ ...t, sign_in: { ...t.sign_in, image_url: null } }))}>
                                    Remove
                                  </Button>
                                )}
                              </div>
                              {imageError && <p className="text-micro text-error">{imageError}</p>}
                            </div>
                          </div>
                        )}
                      </Block>
                    )}
                  </>
                )}

                {section === 'dark' && (
                  <>
                    <Block title="Dark mode" description="Light is the primary look. Turn this on to let members switch to dark from their account menu.">
                      <Switch
                        checked={theme.dark.enabled}
                        onChange={(enabled) => {
                          setTheme((t) => ({ ...t, dark: { ...t.dark, enabled } }));
                          setPreviewMode(enabled ? 'dark' : 'light');
                        }}
                        label="Offer dark mode"
                        description="Members choose light, dark or match their device."
                      />
                    </Block>
                    {theme.dark.enabled && (
                      <>
                        <Block title="Default for members" description="Used until a member picks for themselves.">
                          <Segmented
                            label="Default mode"
                            value={theme.dark.default}
                            onChange={(value) => setTheme((t) => ({ ...t, dark: { ...t.dark, default: value } }))}
                            items={[{ id: 'light', label: 'Light' }, { id: 'system', label: 'Match device' }]}
                          />
                        </Block>
                        <Block title="Dark colours">
                          <OptionCards
                            name="dark-colors"
                            legend="Dark colours"
                            columns="sm:grid-cols-2"
                            value={theme.dark.colors ? 'custom' : 'derived'}
                            onChange={(choice) => setTheme((t) => ({ ...t, dark: { ...t.dark, colors: choice === 'custom' ? deriveDark(t.colors) : null } }))}
                            options={[
                              { id: 'derived', label: 'Generated', description: 'Built from your light colours and kept readable. Recommended.', visual: <Swatches colors={deriveDark(theme.colors)} /> },
                              { id: 'custom', label: 'Custom', description: 'Set every dark colour yourself.', visual: <Swatches colors={theme.dark.colors ?? deriveDark(theme.colors)} /> },
                            ]}
                          />
                          {theme.dark.colors && (
                            <div className="mt-6 space-y-6">
                              <ContrastReport
                                title="Dark readability"
                                palette={theme.dark.colors}
                                onFix={() => setTheme((t) => ({ ...t, dark: { ...t.dark, colors: autoFix(t.dark.colors ?? deriveDark(t.colors)) } }))}
                              />
                              <PaletteEditor palette={theme.dark.colors} onChange={setDarkColor} />
                            </div>
                          )}
                        </Block>
                      </>
                    )}
                  </>
                )}
              </div>
            </div>

            <aside aria-label="Live preview" className="hidden xl:block">
              <div className="sticky top-8 space-y-3 pb-8">
                <MonoLabel as="h2">Live preview</MonoLabel>
                {preview}
              </div>
            </aside>
          </div>

          {/* Save bar: always reachable, states what is pending and what blocks saving. */}
          {canChange ? (
            <div className="sticky bottom-0 z-20 -mx-4 border-t border-border bg-canvas px-4 py-3 sm:-mx-6 sm:px-6 lg:-mx-10 lg:px-10">
              {saveError && <Notice tone="error" className="mb-3">{saveError}</Notice>}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <div className="min-w-0 flex-1 basis-56" aria-live="polite">
                  {problems.length ? (
                    <p className="text-caption text-error">
                      {problems[0].text}.{' '}
                      <button type="button" className="font-medium underline" onClick={() => setSection(problems[0].section)}>Review</button>
                    </p>
                  ) : (
                    <p className="text-caption text-ink-muted">{dirty ? 'You have unsaved changes.' : 'All changes saved.'}</p>
                  )}
                </div>
                <div className="flex items-center gap-1">
                  <IconButton label="Undo" disabled={!canUndo} onClick={undo}><Undo2 className="h-4 w-4" /></IconButton>
                  <IconButton label="Redo" disabled={!canRedo} onClick={redo}><Redo2 className="h-4 w-4" /></IconButton>
                </div>
                <div className="flex flex-1 items-center justify-end gap-2 sm:flex-none">
                  <Button variant="outline" className="xl:hidden" leading={<Eye className="h-4 w-4" />} onClick={() => setPreviewOpen(true)}>
                    Preview
                  </Button>
                  <Button variant="ghost" disabled={!dirty || saving} onClick={discard}>Discard</Button>
                  <Button loading={saving} disabled={!dirty || problems.length > 0} onClick={save}>Save changes</Button>
                </div>
              </div>
            </div>
          ) : (
            <p className="sticky bottom-0 z-20 -mx-4 border-t border-border bg-canvas px-4 py-3 text-caption text-ink-muted sm:-mx-6 sm:px-6 lg:-mx-10 lg:px-10">
              View-only access: you can look at every setting, but changes are not saved.
            </p>
          )}

          <Drawer open={previewOpen} onClose={() => setPreviewOpen(false)} title="Live preview" description="How your unsaved changes look." width="lg">
            {preview}
          </Drawer>
        </>
      )}
    </div>
  );
}
