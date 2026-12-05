import { describe, expect, it } from 'vitest'
import { diffWords, type DiffPart } from './diff'

describe('the word diff', () => {
  const join = (parts: DiffPart[], kinds: DiffPart['kind'][]) =>
    parts
      .filter((p) => kinds.includes(p.kind))
      .map((p) => p.text)
      .join('')

  it('marks replaced words', () => {
    const parts = diffWords('A raposa viu as uvas.', 'A raposa avistou as uvas.')
    expect(parts).toEqual([
      { kind: 'same', text: 'A raposa ' },
      { kind: 'removed', text: 'viu' },
      { kind: 'added', text: 'avistou' },
      { kind: 'same', text: ' as uvas.' },
    ])
  })

  it('rebuilds both texts', () => {
    const before = 'The ⟦1⟧fox⟧ ran  away, far away.'
    const after = 'A ⟦1⟧raposa⟧ fugiu para longe, far away!'
    const parts = diffWords(before, after)
    expect(join(parts, ['same', 'removed'])).toBe(before)
    expect(join(parts, ['same', 'added'])).toBe(after)
  })

  it('handles empty and identical texts', () => {
    expect(diffWords('', '')).toEqual([])
    expect(diffWords('same', 'same')).toEqual([{ kind: 'same', text: 'same' }])
    expect(diffWords('', 'new')).toEqual([{ kind: 'added', text: 'new' }])
    expect(diffWords('old text', '')).toEqual([{ kind: 'removed', text: 'old text' }])
  })

  it('gives up on very long texts', () => {
    const before = Array.from({ length: 600 }, (_, i) => `w${i}`).join(' ')
    const after = Array.from({ length: 600 }, (_, i) => `v${i}`).join(' ')
    expect(diffWords(before, after)).toEqual([
      { kind: 'removed', text: before },
      { kind: 'added', text: after },
    ])
  })
})
