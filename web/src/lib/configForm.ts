/** Pure logic of the Configure form: presets, dirty tracking and server field errors. */
import type { FieldError, GlossaryEntry, OutputFormat, PipelineConfig, PresetOut } from '@/lib/api/types'

/** Field paths (as the server names them in `fields[].path`) that the form shows inputs for. */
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
  'stages.analyze.enabled',
  'stages.analyze.style_notes',
  'stages.review.enabled',
  'stages.review.llm_pass',
  'stages.review.llm_scope',
  'output.format',
  'output.bilingual.headings',
  'output.pdf.page_size',
  'output.ereader.enabled',
  'output.ereader.page_numbers',
  'output.ereader.chars_per_page',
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
 * `current` with a preset's settings applied. The languages stay the project's; an output
 * format the book cannot be written in falls back to the current one, output sections the
 * preset leaves out stay, and the analysis's style notes stay.
 */
export function applyPreset(current: PipelineConfig, preset: PresetOut, outputFormats: readonly OutputFormat[]): PipelineConfig {
  const config = clone(preset.config) as Partial<PipelineConfig>
  const next: PipelineConfig = {
    ...clone(current),
    ...config,
    version: current.version,
    source_language: current.source_language,
    target_language: current.target_language,
  } as PipelineConfig
  // Output sections the preset leaves out keep their current values.
  next.output = { ...clone(current.output), ...config.output }
  const format = next.output.format
  if (!format || !outputFormats.includes(format)) {
    next.output = { ...next.output, format: current.output.format }
  }
  // The analysis's style notes describe this book, like the glossary: a preset keeps them.
  const notes = current.stages.analyze?.style_notes ?? ''
  next.stages = { ...next.stages, analyze: { ...next.stages.analyze, style_notes: notes } }
  return next
}

/** The preset whose settings equal the configuration's (ignoring languages), if any. */
export function matchingPreset(config: PipelineConfig, presets: readonly PresetOut[], outputFormats: readonly OutputFormat[]): string | null {
  for (const preset of presets) {
    if (sameData(applyPreset(config, preset, outputFormats), config)) return preset.name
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
