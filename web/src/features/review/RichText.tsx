/**
 * A block's text with its formatting applied: `⟦1⟧Moral:⟦/1⟧` shows "Moral:" in bold. Opaque
 * spans (`⟦n/⟧`) show the text they stand for. Markers that do not nest show as plain text; the
 * placeholders check reports them.
 */
import { createElement, type ReactNode } from 'react'
import type { InlineSpan } from '@/lib/api/types'
import { localName, nestsProperly, rawText, tokenize } from '@/lib/placeholders'

const ELEMENTS: Record<string, string> = {
  strong: 'strong',
  b: 'strong',
  em: 'em',
  i: 'em',
  u: 'u',
  s: 's',
  sup: 'sup',
  sub: 'sub',
  code: 'code',
  small: 'small',
}

export function RichText({ text, spans }: { text: string; spans: readonly InlineSpan[] }) {
  const { tokens } = tokenize(text)
  if (!nestsProperly(tokens)) return <>{tokens.map((t) => t.text).join('')}</>
  const root: ReactNode[] = []
  const stack: { tag: string; children: ReactNode[] }[] = []
  const top = () => stack.at(-1)?.children ?? root
  tokens.forEach((token, i) => {
    if (token.kind === 'text') top().push(token.text)
    else if (token.kind === 'open') {
      const span = spans.find((s) => s.n === token.n)
      stack.push({ tag: ELEMENTS[span ? localName(span.tag) : ''] ?? 'span', children: [] })
    } else if (token.kind === 'close') {
      const node = stack.pop()!
      top().push(createElement(node.tag, { key: i }, ...node.children))
    } else {
      const span = spans.find((s) => s.n === token.n)
      if (span?.raw) top().push(rawText(span.raw))
    }
  })
  return <>{root}</>
}
