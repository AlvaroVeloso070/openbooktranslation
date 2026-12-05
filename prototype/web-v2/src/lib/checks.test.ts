import { describe, expect, it } from 'vitest'
import type { InlineSpan } from '@/api/types'
import { checkBlock, DEFAULT_RATIO, worstSeverity, type CheckOptions } from './checks'

const strong: InlineSpan[] = [{ n: 1, tag: '{http://www.w3.org/1999/xhtml}strong', void: false }]
const options: CheckOptions = { glossary: [{ term: 'fox', translation: 'raposa' }], sourceLanguage: 'en', ratio: DEFAULT_RATIO }
const source = 'The fox had not eaten since the morning, and the grapes hung high.'
const good = 'A raposa não comia desde a manhã, e as uvas pendiam lá no alto.'

const checks = (translation: string | null, src = source, spans: InlineSpan[] = []) =>
  checkBlock({ source: src, translation, spans }, options).map((f) => f.check)

describe('the review checks', () => {
  it('find nothing in a good translation', () => {
    expect(checks(good)).toEqual([])
  })

  it('skip blocks that are not translated', () => {
    expect(checks(null)).toEqual([])
  })

  it('flag lost formatting markers as errors', () => {
    const [finding] = checkBlock({ source: '⟦1⟧Moral:⟦/1⟧ Be kind.', translation: 'Moral: Seja gentil.', spans: strong }, options)
    expect(finding).toMatchObject({ check: 'placeholders', severity: 'error' })
    expect(finding.message).toContain('“strong”')
    expect(checks('⟦1⟧Moral:⟦/1⟧ Seja gentil.', '⟦1⟧Moral:⟦/1⟧ Be kind.', strong)).toEqual([])
  })

  it('flag translations much shorter or longer than the original', () => {
    expect(checks('A raposa não comia.')).toEqual(['length_ratio'])
    expect(checks(`${good} ${good} ${good}`)).toEqual(['length_ratio'])
    // Short sources are not length-checked.
    expect(checks('Raposa e uvas, uma fábula antiga', 'Fox and grapes')).toEqual([])
  })

  it('flag text left in the original language', () => {
    expect(checks(source)).toContain('untranslated')
    expect(checks('The fox had not eaten since the morning, and grapes hung high.')).toContain('untranslated')
    // A short identical text (a name) is fine.
    expect(checks('Aesop', 'Aesop')).toEqual([])
  })

  it('flag glossary terms translated another way', () => {
    expect(checks(good.replace('raposa', 'zorra'))).toEqual(['glossary'])
    // Whole words only: "foxglove" is not "fox".
    expect(checks('Uma dedaleira crescia junto ao muro de pedra da fazenda.', 'A foxglove grew by the stone wall of the farm.')).toEqual([])
  })

  it('flag markup that leaked into the text', () => {
    expect(checks(`${good}</p>`)).toEqual(['artifacts'])
    expect(checks('```\n' + good + '\n```')).toEqual(['artifacts'])
    expect(checks('A tag <p> abre um parágrafo em HTML.', 'The <p> tag opens a paragraph in HTML.')).toEqual([])
  })

  it('rank severities', () => {
    expect(worstSeverity([])).toBeNull()
    expect(worstSeverity([{ severity: 'warning' }, { severity: 'error' }, { severity: 'info' }])).toBe('error')
  })
})
