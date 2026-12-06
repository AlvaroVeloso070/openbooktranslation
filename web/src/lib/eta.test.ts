import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import { createEta, estimate, formatRemaining, pauseEta, rate, recordChunk, resumeEta, type EtaState } from './eta'

function feed(state: EtaState, samples: [number, number][]): EtaState {
  return samples.reduce((s, [at, tokens]) => recordChunk(s, { at, tokens }), state)
}

describe('rate', () => {
  it('is null until there are enough samples', () => {
    const s = feed(createEta(), [
      [0, 100],
      [1000, 100],
    ])
    expect(rate(s)).toBeNull()
  })

  it('measures tokens per ms over the window, ignoring the opening sample', () => {
    const s = feed(createEta(), [
      [0, 999],
      [1000, 100],
      [2000, 100],
    ])
    expect(rate(s)).toBeCloseTo(200 / 2000)
  })

  it('keeps only the most recent samples', () => {
    let s = createEta()
    for (let i = 0; i < 10; i++) s = recordChunk(s, { at: i * 1000, tokens: 10 }, { windowSize: 4, minSamples: 3 })
    expect(s.window).toHaveLength(4)
    expect(s.window[0].at).toBe(6000)
  })

  it('sorts samples that arrive out of order (parallel requests)', () => {
    const s = feed(createEta(), [
      [2000, 50],
      [0, 50],
      [1000, 50],
    ])
    expect(s.window.map((x) => x.at)).toEqual([0, 1000, 2000])
  })
})

describe('pauses', () => {
  it('do not count as slow progress', () => {
    let s = feed(createEta(), [
      [0, 100],
      [1000, 100],
    ])
    s = pauseEta(s, 1000)
    s = resumeEta(s, 61_000)
    s = feed(s, [[62_000, 100]])
    expect(rate(s)).toBeCloseTo(200 / 2000)
  })

  it('ignore a second pause and a resume without a pause', () => {
    let s = pauseEta(createEta(), 10)
    expect(pauseEta(s, 20).pausedAt).toBe(10)
    s = resumeEta(createEta(), 50)
    expect(s.pausedAt).toBeNull()
  })
})

describe('estimate', () => {
  it('is calculating with too few samples', () => {
    expect(estimate(createEta(), 500, 0)).toEqual({ remainingMs: null, finishAt: null, tokensPerMinute: null })
  })

  it('projects remaining tokens at the measured rate', () => {
    const s = feed(createEta(), [
      [0, 1],
      [1000, 100],
      [2000, 100],
    ])
    const e = estimate(s, 1000, 5000)
    expect(e.remainingMs).toBeCloseTo(10_000)
    expect(e.finishAt).toBeCloseTo(15_000)
    expect(e.tokensPerMinute).toBeCloseTo(6000)
  })

  it('is zero when nothing is left', () => {
    expect(estimate(createEta(), 0, 7).remainingMs).toBe(0)
  })
})

describe('formatRemaining', () => {
  it.each([
    [null, 'Estimating time left…'],
    [0, 'Finishing'],
    [20_000, 'Less than a minute left'],
    [12 * 60_000, 'About 12 min left'],
    [60 * 60_000, 'About 1 h left'],
    [(2 * 60 + 13) * 60_000, 'About 2 h 15 min left'],
    [(2 * 60 + 58) * 60_000, 'About 3 h left'],
    [26 * 3_600_000, 'About 1 d 2 h left'],
    [48 * 3_600_000, 'About 2 d left'],
  ])('%s ms → %s', (ms, text) => {
    expect(formatRemaining(ms)).toBe(text)
  })
})

describe('formatRemaining in other languages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('speaks Portuguese and Spanish', () => {
    useLocale.setState({ locale: 'pt' })
    expect(formatRemaining(null)).toBe('Calculando o tempo restante…')
    expect(formatRemaining((2 * 60 + 13) * 60_000)).toBe('Faltam cerca de 2 h 15 min')
    useLocale.setState({ locale: 'es' })
    expect(formatRemaining(12 * 60_000)).toBe('Quedan unos 12 min')
    expect(formatRemaining(20_000)).toBe('Falta menos de un minuto')
  })
})
