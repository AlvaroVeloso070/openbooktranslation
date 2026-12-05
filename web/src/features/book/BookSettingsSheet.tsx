/**
 * Per-book settings in an inspector sheet: everything the MVP's Configure screen had. Languages,
 * engine, preset, chunking, style prompt, output format, the quality stages (analysis with its
 * style notes and "Run analysis now", checks, LLM review and its scope), bilingual headings, the PDF
 * page size, the e-reader settings of EPUB exports, and the glossary. Saves `pipeline.yaml`
 * (`PUT /api/projects/{slug}/pipeline`) and the glossary (`PUT .../glossary`); the server's
 * validation errors appear next to their fields.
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
import { ApiError, api, reportError } from '@/lib/api/client'
import type { PdfPageSize, PipelineConfig, PresetOut, ProjectOut } from '@/lib/api/types'
import { applyPreset, cleanGlossary, clone, fieldId, glossaryPath, isFormField, mapFieldErrors, matchingPreset, sameData } from '@/lib/configForm'
import { formatDateTime, formatLabel, PDF_PAGE_SIZE_LABEL } from '@/lib/format'
import { languageName } from '@/lib/languages'
import { cn } from '@/lib/utils'
import { useEngines } from '@/stores/engines'
import { GlossaryEditor } from './GlossaryEditor'
import { cellId, toRows, type GlossaryRow } from './glossaryRows'

/** How the built-in presets are named (as in the import sheet). */
const PRESET_NAME: Record<string, string> = { fast: 'Quick', quality: 'Careful' }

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
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[34rem] gap-0 sm:max-w-[34rem]" aria-describedby="book-settings-description">
        <SheetHeader className="border-b border-border">
          <SheetTitle>Book settings</SheetTitle>
          <SheetDescription id="book-settings-description">These apply to “{book.title}” only. Defaults for new books are in Settings.</SheetDescription>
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
  const [preset, setPreset] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [otherErrors, setOtherErrors] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [analyzing, setAnalyzing] = useState(false)
  const engines = useEngines((s) => s.engines)

  const load = async () => {
    const [pipeline, glossary, presets] = await Promise.all([
      api.pipeline(book.slug, { toast: false }),
      api.glossary(book.slug, { toast: false }),
      api.presets({ toast: false }).catch(() => [] as PresetOut[]),
    ])
    setForm({ config: clone(pipeline), saved: clone(pipeline), rows: toRows(glossary.entries), savedGlossary: cleanGlossary(glossary.entries), presets })
    setPreset((p) => p || (matchingPreset(pipeline, presets, book.output_formats) ?? presets[0]?.name ?? ''))
    return pipeline
  }

  // Load once per opening (the form is mounted while the sheet is open).
  const loadOnce = useRef(load)
  useEffect(() => {
    // eslint-disable-next-line react/set-state-in-effect
    loadOnce.current().catch((error: unknown) => setLoadError(error instanceof Error ? error.message : String(error)))
  }, [])

  if (loadError)
    return (
      <div role="alert" className="m-4 flex gap-2.5 rounded-lg border border-destructive/30 bg-destructive/8 px-3 py-2.5 text-[0.85rem]">
        <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" />
        <p>The settings could not be loaded: {loadError}</p>
      </div>
    )
  if (!form)
    return (
      <div className="grid flex-1 place-items-center text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label="Loading the settings" />
      </div>
    )

  const { config, rows } = form
  const dirty = !sameData(config, form.saved) || !sameData(cleanGlossary(rows.map((r) => r.entry)), form.savedGlossary)
  const activePreset = matchingPreset(config, form.presets, book.output_formats)
  const engine = engines.find((e) => e.id === config.engine.id)
  const supportsEffort = engine?.capabilities.supports_effort ?? true
  const hasEpubOutput = book.output_formats.some((f) => f === 'epub' || f === 'bilingual-epub')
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
      toast.error('Some settings need fixing before they can be saved.')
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
    toast('Book settings saved', { description: 'Chunks that start from now on use them.' })
  }

  const analyze = async () => {
    setAnalyzing(true)
    try {
      const result = await api.analyze(book.slug)
      const pipeline = await load()
      onSaved(pipeline)
      const added = result.added.length
      toast(`Analysis done: ${added} new glossary ${added === 1 ? 'entry' : 'entries'}`, {
        description: result.style_notes ? 'The style notes were updated too. Check both before translating.' : `${result.proposed} proposed.`,
      })
    } catch {
      // The toast carries the server's message (rate limit, sign-in, a running job, ...).
    } finally {
      setAnalyzing(false)
    }
  }

  const applySelectedPreset = () => {
    const chosen = form.presets.find((p) => p.name === preset)
    if (!chosen) return
    setForm((f) => (f ? { ...f, config: applyPreset(f.config, chosen, book.output_formats) } : f))
    toast(`Applied the “${PRESET_NAME[chosen.name] ?? chosen.name}” preset`, {
      description: 'Your languages, style notes and glossary are kept. Save to keep it.',
    })
  }

  const translate = config.stages.translate
  const review = config.stages.review
  const analyzeStage = config.stages.analyze
  const ereader = config.output.ereader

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
        <Section title="Languages">
          <Field
            label="Translate from"
            path="source_language"
            error={err('source_language')}
            hint={book.book_language ? `The book says ${languageName(book.book_language)}.` : 'Leave it on detect to let the engine find out.'}
            inline
          >
            <LanguageSelect
              id={fieldId('source_language')}
              value={config.source_language}
              onChange={(v) => edit((d) => void (d.source_language = v))}
              allowAuto
            />
          </Field>
          <Field label="Translate into" path="target_language" error={err('target_language')} inline>
            <LanguageSelect id={fieldId('target_language')} value={config.target_language} onChange={(v) => edit((d) => void (d.target_language = v))} />
          </Field>
        </Section>

        <Section title="Engine">
          <Field label="Engine and model" path="engine.model" error={err('engine.id') ?? err('engine.model')}>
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
            label="Effort"
            path="engine.effort"
            error={err('engine.effort')}
            hint={supportsEffort ? 'Higher is slower and more careful.' : `${engine?.display_name ?? 'This engine'} has no effort setting.`}
            inline
          >
            <Segmented
              aria-label="Effort"
              value={config.engine.effort}
              disabled={!supportsEffort}
              onValueChange={(v) => edit((d) => void (d.engine.effort = v))}
              items={[
                { value: 'low', label: 'Low' },
                { value: 'medium', label: 'Medium' },
                { value: 'high', label: 'High' },
              ]}
            />
          </Field>
          <Field
            label="Parallel requests"
            path="engine.concurrency"
            error={err('engine.concurrency')}
            hint="More is faster but reaches rate limits sooner. Keep 1 or 2 with a subscription."
          >
            <div className="flex items-center gap-3">
              <Slider
                id={fieldId('engine.concurrency')}
                className="flex-1"
                aria-label="Parallel requests"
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

        <Section title="Translation">
          {form.presets.length > 0 && (
            <div className="space-y-2">
              <Label htmlFor="book-preset">Preset</Label>
              <div className="flex gap-2">
                <Select value={preset} onValueChange={setPreset}>
                  <SelectTrigger id="book-preset" className="flex-1">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent position="popper">
                    {form.presets.map((p) => (
                      <SelectItem key={p.name} value={p.name}>
                        {PRESET_NAME[p.name] ?? p.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button type="button" variant="outline" onClick={applySelectedPreset} disabled={!preset}>
                  Apply preset
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                {activePreset ? `These settings match the “${PRESET_NAME[activePreset] ?? activePreset}” preset.` : 'Custom settings.'} Applying a preset keeps
                your languages, style notes and glossary.
              </p>
            </div>
          )}
          <div className="grid grid-cols-2 gap-4">
            <Field
              label="Chunk size (tokens)"
              path="stages.translate.chunk_tokens"
              error={err('stages.translate.chunk_tokens')}
              hint="How much text goes into one request."
            >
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
              label="Context paragraphs"
              path="stages.translate.context.previous_blocks"
              error={err('stages.translate.context.previous_blocks')}
              hint="Earlier paragraphs sent along for continuity."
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
          <Field label="Output format" path="output.format" error={err('output.format')} inline>
            <Select value={config.output.format} onValueChange={(v) => edit((d) => void (d.output.format = v as typeof d.output.format))}>
              <SelectTrigger id={fieldId('output.format')} className="min-w-44">
                <SelectValue />
              </SelectTrigger>
              <SelectContent position="popper">
                {book.output_formats.map((f) => (
                  <SelectItem key={f} value={f}>
                    {formatLabel(f)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          {book.output_formats.includes('bilingual-epub') && (
            <Field label="Bilingual EPUB headings" path="output.bilingual.headings" error={err('output.bilingual.headings')} inline>
              <Select
                value={config.output.bilingual.headings}
                onValueChange={(v) => edit((d) => void (d.output.bilingual.headings = v as 'both' | 'translation'))}
              >
                <SelectTrigger id={fieldId('output.bilingual.headings')} className="min-w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectItem value="both">Original / translation</SelectItem>
                  <SelectItem value="translation">Translation only</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          )}
          {book.output_formats.includes('pdf') && (
            <Field label="PDF page size" path="output.pdf.page_size" error={err('output.pdf.page_size')} inline>
              <Select value={config.output.pdf.page_size} onValueChange={(v) => edit((d) => void (d.output.pdf.page_size = v as PdfPageSize))}>
                <SelectTrigger id={fieldId('output.pdf.page_size')} className="min-w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  {(Object.keys(PDF_PAGE_SIZE_LABEL) as PdfPageSize[]).map((s) => (
                    <SelectItem key={s} value={s}>
                      {PDF_PAGE_SIZE_LABEL[s]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          )}
          <Field
            label="Style instructions"
            path="stages.translate.style_prompt"
            error={err('stages.translate.style_prompt')}
            hint="Optional. Sent with every request."
          >
            <Textarea
              id={fieldId('stages.translate.style_prompt')}
              rows={3}
              maxLength={10000}
              aria-invalid={!!err('stages.translate.style_prompt') || undefined}
              value={translate.style_prompt}
              onChange={(e) => edit((d) => void (d.stages.translate.style_prompt = e.target.value))}
              placeholder="For example: keep the period feel; translate idioms naturally."
            />
          </Field>
        </Section>

        <Section title="Quality">
          <Toggle
            path="stages.analyze.enabled"
            label="Analyze the book first"
            hint="One request over the headings and chapter openings proposes glossary terms and style notes before the first run."
            checked={analyzeStage.enabled}
            onChange={(on) => edit((d) => void (d.stages.analyze.enabled = on))}
          />
          <Toggle
            path="stages.review.enabled"
            label="Check the translation"
            hint="Free checks after each run: formatting markers, length, untranslated text, glossary terms and stray markup."
            checked={review.enabled}
            onChange={(on) => edit((d) => void (d.stages.review.enabled = on))}
          />
          <Toggle
            path="stages.review.llm_pass"
            label="Let the engine correct its translation"
            hint="An extra pass of requests after the checks. It never touches your edits."
            checked={review.llm_pass}
            disabled={!review.enabled}
            onChange={(on) => edit((d) => void (d.stages.review.llm_pass = on))}
          />
          {review.enabled && review.llm_pass && (
            <Field label="Paragraphs to send" path="stages.review.llm_scope" error={err('stages.review.llm_scope')} inline>
              <Select value={review.llm_scope} onValueChange={(v) => edit((d) => void (d.stages.review.llm_scope = v as 'findings' | 'all'))}>
                <SelectTrigger id={fieldId('stages.review.llm_scope')} className="min-w-52">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectItem value="findings">Only those the checks flagged</SelectItem>
                  <SelectItem value="all">All of them (more requests)</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          )}
          <Field
            label="Style notes"
            path="stages.analyze.style_notes"
            error={err('stages.analyze.style_notes')}
            hint="Written by the analysis (you can edit them) and sent with every request."
          >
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
              {analyzing ? <Loader2 className="animate-spin" /> : <Sparkles />} Run analysis now
            </Button>
            <span className="text-xs text-muted-foreground">
              {jobRunning
                ? 'Available when the translation is not running.'
                : dirty
                  ? 'Save your changes first.'
                  : book.analyzed_at
                    ? `Last analyzed ${formatDateTime(book.analyzed_at)}.`
                    : 'Not analyzed yet.'}{' '}
              Existing glossary entries are kept.
            </span>
          </div>
        </Section>

        {hasEpubOutput && (
          <Section title="E-readers">
            <Toggle
              path="output.ereader.enabled"
              label="Optimize EPUB exports for Kindle and Kobo"
              hint="A cover that fills the screen, complete navigation and metadata, and EPUB 2 books upgraded to EPUB 3."
              checked={ereader.enabled}
              onChange={(on) => edit((d) => void (d.output.ereader.enabled = on))}
            />
            <Toggle
              path="output.ereader.page_numbers"
              label="Add page numbers"
              hint="E-readers show “Page x of y” instead of locations. Pages are counted from the translated text."
              checked={ereader.page_numbers === 'synthetic'}
              disabled={!ereader.enabled}
              onChange={(on) => edit((d) => void (d.output.ereader.page_numbers = on ? 'synthetic' : 'off'))}
            />
            {ereader.enabled && ereader.page_numbers === 'synthetic' && (
              <Field
                label="Characters per page"
                path="output.ereader.chars_per_page"
                error={err('output.ereader.chars_per_page')}
                hint="1850 matches the page size Kindle uses."
                inline
              >
                <NumberInput
                  id={fieldId('output.ereader.chars_per_page')}
                  className="w-28"
                  value={ereader.chars_per_page}
                  min={500}
                  max={10000}
                  step={50}
                  invalid={!!err('output.ereader.chars_per_page')}
                  onChange={(v) => edit((d) => void (d.output.ereader.chars_per_page = v))}
                />
              </Field>
            )}
          </Section>
        )}

        <Section title="Glossary" description="Names and terms the engine must translate the same way throughout the book.">
          <GlossaryEditor
            rows={rows}
            onChange={(next) => setForm((f) => (f ? { ...f, rows: next } : f))}
            errors={errors}
            filename={`${book.slug}-glossary.csv`}
          />
        </Section>

        {otherErrors.length > 0 && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/8 px-3 py-2.5 text-[0.85rem]">
            <p className="font-medium">These settings could not be saved</p>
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
          {dirty ? 'Unsaved changes' : 'All changes saved'}
        </p>
        <Button type="button" variant="ghost" onClick={onClose}>
          {dirty ? 'Discard' : 'Close'}
        </Button>
        <Button type="submit" form="book-settings-form" disabled={!dirty || saving}>
          {saving && <Loader2 className="animate-spin" />} Save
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
