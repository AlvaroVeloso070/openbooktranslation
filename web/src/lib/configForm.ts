/** Pure logic of the book's sheets: presets, dirty tracking and server field errors. */
import type { FieldError, GlossaryEntry, PipelineConfig, PresetOut } from '@/lib/api/types'
import { mergeDeep, type Json } from '@/lib/pipelineDefaults'

/**
 * Field paths (as the server names them in `fields[].path`) that Book settings shows inputs for.
 * The style notes are in the Glossary and style sheet.
 */
export const FORM_FIELDS = [
  'source_language',
  'target_language',
  'engine.id',
  'engine.model',
  'engine.effort',
  'engine.concurrency',
  'stages.translate.chunk_tokens',
  'stages.translate.context.previous_blocks',
  'stages.translate.style_prompt',
  'stages.analyze.engine',
  'stages.analyze.engine.id',
  'stages.analyze.engine.model',
  'stages.analyze.enabled',
  'stages.review.engine',
  'stages.review.engine.id',
  'stages.review.engine.model',
  'stages.review.enabled',
  'stages.review.llm_pass',
  'stages.review.llm_scope',
  'output.bilingual.headings',
] as const

export type FormField = (typeof FORM_FIELDS)[number]

/** DOM id of the input for a field path (`engine.model` → `field-engine-model`). */
export function fieldId(path: string): string {
  return `field-${path.replaceAll('.', '-')}`
}

export interface MappedErrors {
  /** Messages by field path (pipeline fields and `glossary.<row>.<column>`). */
  byField: Record<string, string>
  /** Errors that belong to no visible field. */
  other: string[]
}

/**
 * Maps the server's validation errors to the form's fields. `prefix` is prepended to every
 * path (the glossary's errors come as `entries.3.term` and map to `glossary.3.term`).
 */
export function mapFieldErrors(fields: readonly FieldError[], known: (path: string) => boolean, prefix = ''): MappedErrors {
  const result: MappedErrors = { byField: {}, other: [] }
  for (const field of fields) {
    const path = prefix + field.path
    if (known(path)) {
      result.byField[path] = result.byField[path] ? `${result.byField[path]} ${field.message}` : field.message
    } else {
      result.other.push(field.path ? `${field.path}: ${field.message}` : field.message)
    }
  }
  return result
}

export const isFormField = (path: string): boolean => (FORM_FIELDS as readonly string[]).includes(path)

/** Glossary errors: `entries.<i>.<column>` → `glossary.<i>.<column>`. */
export function glossaryPath(path: string): string | null {
  const match = /^entries\.(\d+)\.(term|translation|note)$/.exec(path)
  return match ? `glossary.${match[1]}.${match[2]}` : null
}

/** A deep copy of plain JSON data (also of Svelte state proxies). */
export function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function sameData(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

/**
 * `current` with a preset's settings applied. What belongs to the book stays: the languages,
 * the engine and model (chosen per book, or the app's default engine at import), the whole
 * `output` section (set when exporting), the style instructions and the analysis's style notes
 * and dialogue style.
 */
export function applyPreset(current: PipelineConfig, preset: PresetOut): PipelineConfig {
  const config = clone(preset.config) as Partial<PipelineConfig>
  const next: PipelineConfig = {
    ...clone(current),
    ...config,
    version: current.version,
    source_language: current.source_language,
    target_language: current.target_language,
  } as PipelineConfig
  next.engine = { ...clone(current.engine), ...config.engine, id: current.engine.id, model: current.engine.model }
  next.output = clone(current.output)
  // The style instructions and the analysis's style notes and dialogue style describe this
  // book, like the glossary: a preset keeps them.
  const notes = current.stages.analyze?.style_notes ?? ''
  const dialogue = current.stages.analyze?.dialogue ?? null
  const style = current.stages.translate?.style_prompt ?? ''
  next.stages = {
    ...next.stages,
    analyze: { ...next.stages.analyze, style_notes: notes, dialogue },
    translate: { ...next.stages.translate, style_prompt: style },
  }
  return next
}

/**
 * The presets as new books get them: each with the app's `pipeline_defaults` applied over it,
 * as the server does at import. So "Careful" means the same in a book's settings as when the
 * book was added.
 */
export function presetsWithDefaults(presets: readonly PresetOut[], defaults: Json | null | undefined): PresetOut[] {
  if (!defaults || Object.keys(defaults).length === 0) return [...presets]
  return presets.map((p) => ({ ...p, config: mergeDeep(p.config as Json, defaults) }))
}

/** The preset whose settings equal the configuration's (ignoring what belongs to the book), if any. */
export function matchingPreset(config: PipelineConfig, presets: readonly PresetOut[]): string | null {
  for (const preset of presets) {
    if (sameData(applyPreset(config, preset), config)) return preset.name
  }
  return null
}

export function cleanGlossary(entries: readonly GlossaryEntry[]): GlossaryEntry[] {
  return entries.map((e) => ({
    term: e.term.trim(),
    translation: e.translation.trim(),
    note: (e.note ?? '').trim(),
    kind: e.kind ?? null,
    source: e.source ?? 'user',
  }))
}
