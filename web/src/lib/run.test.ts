import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { JobStatus } from '@/lib/api/types'
import { formatCountdown, runControls, secondsUntil, startCountdown } from './run'

describe('runControls', () => {
  const state = (status: JobStatus | null, extra: Partial<Parameters<typeof runControls>[0]> = {}) =>
    runControls({ status, running: status === 'running', remaining: 5, pending: null, ...extra })

  it.each([
    [null, { start: true, pause: false, resume: false, cancel: false }],
    ['running', { start: false, pause: true, resume: false, cancel: true }],
    ['paused', { start: false, pause: false, resume: true, cancel: true }],
    ['completed', { start: true, pause: false, resume: false, cancel: false }],
    ['failed', { start: true, pause: false, resume: false, cancel: false }],
    ['cancelled', { start: true, pause: false, resume: false, cancel: false }],
    ['interrupted', { start: true, pause: false, resume: false, cancel: false }],
  ] as const)('%s', (status, expected) => {
    expect(state(status)).toEqual(expected)
  })

  it('disables Start when nothing is left to translate', () => {
    expect(state('completed', { remaining: 0 }).start).toBe(false)
    expect(state(null, { remaining: 0 }).start).toBe(false)
  })

  it('disables everything while a request waits for its event', () => {
    for (const pending of ['start', 'pause', 'resume', 'cancel'] as const) {
      expect(Object.values(state('running', { pending }))).toEqual([false, false, false, false])
      expect(Object.values(state('paused', { pending }))).toEqual([false, false, false, false])
    }
  })

  it('offers nothing while the analysis runs', () => {
    for (const status of [null, 'completed', 'paused'] as const) {
      expect(Object.values(state(status, { analyzing: true }))).toEqual([false, false, false, false])
    }
  })

  it('offers nothing for a job another process runs', () => {
    expect(state('running', { running: false })).toEqual({
      start: false,
      pause: false,
      resume: false,
      cancel: false,
    })
  })
})

describe('countdown', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('formats seconds', () => {
    expect(formatCountdown(5)).toBe('0:05')
    expect(formatCountdown(75)).toBe('1:15')
    expect(formatCountdown(3725)).toBe('1:02:05')
    expect(secondsUntil(null, 0)).toBeNull()
    expect(secondsUntil('nonsense', 0)).toBeNull()
  })

  it('ticks every second and finishes once at zero', () => {
    vi.setSystemTime(new Date('2026-12-04T10:00:00Z'))
    const ticks: number[] = []
    const done = vi.fn()
    startCountdown('2026-12-04T10:00:03Z', (s) => ticks.push(s), done)
    expect(ticks).toEqual([3])
    vi.advanceTimersByTime(2000)
    expect(ticks).toEqual([3, 2, 1])
    expect(done).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1000)
    expect(ticks.at(-1)).toBe(0)
    expect(done).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(5000)
    expect(done).toHaveBeenCalledTimes(1)
  })

  it('finishes at once when the time has passed, and can be stopped', () => {
    vi.setSystemTime(new Date('2026-12-04T10:00:00Z'))
    const done = vi.fn()
    startCountdown('2026-12-04T09:00:00Z', () => undefined, done)
    expect(done).toHaveBeenCalledTimes(1)
    const later = vi.fn()
    const stop = startCountdown('2026-12-04T10:00:02Z', () => undefined, later)
    stop()
    vi.advanceTimersByTime(5000)
    expect(later).not.toHaveBeenCalled()
  })
})
