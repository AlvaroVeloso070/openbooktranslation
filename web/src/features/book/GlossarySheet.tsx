/**
 * The Glossary and style sheet, opened from the Translate screen: run the analysis, edit its style
 * notes and dialogue style (`stages.analyze.style_notes` and `.dialogue` of `pipeline.yaml`) and
 * the glossary (`glossary.yaml`). Saving writes only what changed: the style notes and dialogue
 * style over the stored `pipeline.yaml` (read again first, so nothing else in it is overwritten) and the glossary (`PUT .../glossary`); the server's
 * validation errors appear next to their fields. With unsaved changes, "Save and analyze" saves
 * them before the analysis runs.
 */
import { AlertCircle, Loader2, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Textarea } from '@/components/ui/textarea'
import { getT, useT } from '@/i18n'
import { ApiError, api, reportError } from '@/lib/api/client'
import type { GlossaryEntry, PipelineConfig, ProjectOut } from '@/lib/api/types'
import { cleanGlossary, fieldId, glossaryPath, mapFieldErrors, sameData } from '@/lib/configForm'
import { formatDateTime } from '@/lib/format'
import { Field, Section } from './formParts'
import { GlossaryEditor } from './GlossaryEditor'
import { cellId, toRows, type GlossaryRow } from './glossaryRows'
import type { Analysis } from './useAnalysis'

const NOTES = 'stages.analyze.style_notes'
const DIALOGUE = 'stages.analyze.dialogue'

type Dialogue = 'dashes' | 'quotes' | null
/** The segmented control's value for "no rule". */
const NO_RULE = 'none'

const dialogueOf = (pipeline: PipelineConfig): Dialogue => pipeline.stages.analyze?.dialogue ?? null

interface Props {
  book: ProjectOut
  open: boolean
  onOpenChange: (open: boolean) => void
  analysis: Analysis
  /** A translation runs: the analysis must wait. */
  jobRunning: boolean
  /** After a save. */
  onSaved: () => void
}

export function GlossarySheet({ book, open, onOpenChange, analysis, jobRunning, onSaved }: Props) {
  const tt = useT().book
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      {/* About half the screen (the glossary table needs room), never narrower than 44rem nor wider than the window. */}
      {/* With the sheet's own `data-[side=right]:` variants, or its narrower defaults (`w-3/4`, `sm:max-w-sm`) win. */}
      <SheetContent
        className="gap-0 data-[side=right]:w-[min(100vw,max(44rem,48vw))] data-[side=right]:sm:max-w-[min(100vw,max(44rem,48vw))]"
        aria-describedby="glossary-sheet-description"
      >
        <SheetHeader className="border-b border-border">
          <SheetTitle>{tt.analysis.title}</SheetTitle>
          <SheetDescription id="glossary-sheet-description">{tt.glossarySheet.description(book.title)}</SheetDescription>
        </SheetHeader>
        {/* Mounted while open: every opening starts from the saved glossary. */}
        {open && <GlossaryForm book={book} analysis={analysis} jobRunning={jobRunning} onSaved={onSaved} onClose={() => onOpenChange(false)} />}
      </SheetContent>
    </Sheet>
  )
}

interface Loaded {
  notes: string
  savedNotes: string
  dialogue: Dialogue
  savedDialogue: Dialogue
  rows: GlossaryRow[]
  savedGlossary: GlossaryEntry[]
}

function GlossaryForm({ book, analysis, jobRunning, onSaved, onClose }: Pick<Props, 'book' | 'analysis' | 'jobRunning' | 'onSaved'> & { onClose: () => void }) {
  const [form, setForm] = useState<Loaded | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [otherErrors, setOtherErrors] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  // Re-renders with the language: the dates follow it.
  const tt = useT()
  const t = tt.book.glossarySheet
  const ta = tt.book.analysis

  const load = async () => {
    const [pipeline, glossary] = await Promise.all([api.pipeline(book.slug, { toast: false }), api.glossary(book.slug, { toast: false })])
    const notes = pipeline.stages.analyze?.style_notes ?? ''
    const dialogue = dialogueOf(pipeline)
    setForm({
      notes,
      savedNotes: notes,
      dialogue,
      savedDialogue: dialogue,
      rows: toRows(glossary.entries),
      savedGlossary: cleanGlossary(glossary.entries),
    })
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
        <p>{t.loadFailed(loadError)}</p>
      </div>
    )
  if (!form)
    return (
      <div className="grid flex-1 place-items-center text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label={t.loading} />
      </div>
    )

  const { rows } = form
  const entries = cleanGlossary(rows.map((r) => r.entry))
  const notesDirty = form.notes !== form.savedNotes || form.dialogue !== form.savedDialogue
  const glossaryDirty = !sameData(entries, form.savedGlossary)
  const dirty = notesDirty || glossaryDirty
  const analyzing = analysis.running

  const showErrors = (error: unknown, scope: 'pipeline' | 'glossary') => {
    if (error instanceof ApiError && error.fields.length > 0) {
      const fields = scope === 'glossary' ? error.fields.map((f) => ({ ...f, path: glossaryPath(f.path) ?? f.path })) : error.fields
      const mapped = mapFieldErrors(fields, (path) => path === NOTES || path === DIALOGUE || path.startsWith('glossary.'))
      setErrors(mapped.byField)
      setOtherErrors(mapped.other)
      toast.error(getT().book.glossarySheet.needsFixing)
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

  /** Save what changed; resolves `true` when everything was saved. `quiet`: no "saved" toast. */
  const save = async (quiet = false): Promise<boolean> => {
    setSaving(true)
    setErrors({})
    setOtherErrors([])
    if (notesDirty) {
      try {
        // The stored settings, so only the style notes and the dialogue style change.
        const current = await api.pipeline(book.slug, { toast: false })
        const analyze = { ...current.stages.analyze, style_notes: form.notes, dialogue: form.dialogue }
        const stored = await api.savePipeline(book.slug, { ...current, stages: { ...current.stages, analyze } }, { toast: false })
        const notes = stored.stages.analyze?.style_notes ?? ''
        const dialogue = dialogueOf(stored)
        setForm((f) => (f ? { ...f, notes, savedNotes: notes, dialogue, savedDialogue: dialogue } : f))
      } catch (error) {
        showErrors(error, 'pipeline')
        setSaving(false)
        return false
      }
    }
    if (glossaryDirty) {
      try {
        const glossary = await api.saveGlossary(book.slug, entries, { toast: false })
        setForm((f) => (f ? { ...f, rows: toRows(glossary.entries), savedGlossary: cleanGlossary(glossary.entries) } : f))
      } catch (error) {
        showErrors(error, 'glossary')
        setSaving(false)
        if (notesDirty) onSaved()
        return false
      }
    }
    setSaving(false)
    onSaved()
    if (!quiet) {
      const done = getT().book.glossarySheet
      toast(done.saved, { description: done.savedText })
    }
    return true
  }

  const analyze = async () => {
    if (dirty && !(await save(true))) return
    if (await analysis.run()) await load()
  }

  const status = analyzing
    ? ta.running
    : jobRunning
      ? ta.waits
      : book.analyzed_at
        ? `${ta.analyzedOn(formatDateTime(book.analyzed_at))}.`
        : `${ta.notAnalyzed}.`

  return (
    <>
      <form
        id="glossary-sheet-form"
        className="flex-1 space-y-8 overflow-y-auto px-4 py-5"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <Section title={t.sections.analysis} description={ta.entriesKept}>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" variant="outline" size="sm" onClick={() => void analyze()} disabled={analyzing || saving || jobRunning}>
              {analyzing ? <Loader2 className="animate-spin" /> : <Sparkles />} {dirty ? ta.saveAndRun : book.analyzed_at ? ta.runAgain : ta.run}
            </Button>
            <span className="text-xs text-muted-foreground" aria-live="polite">
              {status}
            </span>
          </div>
          <Field label={t.styleNotes} path={NOTES} error={errors[NOTES]} hint={t.styleNotesHint}>
            <Textarea
              id={fieldId(NOTES)}
              rows={4}
              maxLength={10000}
              disabled={analyzing}
              aria-invalid={!!errors[NOTES] || undefined}
              value={form.notes}
              onChange={(e) => {
                const notes = e.target.value
                setForm((f) => (f ? { ...f, notes } : f))
              }}
            />
          </Field>
          <Field label={t.dialogue} path={DIALOGUE} error={errors[DIALOGUE]} hint={t.dialogueHint}>
            <Segmented
              aria-label={t.dialogue}
              value={form.dialogue ?? NO_RULE}
              disabled={analyzing}
              onValueChange={(value) => {
                const dialogue = value === NO_RULE ? null : value
                setForm((f) => (f ? { ...f, dialogue } : f))
              }}
              items={[
                { value: NO_RULE, label: t.dialogueStyles.none },
                { value: 'dashes', label: t.dialogueStyles.dashes },
                { value: 'quotes', label: t.dialogueStyles.quotes },
              ]}
            />
          </Field>
        </Section>

        <Section
          title={t.sections.glossary}
          aside={<span className="text-xs text-muted-foreground tabular">{ta.terms(rows.length)}</span>}
          description={t.glossaryText}
        >
          <GlossaryEditor
            rows={rows}
            onChange={(next) => setForm((f) => (f ? { ...f, rows: next } : f))}
            errors={errors}
            filename={`${book.slug}-glossary.csv`}
            disabled={analyzing}
            filterable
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
        <Button type="submit" form="glossary-sheet-form" disabled={!dirty || saving || analyzing}>
          {saving && <Loader2 className="animate-spin" />} {tt.common.save}
        </Button>
      </SheetFooter>
    </>
  )
}
