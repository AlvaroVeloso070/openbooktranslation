/**
 * Inline placeholders, as the server writes them (`src/openbooktranslation/placeholders.py`).
 *
 * - Paired inline elements are `⟦n⟧…⟦/n⟧`, empty elements and opaque content `⟦n/⟧`.
 * - Literal `⟦` and `⟧` in the text are escaped by doubling them.
 *
 * `tokenize` and `validate` mirror the Python functions, so the editor can flag the same
 * problems before saving that the server would answer with a 422.
 */
import { getT } from '@/i18n'
import type { InlineSpan, PlaceholderProblem } from '@/lib/api/types'

export const OPEN = '⟦'
export const CLOSE = '⟧'

export type TokenKind = 'text' | 'open' | 'close' | 'void'

export interface Token {
  kind: TokenKind
  /** Placeholder number; 0 for text. */
  n: number
  /** Unescaped text, for `text` tokens. */
  text: string
}

const TOKEN = /⟦(?:\/(\d+)|(\d+)(\/?))⟧/y

export function escape(text: string): string {
  return text.replaceAll(OPEN, OPEN + OPEN).replaceAll(CLOSE, CLOSE + CLOSE)
}

export function placeholder(kind: Exclude<TokenKind, 'text'>, n: number): string {
  if (kind === 'open') return `${OPEN}${n}${CLOSE}`
  if (kind === 'close') return `${OPEN}/${n}${CLOSE}`
  return `${OPEN}${n}/${CLOSE}`
}

export function tokenize(text: string): { tokens: Token[]; problems: PlaceholderProblem[] } {
  const tokens: Token[] = []
  const problems: PlaceholderProblem[] = []
  let buffer = ''
  const flush = () => {
    if (buffer) {
      tokens.push({ kind: 'text', n: 0, text: buffer })
      buffer = ''
    }
  }
  let i = 0
  while (i < text.length) {
    const char = text[i]
    if (char === OPEN || char === CLOSE) {
      if (text.startsWith(char + char, i)) {
        buffer += char
        i += 2
        continue
      }
      if (char === OPEN) {
        TOKEN.lastIndex = i
        const match = TOKEN.exec(text)
        if (match) {
          flush()
          if (match[1] !== undefined) tokens.push({ kind: 'close', n: Number(match[1]), text: '' })
          else if (match[3]) tokens.push({ kind: 'void', n: Number(match[2]), text: '' })
          else tokens.push({ kind: 'open', n: Number(match[2]), text: '' })
          i = TOKEN.lastIndex
          continue
        }
      }
      problems.push({ kind: 'stray_bracket', n: null, message: `stray '${char}' at offset ${i}` })
    }
    buffer += char
    i += 1
  }
  flush()
  return { tokens, problems }
}

export function serialize(tokens: readonly Token[]): string {
  return tokens.map((t) => (t.kind === 'text' ? escape(t.text) : placeholder(t.kind, t.n))).join('')
}

type Key = `${number}:${Exclude<TokenKind, 'text'>}`

/** Problems of `translated` against the block's spans; empty when it is valid. */
export function validate(translated: string, spans: readonly InlineSpan[]): PlaceholderProblem[] {
  const { tokens, problems } = tokenize(translated)
  const expected = new Set<Key>()
  for (const span of spans) {
    if (span.void) expected.add(`${span.n}:void`)
    else {
      expected.add(`${span.n}:open`)
      expected.add(`${span.n}:close`)
    }
  }
  const counts = new Map<Key, number>()
  for (const token of tokens) {
    if (token.kind === 'text') continue
    const key: Key = `${token.n}:${token.kind}`
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  const order = (a: Key, b: Key) => {
    const [an, ak] = a.split(':')
    const [bn, bk] = b.split(':')
    return Number(an) - Number(bn) || ak.localeCompare(bk)
  }
  for (const key of [...counts.keys()].sort(order)) {
    const [n, kind] = splitKey(key)
    const shown = placeholder(kind, n)
    if (!expected.has(key)) {
      problems.push({ kind: 'unknown', n, message: `unknown placeholder ${shown}` })
    } else if ((counts.get(key) ?? 0) > 1) {
      problems.push({
        kind: 'duplicated',
        n,
        message: `placeholder ${shown} appears ${counts.get(key)} times`,
      })
    }
  }
  for (const key of [...expected].sort(order)) {
    if (!counts.get(key)) {
      const [n, kind] = splitKey(key)
      problems.push({ kind: 'missing', n, message: `missing placeholder ${placeholder(kind, n)}` })
    }
  }
  if (problems.length === 0) {
    const stack: number[] = []
    for (const token of tokens) {
      if (token.kind === 'open') stack.push(token.n)
      else if (token.kind === 'close') {
        if (stack.at(-1) !== token.n) {
          problems.push({
            kind: 'bad_nesting',
            n: token.n,
            message: `${placeholder('close', token.n)} does not close the innermost open placeholder`,
          })
          break
        }
        stack.pop()
      }
    }
  }
  return problems
}

function splitKey(key: Key): [number, Exclude<TokenKind, 'text'>] {
  const [n, kind] = key.split(':')
  return [Number(n), kind as Exclude<TokenKind, 'text'>]
}

/** Whether open/close placeholders in `tokens` nest properly (ignores counts). */
export function nestsProperly(tokens: readonly Token[]): boolean {
  const stack: number[] = []
  for (const token of tokens) {
    if (token.kind === 'open') stack.push(token.n)
    else if (token.kind === 'close') {
      if (stack.at(-1) !== token.n) return false
      stack.pop()
    }
  }
  return stack.length === 0
}

/** Plain text without placeholders. */
export function stripPlaceholders(text: string): string {
  return tokenize(text)
    .tokens.map((t) => t.text)
    .join('')
}

// ------------------------------------------------------------------ labels for chips

/** Local name of a Clark-notation tag (`{http://www.w3.org/1999/xhtml}em` → `em`). */
export function localName(tag: string): string {
  if (tag === '#comment') return 'comment'
  if (tag === '#pi') return 'processing instruction'
  const end = tag.lastIndexOf('}')
  return end >= 0 ? tag.slice(end + 1) : tag
}

function attrText(span: InlineSpan): string {
  const attrs = Object.entries(span.attrs ?? {})
    .map(([name, value]) => ` ${localName(name)}="${value}"`)
    .join('')
  return attrs
}

/** Visible text of an opaque span's `raw` XML (`<code>x = 1</code>` → `x = 1`). */
export function rawText(raw: string): string {
  return raw
    .replace(/<[^>]*>/g, '')
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>')
    .replaceAll('&quot;', '"')
    .replaceAll('&apos;', "'")
    .replaceAll('&amp;', '&')
    .trim()
}

export interface ChipLabel {
  /** Short text shown on the chip. */
  text: string
  /** Tooltip: the markup the chip stands for. */
  title: string
  /** Accessible description. */
  description: string
}

const MAX_CHIP_TEXT = 24

/** The tag's name as a reader sees it: comments and processing instructions in words. */
function shownName(tag: string): string {
  const t = getT().lib.placeholders
  if (tag === '#comment') return t.comment
  if (tag === '#pi') return t.processingInstruction
  return localName(tag)
}

export function chipLabel(kind: Exclude<TokenKind, 'text'>, n: number, spans: readonly InlineSpan[]): ChipLabel {
  const t = getT().lib.placeholders
  const span = spans.find((s) => s.n === n)
  if (!span) {
    const shown = placeholder(kind, n)
    return { text: shown, title: t.unknownTitle(shown), description: t.unknownDescription(shown) }
  }
  const name = shownName(span.tag)
  if (kind === 'open') {
    return {
      text: name,
      title: `<${name}${attrText(span)}>`,
      description: t.start(name),
    }
  }
  if (kind === 'close') {
    return { text: `/${name}`, title: `</${name}>`, description: t.end(name) }
  }
  if (span.raw != null) {
    const inner = span.tag.startsWith('#') ? span.raw.trim() : rawText(span.raw)
    const short = inner.length > MAX_CHIP_TEXT ? `${inner.slice(0, MAX_CHIP_TEXT - 1)}…` : inner
    return {
      text: short || name,
      title: span.tag.startsWith('#') ? `${name}: ${span.raw}` : span.raw,
      description: t.keptAsIs(name, inner),
    }
  }
  return { text: name, title: `<${name}${attrText(span)}/>`, description: name }
}

/** A problem in words a reviewer understands. */
export function describeProblem(problem: PlaceholderProblem, spans: readonly InlineSpan[]): string {
  const span = problem.n == null ? undefined : spans.find((s) => s.n === problem.n)
  const t = getT().lib.placeholders
  const name = span ? `“${shownName(span.tag)}”` : `#${problem.n}`
  switch (problem.kind) {
    case 'missing':
      return t.missing(name)
    case 'duplicated':
      return t.duplicated(name)
    case 'unknown':
      return t.unknown(problem.n)
    case 'bad_nesting':
      return t.badNesting(name)
    default:
      return problem.message
  }
}

/** Placeholders of `spans` that `text` lacks, in order: what an editor can offer to put back. */
export function missingPlaceholders(text: string, spans: readonly InlineSpan[]): { kind: Exclude<TokenKind, 'text'>; n: number }[] {
  const present = new Set(
    tokenize(text)
      .tokens.filter((t) => t.kind !== 'text')
      .map((t) => `${t.n}:${t.kind}`),
  )
  const missing: { kind: Exclude<TokenKind, 'text'>; n: number }[] = []
  for (const span of spans) {
    const kinds: Exclude<TokenKind, 'text'>[] = span.void ? ['void'] : ['open', 'close']
    for (const kind of kinds) if (!present.has(`${span.n}:${kind}`)) missing.push({ kind, n: span.n })
  }
  return missing
}
