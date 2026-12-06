/**
 * Per-book settings in an inspector sheet: languages, engine, preset, chunking, style prompt, the
 * quality stages (analysis with its style notes and "Run analysis now", checks, LLM review and its
 * scope), bilingual headings and the glossary. The output format, the PDF page size and the
 * e-reader options are chosen on the Export page. Saves `pipeline.yaml`
 * (`PUT /api/projects/{slug}/pipeline`) and the glossary (`PUT .../glossary`); the server's
 * validation errors appear next to their fields.
 *
 * The preset list is the presets with the app's `pipeline_defaults` applied, as the server does
 * when a book is added, so a book added as "Careful" shows "Careful" here.
 */
import { AlertCircle, Loader2, Sparkles } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Slider } from '@/components/ui/slider'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { EngineModelSelect } from '@/features/translate/EngineModelSelect'
import { getT, useT } from '@/i18n'
import { ApiError, api, reportError } from '@/lib/api/client'
import type { PipelineConfig, PresetOut, ProjectOut } from '@/lib/api/types'
import {
  applyPreset,
  cleanGlossary,
  clone,
  fieldId,
  glossaryPath,
  isFormField,
  mapFieldErrors,
  matchingPreset,
  presetsWithDefaults,
  sameData,
} from '@/lib/configForm'
import { formatDateTime } from '@/lib/format'
import { languageName } from '@/lib/languages'
import { cn } from '@/lib/utils'
import { PRESET_NAME } from '@/features/settings/labels'
import { useAppSettings } from '@/stores/appSettings'
import { useEngines } from '@/stores/engines'
import { GlossaryEditor } from './GlossaryEditor'
import { cellId, toRows, type GlossaryRow } from './glossaryRows'

interface Props {
  book: ProjectOut
  open: boolean
  onOpenChange: (open: boolean) => void
  /** A translation runs: the analysis must wait. */
  jobRunning: boolean
  /** After a save or an analysis, with the stored configuration. */
  onSaved: (config: PipelineConfig) => void
}

export function BookSettingsSheet({ book, open, onOpenChange, jobRunning, onSaved }: Props) {
  const t = useT().book.settings
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[34rem] gap-0 sm:max-w-[34rem]" aria-describedby="book-settings-description">
        <SheetHeader className="border-b border-border">
          <SheetTitle>{t.title}</SheetTitle>
          <SheetDescription id="book-settings-description">{t.description(book.title)}</SheetDescription>
        </SheetHeader>
        {/* Mounted while open: every opening starts from the saved settings. */}
        {open && <SettingsForm book={book} jobRunning={jobRunning} onSaved={onSaved} onClose={() => onOpenChange(false)} />}
      </SheetContent>
    </Sheet>
  )
}

interface Loaded {
  config: PipelineConfig
  saved: PipelineConfig
  rows: GlossaryRow[]
  savedGlossary: ReturnType<typeof cleanGlossary>
  presets: PresetOut[]
}

function SettingsForm({ book, jobRunning, onSaved, onClose }: { book: ProjectOut; jobRunning: boolean; onSaved: Props['onSaved']; onClose: () => void }) {
  const [form, setForm] = useState<Loaded | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [pickedPreset, setPreset] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [otherErrors, setOtherErrors] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [analyzing, setAnalyzing] = useState(false)
  const engines = useEngines((s) => s.engines)
  // Re-renders with the language: the preset names and the dates follow it.
  const tt = useT()
  const t = tt.book.settings
  const appSettings = useAppSettings((s) => s.settings)

  const load = async () => {
    const [pipeline, glossary, presets] = await Promise.all([
      api.pipeline(book.slug, { toast: false }),
      api.glossary(book.slug, { toast: false }),
      api.presets({ toast: false }).catch(() => [] as PresetOut[]),
    ])
    setForm({ config: clone(pipeline), saved: clone(pipeline), rows: toRows(glossary.entries), savedGlossary: cleanGlossary(glossary.entries), presets })
    return pipeline
  }

  // Load once per opening (the form is mounted while the sheet is open).
  const loadOnce = useRef(load)
  useEffect(() => {
    // eslint-disable-next-line react/set-state-in-effect
    loadOnce.current().catch((error: unknown) => setLoadError(error instanceof Error ? error.message : String(error)))
    // The app's pipeline defaults, which new books get over their preset.
    void useAppSettings.getState().load()
  }, [])

  if (loadError)
    return (
      <div role="alert" className="m-4 flex gap-2.5 rounded-lg border border-destructive/30 bg-destructive/8 px-3 py-2.5 text-[0.85rem]">
        <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" />
        <p>{t.loadFailed(loadError)}</p>
      </div>
    )
  if (!form)
    return (
      <div className="grid flex-1 place-items-center text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label={t.loading} />
      </div>
    )

  const { config, rows } = form
  const dirty = !sameData(config, form.saved) || !sameData(cleanGlossary(rows.map((r) => r.entry)), form.savedGlossary)
  const presets = presetsWithDefaults(form.presets, appSettings?.pipeline_defaults)
  const activePreset = matchingPreset(config, presets)
  // Until one is picked: the preset the saved settings match (the one the book was added with),
  // else the default one for new books.
  const defaultPreset = appSettings?.default_preset
  const preset =
    pickedPreset ??
    matchingPreset(form.saved, presets) ??
    (defaultPreset && presets.some((p) => p.name === defaultPreset) ? defaultPreset : (presets[0]?.name ?? ''))
  const engine = engines.find((e) => e.id === config.engine.id)
  const supportsEffort = engine?.capabilities.supports_effort ?? true
  const err = (path: string) => errors[path]

  /** Change the configuration with a draft function (on a copy). */
  const edit = (change: (draft: PipelineConfig) => void) =>
    setForm((f) => {
      if (!f) return f
      const draft = clone(f.config)
      change(draft)
      return { ...f, config: draft }
    })

  const showErrors = (error: unknown, scope: 'pipeline' | 'glossary') => {
    if (error instanceof ApiError && error.fields.length > 0) {
      const fields = scope === 'glossary' ? error.fields.map((f) => ({ ...f, path: glossaryPath(f.path) ?? f.path })) : error.fields
      const mapped = mapFieldErrors(fields, (path) => isFormField(path) || path.startsWith('glossary.'))
      setErrors(mapped.byField)
      setOtherErrors(mapped.other)
      toast.error(getT().book.settings.needsFixing)
      const first = Object.keys(mapped.byField)[0]
      if (first) {
        const match = /^glossary\.(\d+)\.(\w+)$/.exec(first)
        const id = match ? cellId(Number(match[1]), match[2]) : fieldId(first)
        requestAnimationFrame(() => document.getElementById(id)?.focus())
      }
    } else {
      reportError(error)
    }
  }

  const save = async () => {
    setSaving(true)
    setErrors({})
    setOtherErrors([])
    const entries = cleanGlossary(rows.map((r) => r.entry))
    let stored: PipelineConfig
    try {
      stored = await api.savePipeline(book.slug, config, { toast: false })
    } catch (error) {
      showErrors(error, 'pipeline')
      setSaving(false)
      return
    }
    setForm((f) => (f ? { ...f, config: clone(stored), saved: clone(stored) } : f))
    try {
      const glossary = await api.saveGlossary(book.slug, entries, { toast: false })
      setForm((f) => (f ? { ...f, rows: toRows(glossary.entries), savedGlossary: cleanGlossary(glossary.entries) } : f))
    } catch (error) {
      showErrors(error, 'glossary')
      setSaving(false)
      onSaved(stored)
      return
    }
    setSaving(false)
    onSaved(stored)
    const done = getT().book.settings
    toast(done.saved, { description: done.savedText })
  }

  const analyze = async () => {
    setAnalyzing(true)
    try {
      const result = await api.analyze(book.slug)
      const pipeline = await load()
      onSaved(pipeline)
      const done = getT().book.settings
      toast(done.analysisDone(result.added.length), {
        description: result.style_notes ? done.styleNotesUpdated : done.proposed(result.proposed),
      })
    } catch {
      // The toast carries the server's message (rate limit, sign-in, a running job, ...).
    } finally {
      setAnalyzing(false)
    }
  }

  const applySelectedPreset = () => {
    const chosen = presets.find((p) => p.name === preset)
    if (!chosen) return
    setForm((f) => (f ? { ...f, config: applyPreset(f.config, chosen) } : f))
    const done = getT().book.settings
    toast(done.presetApplied(PRESET_NAME[chosen.name] ?? chosen.name), { description: done.presetAppliedText })
  }

  const translate = config.stages.translate
  const review = config.stages.review
  const analyzeStage = config.stages.analyze

  return (
    <>
      <form
        id="book-settings-form"
        className="flex-1 space-y-8 overflow-y-auto px-4 py-5"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <Section title={t.sections.languages}>
          <Field
            label={t.translateFrom}
            path="source_language"
            error={err('source_language')}
            hint={book.book_language ? t.bookSays(languageName(book.book_language)) : t.leaveDetect}
            inline
          >
            <LanguageSelect
              id={fieldId('source_language')}
              value={config.source_language}
              onChange={(v) => edit((d) => void (d.source_language = v))}
              allowAuto
            />
          </Field>
          <Field label={t.translateInto} path="target_language" error={err('target_language')} inline>
            <LanguageSelect id={fieldId('target_language')} value={config.target_language} onChange={(v) => edit((d) => void (d.target_language = v))} />
          </Field>
        </Section>

        <Section title={t.sections.engine}>
          <Field label={t.engineAndModel} path="engine.model" error={err('engine.id') ?? err('engine.model')}>
            <EngineModelSelect
              id={fieldId('engine.model')}
              className="w-full"
              engine={config.engine.id}
              model={config.engine.model}
              onChange={(id, model) =>
                edit((d) => {
                  d.engine.id = id
                  d.engine.model = model
                })
              }
            />
          </Field>
          <Field
            label={t.effort}
            path="engine.effort"
            error={err('engine.effort')}
            hint={supportsEffort ? t.effortHint : t.noEffort(engine?.display_name ?? t.thisEngine)}
            inline
          >
            <Segmented
              aria-label={t.effort}
              value={config.engine.effort}
              disabled={!supportsEffort}
              onValueChange={(v) => edit((d) => void (d.engine.effort = v))}
              items={[
                { value: 'low', label: t.efforts.low },
                { value: 'medium', label: t.efforts.medium },
                { value: 'high', label: t.efforts.high },
              ]}
            />
          </Field>
          <Field label={t.parallel} path="engine.concurrency" error={err('engine.concurrency')} hint={t.parallelHint}>
            <div className="flex items-center gap-3">
              <Slider
                id={fieldId('engine.concurrency')}
                className="flex-1"
                aria-label={t.parallel}
                min={1}
                max={16}
                step={1}
                value={[config.engine.concurrency]}
                onValueChange={([v]) => edit((d) => void (d.engine.concurrency = v))}
              />
              <span className="w-6 text-right text-sm text-muted-foreground tabular">{config.engine.concurrency}</span>
            </div>
          </Field>
        </Section>

        <Section title={t.sections.translation}>
          {form.presets.length > 0 && (
            <div className="space-y-2">
              <Label htmlFor="book-preset">{t.preset}</Label>
              <div className="flex gap-2">
                <Select value={preset} onValueChange={setPreset}>
                  <SelectTrigger id="book-preset" className="flex-1">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent position="popper">
                    {presets.map((p) => (
                      <SelectItem key={p.name} value={p.name}>
                        {PRESET_NAME[p.name] ?? p.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button type="button" variant="outline" onClick={applySelectedPreset} disabled={!preset}>
                  {t.applyPreset}
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                {activePreset ? t.matchesPreset(PRESET_NAME[activePreset] ?? activePreset) : t.custom} {t.applyKeeps}
              </p>
            </div>
          )}
          <div className="grid grid-cols-2 gap-4">
            <Field label={t.chunkSize} path="stages.translate.chunk_tokens" error={err('stages.translate.chunk_tokens')} hint={t.chunkHint}>
              <NumberInput
                id={fieldId('stages.translate.chunk_tokens')}
                value={translate.chunk_tokens}
                min={1}
                step={100}
                invalid={!!err('stages.translate.chunk_tokens')}
                onChange={(v) => edit((d) => void (d.stages.translate.chunk_tokens = v))}
              />
            </Field>
            <Field
              label={t.context}
              path="stages.translate.context.previous_blocks"
              error={err('stages.translate.context.previous_blocks')}
              hint={t.contextHint}
            >
              <NumberInput
                id={fieldId('stages.translate.context.previous_blocks')}
                value={translate.context.previous_blocks}
                min={0}
                max={50}
                invalid={!!err('stages.translate.context.previous_blocks')}
                onChange={(v) => edit((d) => void (d.stages.translate.context.previous_blocks = v))}
              />
            </Field>
          </div>
          {book.output_formats.includes('bilingual-epub') && (
            <Field label={t.bilingualHeadings} path="output.bilingual.headings" error={err('output.bilingual.headings')} inline>
              <Select
                value={config.output.bilingual.headings}
                onValueChange={(v) => edit((d) => void (d.output.bilingual.headings = v as 'both' | 'translation'))}
              >
                <SelectTrigger id={fieldId('output.bilingual.headings')} className="min-w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectItem value="both">{t.headings.both}</SelectItem>
                  <SelectItem value="translation">{t.headings.translation}</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          )}
          <Field label={t.style} path="stages.translate.style_prompt" error={err('stages.translate.style_prompt')} hint={t.styleHint}>
            <Textarea
              id={fieldId('stages.translate.style_prompt')}
              rows={3}
              maxLength={10000}
              aria-invalid={!!err('stages.translate.style_prompt') || undefined}
              value={translate.style_prompt}
              onChange={(e) => edit((d) => void (d.stages.translate.style_prompt = e.target.value))}
              placeholder={t.stylePlaceholder}
            />
          </Field>
        </Section>

        <Section title={t.sections.quality}>
          <Toggle
            path="stages.analyze.enabled"
            label={t.analyzeFirst}
            hint={t.analyzeHint}
            checked={analyzeStage.enabled}
            onChange={(on) => edit((d) => void (d.stages.analyze.enabled = on))}
          />
          <Toggle
            path="stages.review.enabled"
            label={t.check}
            hint={t.checkHint}
            checked={review.enabled}
            onChange={(on) => edit((d) => void (d.stages.review.enabled = on))}
          />
          <Toggle
            path="stages.review.llm_pass"
            label={t.llmPass}
            hint={t.llmPassHint}
            checked={review.llm_pass}
            disabled={!review.enabled}
            onChange={(on) => edit((d) => void (d.stages.review.llm_pass = on))}
          />
          {review.enabled && review.llm_pass && (
            <Field label={t.llmScope} path="stages.review.llm_scope" error={err('stages.review.llm_scope')} inline>
              <Select value={review.llm_scope} onValueChange={(v) => edit((d) => void (d.stages.review.llm_scope = v as 'findings' | 'all'))}>
                <SelectTrigger id={fieldId('stages.review.llm_scope')} className="min-w-52">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectItem value="findings">{t.scopes.findings}</SelectItem>
                  <SelectItem value="all">{t.scopes.all}</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          )}
          <Field label={t.styleNotes} path="stages.analyze.style_notes" error={err('stages.analyze.style_notes')} hint={t.styleNotesHint}>
            <Textarea
              id={fieldId('stages.analyze.style_notes')}
              rows={3}
              maxLength={10000}
              aria-invalid={!!err('stages.analyze.style_notes') || undefined}
              value={analyzeStage.style_notes}
              onChange={(e) => edit((d) => void (d.stages.analyze.style_notes = e.target.value))}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" variant="outline" size="sm" onClick={() => void analyze()} disabled={dirty || analyzing || jobRunning}>
              {analyzing ? <Loader2 className="animate-spin" /> : <Sparkles />} {t.runAnalysis}
            </Button>
            <span className="text-xs text-muted-foreground">
              {jobRunning ? t.analysisWaits : dirty ? t.saveFirst : book.analyzed_at ? t.lastAnalyzed(formatDateTime(book.analyzed_at)) : t.notAnalyzed}{' '}
              {t.entriesKept}
            </span>
          </div>
        </Section>

        <Section title={t.sections.glossary} description={t.glossaryText}>
          <GlossaryEditor
            rows={rows}
            onChange={(next) => setForm((f) => (f ? { ...f, rows: next } : f))}
            errors={errors}
            filename={`${book.slug}-glossary.csv`}
          />
        </Section>

        {otherErrors.length > 0 && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/8 px-3 py-2.5 text-[0.85rem]">
            <p className="font-medium">{t.couldNotSave}</p>
            <ul className="mt-1 list-disc pl-5">
              {otherErrors.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </div>
        )}
      </form>
      <SheetFooter className="flex-row items-center justify-end border-t border-border">
        <p className="mr-auto text-xs text-muted-foreground" aria-live="polite">
          {dirty ? t.unsaved : t.allSaved}
        </p>
        <Button type="button" variant="ghost" onClick={onClose}>
          {dirty ? t.discard : tt.common.close}
        </Button>
        <Button type="submit" form="book-settings-form" disabled={!dirty || saving}>
          {saving && <Loader2 className="animate-spin" />} {tt.common.save}
        </Button>
      </SheetFooter>
    </>
  )
}

function Section({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="space-y-4">
      <div>
        <h3 id={id} className="text-[0.92rem] font-semibold">
          {title}
        </h3>
        {description && <p className="mt-0.5 text-[0.82rem] text-muted-foreground">{description}</p>}
      </div>
      {children}
    </section>
  )
}

/** A labelled control with a hint and the server's error. `inline` puts the control beside the label. */
function Field({
  label,
  path,
  hint,
  error,
  inline,
  children,
}: {
  label: string
  path: string
  hint?: string
  error?: string
  inline?: boolean
  children: ReactNode
}) {
  const id = fieldId(path)
  return (
    <div className="space-y-1.5">
      <div className={cn(inline ? 'flex items-center justify-between gap-4' : 'space-y-2')}>
        <Label htmlFor={id}>{label}</Label>
        {children}
      </div>
      {hint && !error && <p className="text-xs leading-relaxed text-muted-foreground">{hint}</p>}
      {error && (
        <p id={`${id}-error`} className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}

function Toggle({
  path,
  label,
  hint,
  checked,
  disabled,
  onChange,
}: {
  path: string
  label: string
  hint: string
  checked: boolean
  disabled?: boolean
  onChange: (on: boolean) => void
}) {
  const id = fieldId(path)
  return (
    <div className={cn('flex items-start justify-between gap-4', disabled && 'opacity-60')}>
      <div className="min-w-0">
        <Label htmlFor={id}>{label}</Label>
        <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{hint}</p>
      </div>
      <Switch id={id} className="mt-0.5" checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </div>
  )
}

function NumberInput({
  id,
  value,
  onChange,
  min,
  max,
  step,
  invalid,
  className,
}: {
  id: string
  value: number
  onChange: (value: number) => void
  min?: number
  max?: number
  step?: number
  invalid?: boolean
  className?: string
}) {
  return (
    <Input
      id={id}
      type="number"
      inputMode="numeric"
      className={className}
      min={min}
      max={max}
      step={step}
      aria-invalid={invalid || undefined}
      aria-describedby={invalid ? `${id}-error` : undefined}
      value={Number.isNaN(value) ? '' : value}
      onChange={(e) => onChange(e.target.value === '' ? Number.NaN : Number(e.target.value))}
    />
  )
}
