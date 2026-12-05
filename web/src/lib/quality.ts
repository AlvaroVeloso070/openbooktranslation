/**
 * Quality stages in the UI (E07): labels of the QA checks, the Review screen's quality filter
 * and the word diff of a review correction.
 */
import type { CheckFilter, CheckName, FindingSummary, Severity } from '@/lib/api/types'

export const CHECK_LABELS: Record<CheckName, string> = {
  placeholders: 'Formatting markers',
  length_ratio: 'Length',
  untranslated: 'Untranslated',
  glossary: 'Glossary',
  artifacts: 'Stray markup',
}

export const CHECKS = Object.keys(CHECK_LABELS) as CheckName[]

export const SEVERITY_TONE: Record<Severity, 'neutral' | 'warn' | 'danger'> = {
  info: 'neutral',
  warning: 'warn',
  error: 'danger',
}

/** The Review screen's quality filter: everything, one check (or any finding), or revised. */
export type QualityFilter = '' | CheckFilter | 'revised'

export interface QualityOption {
  value: QualityFilter
  label: string
}

/** The options of the quality filter, with the chapter's finding counts. */
export function qualityOptions(summary: FindingSummary | null): QualityOption[] {
  const byCheck = summary?.by_check ?? {}
  const count = (n: number | undefined) => (summary ? ` (${n ?? 0})` : '')
  return [
    { value: '', label: 'All blocks' },
    { value: 'any', label: `With QA findings${count(summary?.blocks)}` },
    ...CHECKS.map((check) => ({
      value: check as QualityFilter,
      label: `${CHECK_LABELS[check]}${count(byCheck[check])}`,
    })),
    { value: 'revised', label: 'Corrected by the review' },
  ]
}

/** The block listing's query parameters for a quality filter. */
export function qualityQuery(filter: QualityFilter): { check?: CheckFilter; revised?: boolean } {
  if (filter === '') return {}
  if (filter === 'revised') return { revised: true }
  return { check: filter }
}

const num = (value: unknown): number => (typeof value === 'number' ? value : 0)
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** One line about a quality stage of a run (from its `stage.*` events). */
export function stageText(stage: 'analyze' | 'review', status: 'running' | 'completed' | 'failed', data: Record<string, unknown>, revisedSoFar = 0): string {
  if (stage === 'analyze') {
    if (status === 'running') return 'Analyzing the book for names, terms and style…'
    if (status === 'failed') {
      const error = typeof data.error === 'string' ? data.error : 'unknown error'
      return `The analysis failed (${error}); the translation went on without it.`
    }
    return `Analysis: ${plural(num(data.added), 'new glossary entry', 'new glossary entries')}.`
  }
  if (status === 'running') {
    const corrected = revisedSoFar ? ` (${plural(revisedSoFar, 'block', 'blocks')} corrected so far)` : ''
    return data.llm_pass ? `Reviewing the translation${corrected}…` : 'Checking the translation…'
  }
  if (status === 'failed') return 'The review stopped early.'
  const findings = `${plural(num(data.findings), 'finding', 'findings')} in ${plural(num(data.flagged), 'block', 'blocks')}`
  if (!data.llm_pass) return `Checks: ${findings}.`
  return `Checks: ${findings}; the engine corrected ${plural(num(data.revised), 'block', 'blocks')}.`
}

export interface DiffPart {
  kind: 'same' | 'added' | 'removed'
  text: string
}

/** Above this many token pairs the diff is not worth computing: show old and new whole. */
const MAX_DIFF_CELLS = 250_000

function tokens(text: string): string[] {
  return text.split(/(\s+)/).filter((t) => t !== '')
}

/** A word-level diff of `before` → `after` (longest common subsequence of words and spaces). */
export function diffWords(before: string, after: string): DiffPart[] {
  if (before === after) return before ? [{ kind: 'same', text: before }] : []
  const a = tokens(before)
  const b = tokens(after)
  if (a.length * b.length > MAX_DIFF_CELLS) {
    return merge([
      { kind: 'removed', text: before },
      { kind: 'added', text: after },
    ])
  }
  // lengths[i][j]: LCS length of a[i:] and b[j:].
  const lengths = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lengths[i][j] = a[i] === b[j] ? lengths[i + 1][j + 1] + 1 : Math.max(lengths[i + 1][j], lengths[i][j + 1])
    }
  }
  const parts: DiffPart[] = []
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      parts.push({ kind: 'same', text: a[i] })
      i += 1
      j += 1
    } else if (lengths[i + 1][j] >= lengths[i][j + 1]) {
      parts.push({ kind: 'removed', text: a[i] })
      i += 1
    } else {
      parts.push({ kind: 'added', text: b[j] })
      j += 1
    }
  }
  for (; i < a.length; i++) parts.push({ kind: 'removed', text: a[i] })
  for (; j < b.length; j++) parts.push({ kind: 'added', text: b[j] })
  return merge(parts)
}

function merge(parts: DiffPart[]): DiffPart[] {
  const result: DiffPart[] = []
  for (const part of parts) {
    if (!part.text) continue
    const last = result.at(-1)
    if (last && last.kind === part.kind) last.text += part.text
    else result.push({ ...part })
  }
  return result
}
