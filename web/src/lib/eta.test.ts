import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import { createEta, estimate, formatDuration, formatRemaining, pauseEta, rate, recordChunk, resumeEta, type EtaState } from './eta'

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

describe('rate with timed chunks (parallel requests)', () => {
  // Four workers start together; each chunk (100 tokens) takes about 60 s: 400 tokens a minute.
  const burst = (start: number, workers = 4) => [0, 500, 1000, 1500].map((offset) => ({ at: start + offset, tokens: 100, elapsed: 60_000 + offset, workers }))

  it('is not fooled by answers that arrive in bursts', () => {
    const samples = [...burst(60_000), ...burst(121_500)]
    const untimed = (n: number) => samples.slice(0, n).reduce((s, { at, tokens }) => recordChunk(s, { at, tokens }), createEta())
    const timed = (n: number) => samples.slice(0, n).reduce((s, sample) => recordChunk(s, sample), createEta())
    const perMinute = (s: EtaState) => (rate(s) ?? 0) * 60_000

    // Three answers within a second: the time between them says 12 000 tokens a minute.
    expect(perMinute(untimed(3))).toBeCloseTo(12_000)
    expect(perMinute(timed(3))).toBeCloseTo((4 * 300 * 60_000) / (3 * 60_000 + 1500), 3) // ≈ 397
    // Still far off after two rounds; the workers' own timing is right from the start.
    expect(perMinute(untimed(8))).toBeGreaterThan(600)
    expect(perMinute(timed(8))).toBeCloseTo((4 * 800 * 60_000) / (8 * 60_000 + 2 * 3000), 3)
  })

  it('counts the workers still running', () => {
    const s = [...burst(60_000).slice(0, 3), { at: 62_000, tokens: 100, elapsed: 60_000, workers: 1 }].reduce(
      (state, sample) => recordChunk(state, sample),
      createEta(),
    )
    // One worker left: its own speed, 100 tokens a minute.
    expect((rate(s) ?? 0) * 60_000).toBeCloseTo((400 * 60_000) / (4 * 60_000 + 1500), 3)
  })

  it('falls back to the time between chunks when one is not timed', () => {
    const s = feed(
      burst(0)
        .slice(0, 2)
        .reduce((state, sample) => recordChunk(state, sample), createEta()),
      [[2000, 100]],
    )
    expect(rate(s)).toBeCloseTo(200 / 2000)
  })

  it('has no rate without time or workers', () => {
    const s = [0, 1, 2].reduce((state, i) => recordChunk(state, { at: i, tokens: 100, elapsed: 0, workers: 2 }), createEta())
    expect(rate(s)).toBeNull()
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

describe('formatDuration', () => {
  it('says seconds, minutes, hours and days', () => {
    expect(formatDuration(-5)).toBe('0 s')
    expect(formatDuration(45_400)).toBe('45 s')
    expect(formatDuration(12 * 60_000 + 59_000)).toBe('12 min')
    expect(formatDuration((2 * 60 + 5) * 60_000)).toBe('2 h 05 min')
    expect(formatDuration(27 * 3_600_000)).toBe('1 d 3 h')
    expect(formatDuration(48 * 3_600_000)).toBe('2 d')
  })
})
