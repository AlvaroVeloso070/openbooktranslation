/**
 * The quality checks of the review, in the browser. They stand in for the server's QA stage
 * (`src/openbooktranslation/qa/`) so the prototype can re-check a block after an edit, with the
 * same names, severities and thresholds. The real UI would get findings from `BlockOut.findings`
 * and `POST /projects/{slug}/qa` instead.
 *
 * The messages are written for the person reviewing, not as log lines.
 */
import type { CheckName, InlineSpan, Severity } from '@/api/types'
import { localName, stripPlaceholders, validate } from './placeholders'

export interface GlossaryTerm {
  term: string
  translation: string
}

export interface CheckInput {
  source: string
  translation: string | null
  spans: readonly InlineSpan[]
}

export interface CheckOptions {
  glossary: readonly GlossaryTerm[]
  sourceLanguage: string | null
  /** Accepted `len(translation) / len(source)`, as `qa.length_ratio` in the pipeline. */
  ratio: { min: number; max: number }
}

export interface CheckResult {
  check: CheckName
  severity: Severity
  message: string
}

export const CHECK_LABELS: Record<CheckName, string> = {
  placeholders: 'Formatting',
  length_ratio: 'Length',
  untranslated: 'Untranslated',
  glossary: 'Glossary',
  artifacts: 'Stray markup',
}

export const CHECKS = Object.keys(CHECK_LABELS) as CheckName[]

export const DEFAULT_RATIO = { min: 0.5, max: 2.0 }

/** Sources shorter than this are not length-checked (`MIN_SOURCE_CHARS`). */
const MIN_SOURCE_CHARS = 20
/** Identical texts shorter than this (names, numbers) are fine (`MIN_IDENTICAL_CHARS`). */
const MIN_IDENTICAL_CHARS = 15
/** Language detection needs at least this much text (`min_detect_chars`). */
const MIN_DETECT_CHARS = 40

const plain = (text: string) => stripPlaceholders(text).replace(/\s+/g, ' ').trim()

function checkPlaceholders(input: CheckInput, translation: string): CheckResult[] {
  const problems = validate(translation, input.spans)
  if (problems.length === 0) return []
  const first = problems[0]
  const span = first.n == null ? undefined : input.spans.find((s) => s.n === first.n)
  const name = span ? `“${localName(span.tag)}”` : 'a'
  const what: Record<string, string> = {
    missing: `The ${name} formatting is missing`,
    duplicated: `The ${name} formatting appears twice`,
    unknown: 'There is a formatting marker the original does not have',
    bad_nesting: `The ${name} formatting overlaps another one`,
    stray_bracket: 'There is a stray ⟦ or ⟧ bracket',
  }
  const more = problems.length > 1 ? ` (and ${problems.length - 1} more)` : ''
  return [{ check: 'placeholders', severity: 'error', message: `${what[first.kind]}${more}.` }]
}

function checkLength(source: string, translation: string, options: CheckOptions): CheckResult[] {
  if (source.length < MIN_SOURCE_CHARS) return []
  const ratio = translation.length / source.length
  if (ratio >= options.ratio.min && ratio <= options.ratio.max) return []
  const message =
    ratio < options.ratio.min
      ? `The translation is ${Math.round(ratio * 100)}% as long as the original. Part of it may be missing.`
      : `The translation is ${ratio.toFixed(1)} times as long as the original. The engine may have added something.`
  return [{ check: 'length_ratio', severity: 'warning', message }]
}

/** Very common English words: a cheap stand-in for the server's language detector. */
const ENGLISH = new Set('the and of to a in that was he she it with his her for as on at but had not they you is be said'.split(' '))

function checkUntranslated(source: string, translation: string, options: CheckOptions): CheckResult[] {
  if (!/\p{L}/u.test(source) || !translation) return []
  if (source.toLowerCase() === translation.toLowerCase()) {
    if (source.length < MIN_IDENTICAL_CHARS) return []
    return [{ check: 'untranslated', severity: 'warning', message: 'The translation is the same as the original.' }]
  }
  if (options.sourceLanguage?.split('-')[0] !== 'en' || translation.length < MIN_DETECT_CHARS) return []
  const words = translation.toLowerCase().match(/\p{L}+/gu) ?? []
  const english = words.filter((w) => ENGLISH.has(w)).length
  if (words.length > 0 && english / words.length > 0.25) {
    return [{ check: 'untranslated', severity: 'warning', message: 'This still looks like English.' }]
  }
  return []
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

function checkGlossary(source: string, translation: string, options: CheckOptions): CheckResult[] {
  const s = source.toLowerCase()
  const t = translation.toLowerCase()
  return options.glossary
    .filter(
      (g) => new RegExp(`(?<![\\p{L}\\p{N}])${escapeRegExp(g.term.toLowerCase())}(?![\\p{L}\\p{N}])`, 'u').test(s) && !t.includes(g.translation.toLowerCase()),
    )
    .map((g) => ({ check: 'glossary', severity: 'warning', message: `“${g.term}” should be translated as “${g.translation}”.` }))
}

const ARTIFACTS: [string, RegExp][] = [
  ['JSON', /"(?:id|text|translations?)"\s*:|\{\s*"[A-Za-z_]+"\s*:/],
  ['a code fence', /```|~~~/],
  ['markup tags', /<\/?[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>]*)?\/?>/],
  ['a block id', /\b\d{4}-\d{5}\b/],
]

function checkArtifacts(source: string, translation: string): CheckResult[] {
  const found = ARTIFACTS.filter(([, re]) => re.test(translation) && !re.test(source)).map(([label]) => label)
  if (found.length === 0) return []
  return [{ check: 'artifacts', severity: 'error', message: `The translation contains ${found.join(' and ')}, which the original does not.` }]
}

/** Every finding for one block, in the order of `CHECKS`. Untranslated blocks have none. */
export function checkBlock(input: CheckInput, options: CheckOptions): CheckResult[] {
  if (input.translation == null) return []
  const source = plain(input.source)
  const translation = plain(input.translation)
  return [
    ...checkPlaceholders(input, input.translation),
    ...checkLength(source, translation, options),
    ...checkUntranslated(source, translation, options),
    ...checkGlossary(source, translation, options),
    ...checkArtifacts(source, translation),
  ]
}

const SEVERITY_RANK: Record<Severity, number> = { info: 0, warning: 1, error: 2 }

/** The most serious severity among findings, if any. */
export function worstSeverity(findings: readonly { severity: Severity }[]): Severity | null {
  let worst: Severity | null = null
  for (const f of findings) if (worst == null || SEVERITY_RANK[f.severity] > SEVERITY_RANK[worst]) worst = f.severity
  return worst
}
