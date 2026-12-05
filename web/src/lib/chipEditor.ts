/**
 * DOM side of the placeholder chip editor (components/ChipEditor.svelte).
 *
 * The editor is a `contenteditable` element holding text nodes and *chips*: non-editable
 * `<span data-kind data-n>` elements, one per placeholder. A chip's text is only a label; the
 * placeholder it stands for comes from its data attributes, so serializing the editor always
 * yields whole placeholders. A chip is either there or gone, never half-deleted.
 */
import type { InlineSpan } from '@/lib/api/types'
import { chipLabel, escape, nestsProperly, serialize, tokenize, type Token, type TokenKind } from '@/lib/placeholders'

export type ChipKind = Exclude<TokenKind, 'text'>

export const CHIP_MIME = 'application/x-obt-placeholders'

export function isChip(node: Node | null | undefined): node is HTMLElement {
  return !!node && node.nodeType === Node.ELEMENT_NODE && (node as HTMLElement).dataset?.kind !== undefined && (node as HTMLElement).dataset?.n !== undefined
}

export function createChip(doc: Document, kind: ChipKind, n: number, spans: readonly InlineSpan[]): HTMLElement {
  const label = chipLabel(kind, n, spans)
  const chip = doc.createElement('span')
  chip.className = `chip chip-${kind}`
  chip.setAttribute('contenteditable', 'false')
  chip.draggable = true
  chip.dataset.kind = kind
  chip.dataset.n = String(n)
  chip.title = label.title
  chip.setAttribute('aria-label', label.description)
  chip.textContent = label.text
  return chip
}

/** Nodes (text and chips) for an encoded text. */
export function buildNodes(doc: Document, text: string, spans: readonly InlineSpan[]): Node[] {
  return tokenize(text).tokens.map((token) => (token.kind === 'text' ? doc.createTextNode(token.text) : createChip(doc, token.kind, token.n, spans)))
}

/** Replace the editor's contents with `text`. */
export function render(el: HTMLElement, text: string, spans: readonly InlineSpan[]): void {
  el.replaceChildren(...buildNodes(el.ownerDocument, text, spans))
}

function collect(node: Node, tokens: Token[]): void {
  if (node.nodeType === Node.TEXT_NODE) {
    const text = (node.nodeValue ?? '').replace(/[\r\n]+/g, ' ')
    if (!text) return
    const last = tokens.at(-1)
    if (last?.kind === 'text') last.text += text
    else tokens.push({ kind: 'text', n: 0, text })
    return
  }
  if (node.nodeType !== Node.ELEMENT_NODE && node.nodeType !== Node.DOCUMENT_FRAGMENT_NODE) return
  if (isChip(node)) {
    const kind = node.dataset.kind as ChipKind
    const n = Number(node.dataset.n)
    if ((kind === 'open' || kind === 'close' || kind === 'void') && Number.isInteger(n)) {
      tokens.push({ kind, n, text: '' })
    }
    return
  }
  if ((node as Element).nodeName === 'BR') return
  for (const child of Array.from(node.childNodes)) collect(child, tokens)
}

/** The tokens of an editor (or of a fragment of it). */
export function readTokens(root: Node): Token[] {
  const tokens: Token[] = []
  for (const child of Array.from(root.childNodes)) collect(child, tokens)
  return tokens
}

/** The encoded text of an editor: text escaped, chips as their placeholders. */
export function readText(root: Node): string {
  const tokens = readTokens(root)
  // Leading and trailing whitespace is not part of a block (the source is normalized).
  if (tokens[0]?.kind === 'text') tokens[0].text = tokens[0].text.trimStart()
  const last = tokens.at(-1)
  if (last?.kind === 'text') last.text = last.text.trimEnd()
  return serialize(tokens.filter((t) => t.kind !== 'text' || t.text !== ''))
}

/** The chip an editing position touches, if the node at that side of the caret is a chip. */
export function adjacentChip(el: HTMLElement, node: Node, offset: number, direction: 'backward' | 'forward'): HTMLElement | null {
  let candidate: Node | null = null
  if (node.nodeType === Node.TEXT_NODE) {
    const length = node.nodeValue?.length ?? 0
    if (direction === 'backward' && offset === 0) candidate = node.previousSibling
    if (direction === 'forward' && offset === length) candidate = node.nextSibling
  } else {
    candidate = direction === 'backward' ? (node.childNodes[offset - 1] ?? null) : (node.childNodes[offset] ?? null)
  }
  return isChip(candidate) && el.contains(candidate) ? candidate : null
}

/**
 * Backspace / Delete next to a chip removes the whole chip (the same in every browser).
 * Returns whether a chip was removed.
 */
export function deleteAdjacentChip(el: HTMLElement, selection: Selection | null, direction: 'backward' | 'forward'): boolean {
  if (!selection || selection.rangeCount === 0 || !selection.isCollapsed) return false
  const range = selection.getRangeAt(0)
  const chip = adjacentChip(el, range.startContainer, range.startOffset, direction)
  if (!chip) return false
  const parent = chip.parentNode
  const index = parent ? Array.from(parent.childNodes).indexOf(chip) : -1
  chip.remove()
  if (parent && index >= 0) {
    const caret = el.ownerDocument.createRange()
    caret.setStart(parent, Math.min(index, parent.childNodes.length))
    caret.collapse(true)
    selection.removeAllRanges()
    selection.addRange(caret)
  }
  el.normalize()
  return true
}

/** The chip containing `node`, if any (a position inside a chip's label). */
function enclosingChip(el: HTMLElement, node: Node): HTMLElement | null {
  let current: Node | null = node
  while (current && current !== el) {
    if (isChip(current)) return current
    current = current.parentNode
  }
  return null
}

/** Widen `range` so that it never starts or ends inside a chip. */
export function expandToChips(el: HTMLElement, range: Range): Range {
  const start = enclosingChip(el, range.startContainer)
  if (start) range.setStartBefore(start)
  const end = enclosingChip(el, range.endContainer)
  if (end) range.setEndAfter(end)
  return range
}

/** The encoded text of a selection, for the clipboard. */
export function rangeText(el: HTMLElement, range: Range): string {
  return serializeFragment(expandToChips(el, range.cloneRange()).cloneContents())
}

function serializeFragment(fragment: DocumentFragment): string {
  return serialize(readTokens(fragment))
}

/**
 * Insert pasted text at `range`. Placeholders the block knows become chips; everything else
 * (including unknown placeholders) is inserted as plain text. Returns the inserted nodes.
 */
export function insertText(el: HTMLElement, range: Range, text: string, spans: readonly InlineSpan[]): Node[] {
  expandToChips(el, range)
  range.deleteContents()
  const known = new Set(spans.flatMap((s) => (s.void ? [`${s.n}:void`] : [`${s.n}:open`, `${s.n}:close`])))
  const doc = el.ownerDocument
  const nodes = tokenize(text.replace(/[\r\n]+/g, ' ')).tokens.map((token) => {
    if (token.kind === 'text') return doc.createTextNode(token.text)
    if (known.has(`${token.n}:${token.kind}`)) return createChip(doc, token.kind, token.n, spans)
    return doc.createTextNode(serialize([token]))
  })
  const fragment = doc.createDocumentFragment()
  fragment.append(...nodes)
  const last = nodes.at(-1)
  range.insertNode(fragment)
  if (last) {
    range.setStartAfter(last)
    range.collapse(true)
  }
  return nodes
}

/** Plain text a clipboard holds when the copy did not come from a chip editor. */
export function plainToEncoded(text: string): string {
  return escape(text)
}

export type MoveResult = 'moved' | 'rejected' | 'noop'

/**
 * Move `chip` to the position `target` (a collapsed range inside the editor). A move that would
 * break the nesting of paired placeholders is undone and reported as `rejected`.
 */
export function moveChip(el: HTMLElement, chip: HTMLElement, target: Range): MoveResult {
  if (!el.contains(chip) || !el.contains(target.startContainer)) return 'noop'
  if (enclosingChip(el, target.startContainer)) return 'noop'
  const before = readTokens(el)
  const parent = chip.parentNode as Node
  const next = chip.nextSibling
  target.insertNode(chip)
  if (nestsProperly(before) && !nestsProperly(readTokens(el))) {
    parent.insertBefore(chip, next && next.parentNode === parent ? next : null)
    el.normalize()
    return 'rejected'
  }
  el.normalize()
  return 'moved'
}

/** A collapsed range at a screen point (for drops), using whichever API the browser has. */
export function rangeAtPoint(doc: Document, x: number, y: number): Range | null {
  const d = doc as Document & {
    caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null
    caretRangeFromPoint?: (x: number, y: number) => Range | null
  }
  if (typeof d.caretPositionFromPoint === 'function') {
    const position = d.caretPositionFromPoint(x, y)
    if (!position) return null
    const range = doc.createRange()
    range.setStart(position.offsetNode, position.offset)
    range.collapse(true)
    return range
  }
  if (typeof d.caretRangeFromPoint === 'function') return d.caretRangeFromPoint(x, y)
  return null
}
