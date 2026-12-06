import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import type { JobEvent } from '@/lib/api/types'
import { job } from '@/lib/testing/fixtures'
import { FEED_LIMIT, activityFromEndedJob, activityFromEvent, describeActivity, pushActivity, type ActivityItem } from './activity'

const event = (type: JobEvent['type'], data: Record<string, unknown> = {}): JobEvent => ({
  seq: 1,
  type,
  project: 'three-fables',
  job_id: 1,
  at: '2026-12-04T10:00:00Z',
  data,
})

const chapter = (idx: number) => ['One', 'Two'][idx] ?? `Part ${idx + 1}`
const text = (e: JobEvent) => {
  const item = activityFromEvent(e)
  return item ? describeActivity({ ...item, id: 1 }, chapter) : null
}

afterEach(() => useLocale.setState({ locale: 'en' }))

describe('activity feed', () => {
  it('ends the run for a job that ended before its stream connected', () => {
    const at = Date.parse('2026-12-04T10:00:05Z')
    expect(activityFromEndedJob(job({ status: 'completed', finished_at: '2026-12-04T10:00:05Z' }))).toEqual({ at, kind: 'completed' })
    expect(activityFromEndedJob(job({ status: 'cancelled', finished_at: '2026-12-04T10:00:05Z' }))).toEqual({ at, kind: 'cancelled' })
    expect(activityFromEndedJob(job({ status: 'failed', reason: 'disk full', finished_at: '2026-12-04T10:00:05Z' }))).toEqual({
      at,
      kind: 'job_failed',
      error: 'disk full',
    })
    expect(activityFromEndedJob(job({ status: 'interrupted' }))).toBeNull()
  })

  it('describes chunks by chapter and paragraph count', () => {
    expect(text(event('chunk.completed', { block_ids: ['0001-00001', '0001-00002'], tokens: 40 }))).toEqual({ text: 'Two: 2 paragraphs' })
    expect(text(event('chunk.failed', { block_ids: ['0000-00003'], error: 'The reply was not valid JSON', kind: 'InvalidOutput' }))).toEqual({
      text: 'One: 1 paragraph failed. The reply was not valid JSON.',
      tone: 'warn',
    })
    expect(activityFromEvent(event('chunk.completed', { block_ids: [] }))).toBeNull()
  })

  it('names pauses by their reason', () => {
    expect(text(event('job.paused', { reason: 'rate_limited' }))?.text).toBe('Rate limit reached, waiting')
    expect(text(event('job.paused', { reason: 'auth_required' }))?.text).toBe('The engine needs you to sign in')
    expect(text(event('job.paused', { reason: 'user' }))).toEqual({ text: 'Paused', tone: 'muted' })
  })

  it('covers the lifecycle and the quality stages, and skips progress', () => {
    expect(text(event('job.started'))?.text).toBe('Translation started')
    expect(text(event('job.resumed'))?.text).toBe('Resumed')
    expect(text(event('job.completed'))).toEqual({ text: 'Translation finished', tone: 'ok' })
    expect(text(event('job.cancelled'))?.text).toBe('Stopped. Finished paragraphs are kept.')
    expect(text(event('job.failed', { error: 'disk full' }))?.text).toBe('The run stopped: disk full')
    expect(text(event('job.failed'))?.text).toBe('The run stopped because of an error')
    expect(text(event('stage.started', { stage: 'analyze' }))?.text).toBe('Analyzing the book for names, terms and style…')
    expect(text(event('stage.completed', { stage: 'review', findings: 2, flagged: 1, llm_pass: false }))?.text).toBe('Checks: 2 findings in 1 block.')
    expect(text(event('stage.failed', { stage: 'review' }))?.tone).toBe('warn')
    expect(activityFromEvent(event('stage.started', { stage: 'other' }))).toBeNull()
    expect(activityFromEvent(event('job.progress', { done: 1 }))).toBeNull()
    expect(activityFromEvent(event('chunk.revised', { block_ids: ['0000-00001'] }))).toBeNull()
  })

  it('describes the title stage, and skips a title that was not saved', () => {
    expect(text(event('stage.started', { stage: 'metadata' }))).toEqual({ text: 'Translating the title…', tone: 'muted' })
    expect(text(event('stage.completed', { stage: 'metadata', title: 'Três Fábulas', authors: ['Esopo'], saved: true }))).toEqual({
      text: 'Title translated: “Três Fábulas”',
      tone: 'muted',
    })
    expect(activityFromEvent(event('stage.completed', { stage: 'metadata', title: null, authors: null, saved: false }))).toBeNull()
    expect(text(event('stage.failed', { stage: 'metadata', error: 'The engine is unavailable', kind: 'EngineUnavailable' }))).toEqual({
      text: 'Could not translate the title: The engine is unavailable',
      tone: 'warn',
    })
    expect(text(event('stage.failed', { stage: 'metadata' }))).toEqual({ text: 'Could not translate the title.', tone: 'warn' })
  })

  it('writes the lines in the current language when they are shown', () => {
    const chunk = activityFromEvent(event('chunk.failed', { block_ids: ['0000-00003', '0000-00004'] }))!
    const title = activityFromEvent(event('stage.started', { stage: 'metadata' }))!
    useLocale.setState({ locale: 'pt' })
    expect(describeActivity({ ...chunk, id: 1 }, chapter).text).toBe('One: 2 parágrafos falharam. O mecanismo não conseguiu traduzir.')
    expect(describeActivity({ ...title, id: 2 }, chapter).text).toBe('Traduzindo o título…')
    expect(text(event('job.paused', { reason: 'rate_limited' }))?.text).toBe('Limite de uso atingido, aguardando')
    useLocale.setState({ locale: 'es' })
    expect(describeActivity({ ...chunk, id: 1 }, chapter).text).toBe('One: 2 párrafos fallaron. El motor no pudo traducirlo.')
    expect(text(event('job.failed', { error: 'disco lleno' }))?.text).toBe('La ejecución se detuvo: disco lleno')
  })

  it('keeps the newest lines first, up to the limit', () => {
    let feed: ActivityItem[] = []
    for (let i = 0; i < FEED_LIMIT + 5; i++) feed = pushActivity(feed, { id: i, at: i, kind: 'started' })
    expect(feed).toHaveLength(FEED_LIMIT)
    expect(feed[0].id).toBe(FEED_LIMIT + 4)
  })
})
