import { beforeEach, describe, expect, it } from 'vitest'
import type { InlineSpan } from '@/lib/api/types'
import { deleteAdjacentChip, insertText, isChip, moveChip, rangeText, readText, render } from './chipEditor'
import { validate } from './placeholders'

const XHTML = '{http://www.w3.org/1999/xhtml}'
const span = (n: number, tag: string, extra: Partial<InlineSpan> = {}): InlineSpan => ({
  n,
  tag: `${XHTML}${tag}`,
  attrs: {},
  void: false,
  nsmap: {},
  raw: null,
  ...extra,
})
const spans: InlineSpan[] = [span(1, 'em'), span(2, 'strong'), span(3, 'br', { void: true }), span(4, 'code', { void: true, raw: '<code>f(x)</code>' })]

let el: HTMLDivElement

beforeEach(() => {
  document.body.innerHTML = ''
  el = document.createElement('div')
  el.contentEditable = 'true'
  document.body.append(el)
})

const chips = () => Array.from(el.querySelectorAll<HTMLElement>('[data-kind]'))
const chip = (kind: string, n: number) => el.querySelector<HTMLElement>(`[data-kind="${kind}"][data-n="${n}"]`)!

function caret(node: Node, offset: number): Selection {
  const selection = document.getSelection()!
  const range = document.createRange()
  range.setStart(node, offset)
  range.collapse(true)
  selection.removeAllRanges()
  selection.addRange(range)
  return selection
}

function at(node: Node, offset: number): Range {
  const range = document.createRange()
  range.setStart(node, offset)
  range.collapse(true)
  return range
}

describe('render and serialize', () => {
  it('serializes text with chips back to the exact placeholder string', () => {
    const text = 'Ela ⟦1⟧disse ⟦2⟧olá⟦/2⟧⟦/1⟧,⟦3/⟧ veja ⟦4/⟧ e ⟦⟦isto⟧⟧.'
    render(el, text, spans)
    expect(chips()).toHaveLength(6)
    expect(readText(el)).toBe(text)
  })

  it('renders chips as non-editable elements labelled with their tag', () => {
    render(el, '⟦1⟧a⟦/1⟧ ⟦4/⟧', spans)
    const open = chip('open', 1)
    expect(open.getAttribute('contenteditable')).toBe('false')
    expect(open.textContent).toBe('em')
    expect(open.title).toBe('<em>')
    expect(chip('close', 1).textContent).toBe('/em')
    // The opaque span's raw content is visible on its chip.
    expect(chip('void', 4).textContent).toBe('f(x)')
    expect(chip('void', 4).title).toBe('<code>f(x)</code>')
  })

  it('keeps literal brackets typed by the user as text, never as placeholders', () => {
    render(el, '', spans)
    el.append(document.createTextNode('a ⟦1⟧ b'))
    expect(readText(el)).toBe('a ⟦⟦1⟧⟧ b')
    expect(validate(readText(el), [])).toEqual([])
  })

  it('ignores line breaks and wrappers the browser may insert', () => {
    render(el, 'a ⟦3/⟧ b', spans)
    const wrapper = document.createElement('span')
    wrapper.style.fontWeight = 'bold'
    wrapper.textContent = 'c'
    el.append(wrapper, document.createElement('br'), document.createTextNode('\nd'))
    expect(readText(el)).toBe('a ⟦3/⟧ bc d')
  })
})

describe('chips cannot be partially deleted', () => {
  it('a chip whose label was changed still serializes as its whole placeholder', () => {
    render(el, '⟦1⟧a⟦/1⟧', spans)
    chip('open', 1).textContent = 'e'
    expect(readText(el)).toBe('⟦1⟧a⟦/1⟧')
  })

  it('Backspace after a chip removes the whole chip', () => {
    render(el, 'x ⟦3/⟧y', spans)
    const after = el.childNodes[2]
    expect(deleteAdjacentChip(el, caret(after, 0), 'backward')).toBe(true)
    expect(readText(el)).toBe('x y')
    expect(chips()).toHaveLength(0)
  })

  it('Delete before a chip removes the whole chip', () => {
    render(el, 'x⟦1⟧y⟦/1⟧', spans)
    const before = el.childNodes[0]
    expect(deleteAdjacentChip(el, caret(before, 1), 'forward')).toBe(true)
    expect(readText(el)).toBe('xy⟦/1⟧')
  })

  it('does nothing when the caret is not next to a chip', () => {
    render(el, 'xyz⟦3/⟧', spans)
    expect(deleteAdjacentChip(el, caret(el.childNodes[0], 1), 'backward')).toBe(false)
    expect(readText(el)).toBe('xyz⟦3/⟧')
  })

  it('works with the caret between element children', () => {
    render(el, '⟦1⟧⟦/1⟧', spans)
    expect(deleteAdjacentChip(el, caret(el, 1), 'backward')).toBe(true)
    expect(readText(el)).toBe('⟦/1⟧')
  })
})

describe('validation flags what the editor lost', () => {
  it('flags a missing chip', () => {
    render(el, '⟦1⟧a⟦/1⟧ ⟦3/⟧', spans.slice(0, 3))
    chip('void', 3).remove()
    const problems = validate(readText(el), [spans[0], spans[2]])
    expect(problems).toEqual([expect.objectContaining({ kind: 'missing', n: 3 })])
  })
})

describe('cut and paste', () => {
  it('copies a selection as placeholder text, widening it to whole chips', () => {
    render(el, 'a ⟦1⟧b⟦/1⟧ c', spans)
    const range = document.createRange()
    // Start inside the open chip's label: the copy still holds the whole placeholder.
    range.setStart(chip('open', 1).firstChild!, 1)
    range.setEndAfter(chip('close', 1))
    expect(rangeText(el, range)).toBe('⟦1⟧b⟦/1⟧')
  })

  it('pastes known placeholders as chips and the rest as text', () => {
    render(el, 'a  b', spans)
    const range = at(el.childNodes[0], 2)
    insertText(el, range, '⟦3/⟧x⟦9/⟧', spans)
    expect(chips()).toHaveLength(1)
    expect(readText(el)).toBe('a ⟦3/⟧x⟦⟦9/⟧⟧ b')
  })

  it('cut then paste moves a chip', () => {
    render(el, 'one ⟦3/⟧two three', spans)
    const cut = document.createRange()
    cut.selectNode(chip('void', 3))
    const clip = rangeText(el, cut)
    insertText(el, cut, '', spans)
    expect(readText(el)).toBe('one two three')
    el.normalize()
    const text = el.childNodes[0]
    insertText(el, at(text, 'one two'.length), clip, spans)
    expect(readText(el)).toBe('one two⟦3/⟧ three')
    expect(validate(readText(el), [spans[2]])).toEqual([])
  })
})

describe('moving chips', () => {
  it('moves a void chip anywhere', () => {
    render(el, 'a ⟦3/⟧b c', spans)
    const last = el.childNodes[2]
    expect(moveChip(el, chip('void', 3), at(last, 2))).toBe('moved')
    expect(readText(el)).toBe('a b ⟦3/⟧c')
  })

  it('keeps nesting valid: moving a close chip inside its own pair is allowed', () => {
    render(el, '⟦1⟧a ⟦2⟧b⟦/2⟧ c⟦/1⟧', spans)
    // Move ⟦/1⟧ to just after "⟦/2⟧": still properly nested.
    const target = document.createRange()
    target.setStartAfter(chip('close', 2))
    target.collapse(true)
    expect(moveChip(el, chip('close', 1), target)).toBe('moved')
    expect(readText(el)).toBe('⟦1⟧a ⟦2⟧b⟦/2⟧⟦/1⟧ c')
  })

  it('rejects a move that would make pairs overlap and restores the text', () => {
    const before = '⟦1⟧a ⟦2⟧b⟦/2⟧ c⟦/1⟧'
    render(el, before, spans)
    // Moving ⟦/1⟧ between "b" and ⟦/2⟧ would give ⟦1⟧…⟦2⟧…⟦/1⟧⟦/2⟧.
    const target = document.createRange()
    target.setStartBefore(chip('close', 2))
    target.collapse(true)
    expect(moveChip(el, chip('close', 1), target)).toBe('rejected')
    expect(readText(el)).toBe(before)
  })

  it('ignores a drop inside a chip', () => {
    render(el, '⟦1⟧a⟦/1⟧ ⟦3/⟧', spans)
    const target = at(chip('open', 1).firstChild!, 1)
    expect(moveChip(el, chip('void', 3), target)).toBe('noop')
    expect(readText(el)).toBe('⟦1⟧a⟦/1⟧ ⟦3/⟧')
  })

  it('recognises chips', () => {
    render(el, '⟦3/⟧', spans)
    expect(isChip(el.firstChild)).toBe(true)
    expect(isChip(el)).toBe(false)
  })
})
