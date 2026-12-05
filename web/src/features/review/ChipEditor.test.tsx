import { act, fireEvent, render, screen } from '@testing-library/react'
import { createRef } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { InlineSpan } from '@/lib/api/types'
import { CHIP_MIME } from '@/lib/chipEditor'
import { validate } from '@/lib/placeholders'
import { ChipEditor, type ChipEditorHandle } from './ChipEditor'

const X = '{http://www.w3.org/1999/xhtml}'
const spans: InlineSpan[] = [
  { n: 1, tag: `${X}em`, attrs: {}, void: false, nsmap: {}, raw: null },
  { n: 2, tag: `${X}a`, attrs: { href: '#n1' }, void: false, nsmap: {}, raw: null },
  { n: 3, tag: `${X}code`, attrs: {}, void: true, nsmap: {}, raw: '<code>x = 1</code>' },
]

function setup(value: string, extra: Partial<Parameters<typeof ChipEditor>[0]> = {}) {
  const onChange = vi.fn<(text: string) => void>()
  const onSubmit = vi.fn()
  const onCancel = vi.fn()
  const ref = createRef<ChipEditorHandle>()
  const view = render(
    <ChipEditor ref={ref} value={value} spans={spans} label="Translation" onChange={onChange} onSubmit={onSubmit} onCancel={onCancel} {...extra} />,
  )
  const box = screen.getByRole('textbox', { name: 'Translation' })
  return { box, onChange, onSubmit, onCancel, ref, view }
}

function placeCaret(node: Node, offset: number) {
  const range = document.createRange()
  range.setStart(node, offset)
  range.collapse(true)
  const selection = document.getSelection()!
  selection.removeAllRanges()
  selection.addRange(range)
}

/** A clipboard event with a minimal DataTransfer (jsdom has neither). */
function clipboardEvent(type: string, data: Record<string, string> = {}) {
  const store = new Map(Object.entries(data))
  const event = new Event(type, { bubbles: true, cancelable: true }) as Event & {
    clipboardData: { getData(t: string): string; setData(t: string, v: string): void }
  }
  event.clipboardData = {
    getData: (t) => store.get(t) ?? '',
    setData: (t, v) => void store.set(t, v),
  }
  return { event, store }
}

describe('ChipEditor', () => {
  it('renders placeholders as non-editable chips with the tag as tooltip', () => {
    const { box } = setup('Ela ⟦1⟧disse ⟦2⟧oi⟦/2⟧⟦/1⟧ ⟦3/⟧')
    const chips = box.querySelectorAll<HTMLElement>('.chip')
    expect(chips).toHaveLength(5)
    expect([...chips].map((c) => c.textContent)).toEqual(['em', 'a', '/a', '/em', 'x = 1'])
    expect(chips[1].title).toBe('<a href="#n1">')
    expect(chips[4].title).toBe('<code>x = 1</code>')
    for (const chip of chips) expect(chip.getAttribute('contenteditable')).toBe('false')
    expect(box).toHaveTextContent('Ela emdisse aoi/a/em x = 1')
  })

  it('reports the exact placeholder string as the user types', () => {
    const { box, onChange } = setup('a ⟦1⟧b⟦/1⟧')
    box.lastChild!.after(document.createTextNode(' c'))
    fireEvent.input(box)
    expect(onChange).toHaveBeenLastCalledWith('a ⟦1⟧b⟦/1⟧ c')
  })

  it('Backspace next to a chip removes the whole chip, and validation flags it', () => {
    const { box, onChange } = setup('a ⟦3/⟧b')
    placeCaret(box.childNodes[2], 0)
    expect(fireEvent.keyDown(box, { key: 'Backspace' })).toBe(false)
    expect(box.querySelectorAll('.chip')).toHaveLength(0)
    const text = onChange.mock.lastCall![0]
    expect(text).toBe('a b')
    expect(validate(text, [spans[2]])).toEqual([expect.objectContaining({ kind: 'missing', n: 3 })])
  })

  it('Delete before a chip removes it too; elsewhere keys are left to the browser', () => {
    const { box, onChange } = setup('ab⟦3/⟧')
    placeCaret(box.childNodes[0], 1)
    expect(fireEvent.keyDown(box, { key: 'Delete' })).toBe(true)
    expect(onChange).not.toHaveBeenCalled()
    placeCaret(box.childNodes[0], 2)
    expect(fireEvent.keyDown(box, { key: 'Delete' })).toBe(false)
    expect(onChange).toHaveBeenLastCalledWith('ab')
  })

  it('Enter does not add a line; Ctrl+Enter submits; Escape cancels', () => {
    const { box, onSubmit, onCancel } = setup('a')
    expect(fireEvent.keyDown(box, { key: 'Enter' })).toBe(false)
    expect(onSubmit).not.toHaveBeenCalled()
    fireEvent.keyDown(box, { key: 'Enter', ctrlKey: true })
    fireEvent.keyDown(box, { key: 'Enter', metaKey: true })
    expect(onSubmit).toHaveBeenCalledTimes(2)
    fireEvent.keyDown(box, { key: 'Escape' })
    expect(onCancel).toHaveBeenCalledTimes(1)
  })

  it('blocks formatting commands and new paragraphs', () => {
    const { box } = setup('a')
    for (const inputType of ['formatBold', 'formatItalic', 'insertParagraph', 'insertLineBreak']) {
      const event = new InputEvent('beforeinput', { inputType, cancelable: true, bubbles: true })
      box.dispatchEvent(event)
      expect([inputType, event.defaultPrevented]).toEqual([inputType, true])
    }
    const typing = new InputEvent('beforeinput', { inputType: 'insertText', data: 'x', cancelable: true })
    box.dispatchEvent(typing)
    expect(typing.defaultPrevented).toBe(false)
  })

  it('cut and paste move a chip and keep the text valid', () => {
    const { box, onChange } = setup('one ⟦3/⟧two')
    const range = document.createRange()
    range.selectNode(box.querySelector('.chip')!)
    document.getSelection()!.removeAllRanges()
    document.getSelection()!.addRange(range)

    const cut = clipboardEvent('cut')
    box.dispatchEvent(cut.event)
    expect(cut.event.defaultPrevented).toBe(true)
    expect(cut.store.get('text/plain')).toBe('⟦3/⟧')
    expect(cut.store.get(CHIP_MIME)).toBe('⟦3/⟧')
    expect(onChange).toHaveBeenLastCalledWith('one two')

    box.normalize()
    placeCaret(box.childNodes[0], 'one two'.length)
    const paste = clipboardEvent('paste', { [CHIP_MIME]: '⟦3/⟧' })
    box.dispatchEvent(paste.event)
    expect(paste.event.defaultPrevented).toBe(true)
    expect(onChange).toHaveBeenLastCalledWith('one two⟦3/⟧')
    expect(validate(onChange.mock.lastCall![0], [spans[2]])).toEqual([])
  })

  it('pasting plain text with brackets inserts literal text', () => {
    const { box, onChange } = setup('x')
    placeCaret(box.childNodes[0], 1)
    box.dispatchEvent(clipboardEvent('paste', { 'text/plain': ' [⟦9⟧]' }).event)
    expect(onChange).toHaveBeenLastCalledWith('x [⟦⟦9⟧⟧]')
  })

  it('copy puts whole placeholders on the clipboard', () => {
    const { box } = setup('⟦1⟧ab⟦/1⟧')
    const range = document.createRange()
    range.setStart(box.querySelector('.chip')!.firstChild!, 1)
    range.setEnd(box.childNodes[1], 1)
    document.getSelection()!.removeAllRanges()
    document.getSelection()!.addRange(range)
    const copy = clipboardEvent('copy')
    box.dispatchEvent(copy.event)
    expect(copy.store.get('text/plain')).toBe('⟦1⟧a')
  })

  it('puts a missing placeholder back where the caret was', () => {
    const { box, onChange, ref } = setup('ab')
    placeCaret(box.childNodes[0], 1)
    document.dispatchEvent(new Event('selectionchange'))
    act(() => ref.current!.insert('⟦3/⟧'))
    expect(onChange).toHaveBeenLastCalledWith('a⟦3/⟧b')
    expect(box.querySelectorAll('.chip')).toHaveLength(1)
  })

  it('re-renders when the value changes from outside', () => {
    const { box, view } = setup('⟦1⟧a⟦/1⟧')
    expect(box.querySelectorAll('.chip')).toHaveLength(2)
    view.rerender(<ChipEditor value="plain" spans={spans} label="Translation" />)
    expect(box.querySelectorAll('.chip')).toHaveLength(0)
    expect(box).toHaveTextContent('plain')
  })

  it('marks itself invalid for assistive technology', () => {
    const { box } = setup('a', { invalid: true, describedBy: 'problems' })
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(box).toHaveAttribute('aria-describedby', 'problems')
  })
})
