import { describe, expect, it } from 'vitest'
import { CHECKS, diffWords, qualityOptions, qualityQuery, stageText, type DiffPart } from './quality'

const summary = {
  total: 4,
  blocks: 3,
  by_check: { glossary: 2, artifacts: 1, length_ratio: 1 },
  by_severity: { warning: 3, error: 1 },
}

describe('the quality filter', () => {
  it('lists every check with the chapter counts', () => {
    const options = qualityOptions(summary)
    expect(options.map((o) => o.value)).toEqual(['', 'any', ...CHECKS, 'revised'])
    expect(options.find((o) => o.value === 'any')?.label).toBe('With QA findings (3)')
    expect(options.find((o) => o.value === 'glossary')?.label).toBe('Glossary (2)')
    expect(options.find((o) => o.value === 'untranslated')?.label).toBe('Untranslated (0)')
    expect(options.at(-1)?.label).toBe('Corrected by the review')
  })

  it('shows no counts before they are loaded', () => {
    expect(qualityOptions(null).find((o) => o.value === 'glossary')?.label).toBe('Glossary')
  })

  it('maps to the block listing query', () => {
    expect(qualityQuery('')).toEqual({})
    expect(qualityQuery('any')).toEqual({ check: 'any' })
    expect(qualityQuery('glossary')).toEqual({ check: 'glossary' })
    expect(qualityQuery('revised')).toEqual({ revised: true })
  })
})

describe('stage lines on the Run screen', () => {
  it('describe the analysis', () => {
    expect(stageText('analyze', 'running', {})).toMatch(/^Analyzing the book/)
    expect(stageText('analyze', 'completed', { added: 1 })).toBe('Analysis: 1 new glossary entry.')
    expect(stageText('analyze', 'completed', { added: 4 })).toBe('Analysis: 4 new glossary entries.')
    expect(stageText('analyze', 'failed', { error: 'bad JSON' })).toBe('The analysis failed (bad JSON); the translation went on without it.')
    expect(stageText('analyze', 'failed', {})).toMatch(/unknown error/)
  })

  it('describe the review', () => {
    expect(stageText('review', 'running', { llm_pass: false })).toBe('Checking the translation…')
    expect(stageText('review', 'running', { llm_pass: true })).toBe('Reviewing the translation…')
    expect(stageText('review', 'running', { llm_pass: true }, 3)).toBe('Reviewing the translation (3 blocks corrected so far)…')
    expect(stageText('review', 'completed', { findings: 1, flagged: 1 })).toBe('Checks: 1 finding in 1 block.')
    expect(stageText('review', 'completed', { llm_pass: true, findings: 5, flagged: 2, revised: 2 })).toBe(
      'Checks: 5 findings in 2 blocks; the engine corrected 2 blocks.',
    )
    expect(stageText('review', 'failed', {})).toBe('The review stopped early.')
  })
})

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
