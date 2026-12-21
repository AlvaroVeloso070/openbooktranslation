import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import type { EngineOut, JobEvent } from '@/lib/api/types'
import { rate } from '@/lib/eta'
import { job, project } from '@/lib/testing/fixtures'
import {
  applyRateEvent,
  chapterTitle,
  freshRates,
  costText,
  currentChapter,
  groupFailedBlocks,
  mergeFailures,
  overallProgress,
  percentText,
  phaseText,
  ratesFromEvents,
  remainingBlocks,
  remainingTokens,
  reviewView,
  runPhase,
  stageTimes,
} from './runView'

const engine = (overrides: Partial<EngineOut> = {}): EngineOut => ({
  id: 'anthropic-api',
  display_name: 'Anthropic API',
  subscription_based: false,
  setup_hint: '',
  capabilities: { structured_output: true, reports_usage: true, supports_effort: true, subscription_based: false, review_scope: 'findings' },
  ...overrides,
})

describe('progress', () => {
  it('counts tokens and paragraphs left', () => {
    const book = project({ progress: { pending: 3, in_progress: 1, done: 4, failed: 2, edited: 0, total: 10 } })
    expect(remainingTokens(book)).toBe(600)
    expect(remainingTokens(project({ tokens: 10, tokens_done: 20 }))).toBe(0)
    expect(remainingBlocks(book)).toBe(6)
  })

  it('finds the chapter being translated', () => {
    const book = project()
    expect(currentChapter(book)).toBe(0)
    const busy = project({
      documents: book.documents.map((d) => (d.idx === 1 ? { ...d, progress: { ...d.progress, in_progress: 2 } } : d)),
    })
    expect(currentChapter(busy)).toBe(1)
    expect(currentChapter(project({ documents: [] }))).toBe(-1)
    expect(chapterTitle(project({ documents: [{ ...book.documents[0], title: null }] }), 0)).toBe('Part 1')
  })

  it('uses the stream counts for a whole-book run, else the project counts', () => {
    const book = project()
    const live = { done: 6, failed: 1, pending: 3, total: 10 }
    expect(overallProgress(book, live, job())).toEqual({ done: 6, failed: 1, total: 10 })
    expect(overallProgress(book, live, job({ scope: [0] }))).toEqual({ done: 4, failed: 0, total: 10 })
    expect(overallProgress(book, null, job())).toEqual({ done: 4, failed: 0, total: 10 })
  })

  it('never shows 100% before the last paragraph', () => {
    expect(percentText({ done: 999, failed: 0, total: 1000 })).toBe('99%')
    expect(percentText({ done: 1000, failed: 0, total: 1000 })).toBe('100%')
    expect(percentText({ done: 0, failed: 0, total: 0 })).toBe('0%')
  })
})

describe('rates', () => {
  let seq = 0
  const at = (minute: number) => new Date(Date.UTC(2026, 11, 6, 13, minute)).toISOString()
  const ev = (type: JobEvent['type'], minute: number, data: Record<string, unknown> = {}): JobEvent => ({
    seq: ++seq,
    type,
    project: 'book',
    job_id: 1,
    at: at(minute),
    data,
  })
  const chunk = (minute: number) => ev('chunk.completed', minute, { tokens: 100, block_ids: ['0:1', '0:2'] })
  const perMinute = (r: number | null) => (r === null ? null : r * 60_000)

  it("measures the speed from a snapshot's recent chunks", () => {
    const rates = ratesFromEvents([ev('job.started', 0), chunk(1), chunk(2), chunk(3)])
    // The first chunk opens the window: two chunks of 2 paragraphs (100 tokens) in two minutes.
    expect(perMinute(rate(rates.blocks))).toBeCloseTo(2)
    expect(perMinute(rate(rates.tokens))).toBeCloseTo(100)
  })

  it("uses the runner's timing of each chunk", () => {
    // Two workers, each chunk of 2 paragraphs taking one minute: 4 paragraphs a minute.
    const timed = (minute: number) => ev('chunk.completed', minute, { tokens: 100, block_ids: ['0:1', '0:2'], elapsed_ms: 60_000, workers: 2 })
    const rates = ratesFromEvents([ev('job.started', 0), timed(1), timed(1), timed(2)])
    expect(perMinute(rate(rates.blocks))).toBeCloseTo(4)
    expect(perMinute(rate(rates.tokens))).toBeCloseTo(200)
  })

  it('leaves a pause out of the speed', () => {
    const rates = ratesFromEvents([chunk(1), chunk(2), ev('job.paused', 2), ev('job.resumed', 12), chunk(13)])
    expect(perMinute(rate(rates.blocks))).toBeCloseTo(2)
  })

  it('has no speed without enough chunks, and ignores other events', () => {
    expect(rate(ratesFromEvents([]).blocks)).toBeNull()
    expect(rate(ratesFromEvents([chunk(1), chunk(2)]).blocks)).toBeNull()
    const rates = freshRates()
    expect(applyRateEvent(rates, ev('job.progress', 1, { done: 1 }))).toBe(rates)
  })
})

describe('run phase', () => {
  const o = (done: number, failed = 0, total = 10) => ({ done, failed, total })

  it('follows the job and the pause reason', () => {
    expect(runPhase(job(), true, null, o(4), 6)).toBe('running')
    expect(runPhase(job(), false, null, o(4), 6)).toBe('starting')
    const paused = job({ status: 'paused', reason: 'rate_limited' })
    expect(runPhase(paused, false, null, o(4), 6)).toBe('rate_limited')
    expect(runPhase(paused, false, { reason: 'auth_required', resumeAfter: null, message: null, hint: null }, o(4), 6)).toBe('auth_required')
    expect(runPhase(job({ status: 'paused', reason: 'user' }), false, null, o(4), 6)).toBe('paused')
    expect(runPhase(job({ status: 'failed' }), false, null, o(4), 6)).toBe('job_failed')
    expect(runPhase(job({ status: 'interrupted' }), false, null, o(4), 6)).toBe('interrupted')
  })

  it('says what is left once no job runs', () => {
    expect(runPhase(job({ status: 'completed' }), false, null, o(10), 0)).toBe('done')
    expect(runPhase(job({ status: 'completed' }), false, null, o(8, 2), 2)).toBe('needs_retry')
    expect(runPhase(job({ status: 'cancelled' }), false, null, o(4), 6)).toBe('stopped')
    expect(runPhase(null, false, null, o(0), 10)).toBe('not_started')
  })

  it('writes the status line', () => {
    const book = project()
    expect(phaseText('running', book, 0)).toBe('Translating One')
    expect(phaseText('running', project({ documents: [] }), 0)).toBe('Finishing up')
    expect(phaseText('needs_retry', book, 1)).toBe('1 paragraph needs another try')
    expect(phaseText('needs_retry', book, 3)).toBe('3 paragraphs need another try')
    expect(phaseText('rate_limited', book, 0)).toBe('Waiting for the rate limit')
  })
})

describe('in other languages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('writes the status line, the chapter fallback and the cost in the current language', () => {
    const book = project()
    useLocale.setState({ locale: 'es' })
    expect(phaseText('running', book, 0)).toBe('Traduciendo One')
    expect(phaseText('needs_retry', book, 1)).toBe('1 párrafo necesita otro intento')
    expect(phaseText('needs_retry', book, 3)).toBe('3 párrafos necesitan otro intento')
    expect(phaseText('not_started', book, 0)).toBe('Sin iniciar')
    expect(chapterTitle(project({ documents: [{ ...book.documents[0], title: null }] }), 0)).toBe('Parte 1')
    expect(costText(book.usage, engine({ subscription_based: true }))).toBe('Incluido en tu plan')
    useLocale.setState({ locale: 'pt' })
    expect(phaseText('rate_limited', book, 0)).toBe('Aguardando o limite de uso')
    expect(groupFailedBlocks([{ id: '0000-00001', document_idx: 0, error: null }])[0].error).toBe('A tradução falhou.')
  })
})

describe('failures', () => {
  it('groups stored failures by chapter and error', () => {
    const groups = groupFailedBlocks([
      { id: '0000-00001', document_idx: 0, error: 'timeout' },
      { id: '0000-00002', document_idx: 0, error: 'timeout' },
      { id: '0001-00001', document_idx: 1, error: 'timeout' },
      { id: '0001-00002', document_idx: 1, error: null },
    ])
    expect(groups.map((g) => [g.doc, g.error, g.blockIds.length])).toEqual([
      [0, 'timeout', 2],
      [1, 'timeout', 1],
      [1, 'The translation failed.', 1],
    ])
  })

  it('adds live failures that are not stored yet, without the retried ones', () => {
    const stored = groupFailedBlocks([{ id: '0000-00001', document_idx: 0, error: 'timeout' }])
    const live = [
      { blockIds: ['0000-00001'], error: 'timeout', kind: 'EngineUnavailable' },
      { blockIds: ['0001-00004', '0001-00005'], error: 'refused', kind: 'ContentRefused' },
    ]
    const merged = mergeFailures(live, stored, new Set(['0001-00005']))
    expect(merged.map((g) => [g.doc, g.blockIds])).toEqual([
      [0, ['0000-00001']],
      [1, ['0001-00004']],
    ])
  })

  it('describes the cost', () => {
    const usage = project().usage
    expect(costText({ ...usage, cost_usd: 1.234 }, engine())).toBe('$1.23')
    expect(costText(usage, engine({ subscription_based: true }))).toBe('Included in your plan')
    expect(costText(usage, engine({ id: 'ollama' }))).toBe('Free')
    expect(costText(usage, engine())).toBe('Not reported')
  })
})

describe('review', () => {
  const at = (minute: number) => `2026-12-04T10:0${minute}:00Z`
  const progress = (done: number, blocks: number, minute: number): JobEvent => ({
    seq: minute + 1,
    type: 'review.progress',
    project: 'b',
    job_id: 1,
    at: at(minute),
    data: { done, total: 20, blocks, corrected: 0 },
  })
  const none = { analyze_ms: 0, translate_ms: 0, review_ms: 0, current_stage: null, current_started_at: null }

  it('measures the reviewed paragraphs a minute, from the first event on, and leaves pauses out', () => {
    const rates = ratesFromEvents([progress(0, 0, 0), progress(5, 5, 1), progress(10, 5, 2)])
    expect(rate(rates.review)! * 60_000).toBeCloseTo(5)
    // The translation's rates are untouched.
    expect(rates.tokens.window).toHaveLength(0)
    const paused = applyRateEvent(rates, { ...progress(0, 0, 3), type: 'job.paused', data: {} })
    expect(paused.review.pausedAt).toBe(Date.parse(at(3)))
    const resumed = applyRateEvent(paused, { ...progress(0, 0, 9), type: 'job.resumed', data: {} })
    expect(resumed.review.window[0].at).toBe(Date.parse(at(6)))
  })

  it('shows the checks, then the pass, then the end', () => {
    expect(reviewView(undefined, null, 0, none)).toBeNull()
    expect(reviewView({ status: 'running', data: {} }, null, 0, none)).toEqual({ status: 'checking', done: 0, total: 0, corrected: null, pct: null })
    expect(reviewView({ status: 'running', data: {} }, { done: 5, total: 20, corrected: 1 }, 2, none)).toEqual({
      status: 'running',
      done: 5,
      total: 20,
      corrected: 2,
      pct: 25,
    })
    expect(reviewView({ status: 'running', data: {} }, { done: 0, total: 0, corrected: 0 }, 0, none)?.pct).toBe(100)
    expect(reviewView({ status: 'completed', data: { revised: 3 } }, { done: 20, total: 20, corrected: 3 }, 3, none)).toMatchObject({
      status: 'done',
      corrected: 3,
      pct: 100,
    })
    expect(reviewView({ status: 'completed', data: {} }, null, 4, none)?.corrected).toBe(4)
  })

  it('falls back on what the book recorded when the stream says nothing', () => {
    expect(reviewView(undefined, null, 0, { ...none, current_stage: 'review', current_started_at: at(0) })?.status).toBe('checking')
    expect(reviewView(undefined, null, 0, { ...none, review_ms: 5000 })).toEqual({ status: 'done', done: 0, total: 0, corrected: null, pct: 100 })
  })

  it('adds the running stage’s time up to now', () => {
    expect(stageTimes(none, 0)).toBeNull()
    const durations = { analyze_ms: 1000, translate_ms: 60_000, review_ms: 0, current_stage: 'review' as const, current_started_at: at(0) }
    expect(stageTimes(durations, Date.parse(at(2)))).toEqual({ preparation: 1000, translation: 60_000, review: 120_000, total: 181_000 })
    expect(stageTimes({ ...none, current_stage: 'translate', current_started_at: at(1) }, Date.parse(at(0)))).toEqual({
      preparation: 0,
      translation: 0,
      review: 0,
      total: 0,
    })
  })

  it('says the translation is done while the review runs', () => {
    const done = project({ documents: project().documents.map((d) => ({ ...d, progress: { ...d.progress, pending: 0, in_progress: 0 } })) })
    expect(phaseText('running', done, 0, true)).toBe('Translated · reviewing')
    expect(phaseText('running', done, 0)).toBe('Finishing up')
  })
})
