import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import { CHECK_LABELS, diffWords, stageText, type DiffPart } from './quality'

afterEach(() => useLocale.setState({ locale: 'en' }))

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
    expect(stageText('review', 'completed', { llm_pass: true, findings: 0, flagged: 0, revised: 1, confirmed: 3 })).toBe(
      'Checks: 0 findings in 0 blocks; the engine corrected 1 block and found false alarms in 3 blocks.',
    )
    expect(stageText('review', 'failed', {})).toBe('The review stopped early.')
  })
})

describe('stage lines in other languages', () => {
  it('speak Portuguese and Spanish', () => {
    useLocale.setState({ locale: 'pt' })
    expect(stageText('analyze', 'completed', { added: 1 })).toBe('Análise: 1 nova entrada no glossário.')
    expect(stageText('review', 'completed', { llm_pass: true, findings: 5, flagged: 2, revised: 1 })).toBe(
      'Verificações: 5 problemas em 2 blocos; o mecanismo corrigiu 1 bloco.',
    )
    expect(stageText('review', 'completed', { llm_pass: true, findings: 0, flagged: 0, revised: 0, confirmed: 2 })).toBe(
      'Verificações: 0 problemas em 0 blocos; o mecanismo corrigiu 0 blocos e achou alarmes falsos em 2 blocos.',
    )
    expect(CHECK_LABELS.untranslated).toBe('Não traduzido')
    useLocale.setState({ locale: 'es' })
    expect(stageText('analyze', 'failed', {})).toBe('El análisis falló (error desconocido); la traducción continuó sin él.')
    expect(stageText('review', 'running', { llm_pass: true }, 3)).toBe('Revisando la traducción (3 bloques corregidos hasta ahora)…')
    expect(stageText('review', 'completed', { llm_pass: true, findings: 1, flagged: 1, revised: 2, confirmed: 1 })).toBe(
      'Comprobaciones: 1 problema en 1 bloque; el motor corrigió 2 bloques y encontró falsas alarmas en 1 bloque.',
    )
    expect(CHECK_LABELS.glossary).toBe('Glosario')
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
