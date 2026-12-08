import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { JobEvent } from '@/lib/api/types'
import { job } from '@/lib/testing/fixtures'
import { asEventSource, MockEventSource } from '@/lib/testing/mockEventSource'
import { JobStream, settles } from './jobStream'
import { useJobStream } from './useJobStream'

const progress = { done: 1, failed: 0, pending: 9, total: 10 }

function event(type: JobEvent['type'], data: Record<string, unknown> = {}, seq = 1): JobEvent {
  return { seq, type, project: 'book', job_id: 1, at: '2026-12-04T10:00:00Z', data }
}

function stream(onEvent?: (e: JobEvent) => void) {
  const s = new JobStream('book', 1, {
    EventSource: asEventSource(MockEventSource),
    reconnectDelay: () => 1000,
    onEvent,
  })
  s.connect()
  return s
}

const snapshot = (overrides = {}) => ({ project: 'book', job: job(overrides), progress, running: true })

beforeEach(() => {
  MockEventSource.reset()
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('JobStream', () => {
  it('starts from the snapshot', () => {
    const s = stream()
    expect(MockEventSource.last.url).toBe('/api/projects/book/jobs/1/events')
    MockEventSource.last.open()
    MockEventSource.last.emit('snapshot', snapshot())
    const state = s.getState()
    expect(state.connected).toBe(true)
    expect(s.status).toBe('running')
    expect(state.running).toBe(true)
    expect(state.progress).toEqual(progress)
  })

  it('notifies subscribers with a new state object on every change', () => {
    const s = stream()
    const listener = vi.fn()
    const unsubscribe = s.subscribe(listener)
    const before = s.getState()
    MockEventSource.last.emit('snapshot', snapshot())
    expect(listener).toHaveBeenCalled()
    expect(s.getState()).not.toBe(before)
    unsubscribe()
    listener.mockClear()
    MockEventSource.last.emit('job.progress', event('job.progress', progress), 'r-1')
    expect(listener).not.toHaveBeenCalled()
  })

  it('applies events: progress, failed chunks, pause and resume', () => {
    const seen: string[] = []
    const s = stream((e) => seen.push(e.type))
    const source = MockEventSource.last
    source.emit('snapshot', snapshot())
    source.emit('job.progress', event('job.progress', { done: 5, failed: 1, pending: 4, total: 10 }), 'run-2')
    expect(s.getState().progress).toEqual({ done: 5, failed: 1, pending: 4, total: 10 })
    source.emit('chunk.failed', event('chunk.failed', { block_ids: ['0001-00001'], error: 'refused', kind: 'ContentRefused' }), 'run-3')
    expect(s.getState().failedChunks).toEqual([{ blockIds: ['0001-00001'], error: 'refused', kind: 'ContentRefused' }])
    source.emit('chunk.failed', event('chunk.failed', {}), 'run-3b')
    expect(s.getState().failedChunks[1]).toEqual({ blockIds: [], error: 'The engine could not translate this chunk.', kind: 'EngineError' })

    source.emit('job.paused', event('job.paused', { reason: 'rate_limited', resume_after: '2026-12-04T11:00:00Z', message: 'limit', ...progress }), 'run-4')
    expect(s.status).toBe('paused')
    expect(s.getState().running).toBe(false)
    expect(s.getState().pause).toEqual({ reason: 'rate_limited', resumeAfter: '2026-12-04T11:00:00Z', message: 'limit', hint: null })
    expect(s.getState().job?.resume_after).toBe('2026-12-04T11:00:00Z')
    expect(s.getState().closed).toBe(false)

    source.emit('job.resumed', event('job.resumed', {}), 'run-5')
    expect(s.status).toBe('running')
    expect(s.getState().pause).toBeNull()
    expect(seen).toEqual(['job.progress', 'chunk.failed', 'chunk.failed', 'job.paused', 'job.resumed'])
    expect(s.lastEventId).toBe('run-5')
  })

  it('tracks the quality stages and the review corrections', () => {
    const s = stream()
    const source = MockEventSource.last
    source.emit('snapshot', snapshot())
    source.emit('stage.started', event('stage.started', { stage: 'analyze' }), 'run-1')
    expect(s.getState().stages.analyze?.status).toBe('running')
    source.emit('stage.failed', event('stage.failed', { stage: 'analyze', error: 'bad JSON', kind: 'InvalidOutput' }), 'run-2')
    expect(s.getState().stages.analyze).toEqual({ status: 'failed', data: { stage: 'analyze', error: 'bad JSON', kind: 'InvalidOutput' } })
    source.emit('stage.started', event('stage.started', { stage: 'review', llm_pass: true }), 'run-3')
    source.emit('chunk.revised', event('chunk.revised', { block_ids: ['a', 'b'] }), 'run-4')
    source.emit('chunk.revised', event('chunk.revised', {}), 'run-5')
    source.emit('stage.completed', event('stage.completed', { stage: 'review', findings: 3, revised: 2 }), 'run-6')
    source.emit('stage.completed', event('stage.completed', { stage: 'other' }), 'run-7')
    source.emit('stage.completed', event('stage.completed', { stage: 'metadata', title: 'Fábulas', authors: [], saved: true }), 'run-8')
    const state = s.getState()
    expect(state.revised).toBe(2)
    expect(state.stages.review?.status).toBe('completed')
    expect(state.stages.review?.data.findings).toBe(3)
    expect(state.stages.metadata).toEqual({ status: 'completed', data: { stage: 'metadata', title: 'Fábulas', authors: [], saved: true } })
    expect(Object.keys(state.stages)).toEqual(['analyze', 'review', 'metadata'])
    expect(s.status).toBe('running')
  })

  it('follows the review pass, and gets it back from a new connection’s snapshot', () => {
    const s = stream()
    const source = MockEventSource.last
    source.emit('snapshot', snapshot())
    expect(s.getState().review).toBeNull()
    source.emit('review.progress', event('review.progress', { done: 0, total: 8, blocks: 0, corrected: 0 }), 'run-1')
    source.emit('chunk.revised', event('chunk.revised', { block_ids: ['a'] }), 'run-2')
    source.emit('review.progress', event('review.progress', { done: 4, total: 8, blocks: 4, corrected: 1 }), 'run-3')
    expect(s.getState().review).toEqual({ done: 4, total: 8, corrected: 1 })
    expect(s.getState().revised).toBe(1)

    // A screen opened during the review: the snapshot carries the stage and the pass so far.
    const reopened = stream()
    MockEventSource.last.emit('snapshot', {
      ...snapshot(),
      recent_events: [
        event('chunk.completed', { block_ids: ['a'], tokens: 10 }, 1),
        event('stage.started', { stage: 'review', llm_pass: true }, 2),
        event('review.progress', { done: 0, total: 8, blocks: 0, corrected: 0 }, 3),
        event('review.progress', { done: 6, total: 8, blocks: 6, corrected: 2 }, 4),
      ],
    })
    const state = reopened.getState()
    expect(state.stages.review?.status).toBe('running')
    expect(state.review).toEqual({ done: 6, total: 8, corrected: 2 })
    expect(state.revised).toBe(2)
    expect(state.progress).toEqual(progress)
  })

  it('reconnects with ?last_event_id= after a dropped connection', () => {
    const s = stream()
    const first = MockEventSource.last
    first.emit('snapshot', snapshot())
    first.emit('job.progress', event('job.progress', progress, 7), 'ab12-7')
    first.fail()
    expect(first.readyState).toBe(MockEventSource.CLOSED)
    expect(s.getState().connected).toBe(false)
    expect(MockEventSource.instances).toHaveLength(1)

    vi.advanceTimersByTime(1000)
    expect(MockEventSource.instances).toHaveLength(2)
    expect(MockEventSource.last.url).toBe('/api/projects/book/jobs/1/events?last_event_id=ab12-7')
    expect(s.getState().reconnects).toBe(1)

    // Events the server replays are applied as usual.
    MockEventSource.last.emit('job.progress', event('job.progress', { ...progress, done: 8, pending: 2 }, 8), 'ab12-8')
    expect(s.getState().progress?.done).toBe(8)
  })

  it('backs off between reconnect attempts by default', () => {
    const s = new JobStream('book', 1, { EventSource: asEventSource(MockEventSource) })
    s.connect()
    MockEventSource.last.fail()
    vi.advanceTimersByTime(999)
    expect(MockEventSource.instances).toHaveLength(1)
    vi.advanceTimersByTime(1)
    expect(MockEventSource.instances).toHaveLength(2)
    MockEventSource.last.fail()
    vi.advanceTimersByTime(1999)
    expect(MockEventSource.instances).toHaveLength(2)
    vi.advanceTimersByTime(1)
    expect(MockEventSource.instances).toHaveLength(3)
    s.close()
  })

  it('ignores errors of a connection it already replaced', () => {
    const s = stream()
    const first = MockEventSource.last
    first.fail()
    vi.advanceTimersByTime(1000)
    first.fail()
    vi.advanceTimersByTime(5000)
    expect(MockEventSource.instances).toHaveLength(2)
    expect(s.getState().reconnects).toBe(1)
  })

  it('closes for good after a terminal event and never reconnects', () => {
    const s = stream()
    const source = MockEventSource.last
    source.emit('snapshot', snapshot())
    source.emit('job.completed', event('job.completed', { done: 10, failed: 0, pending: 0, total: 10 }), 'r-9')
    expect(s.status).toBe('completed')
    expect(s.getState().closed).toBe(true)
    expect(s.getState().running).toBe(false)
    expect(source.readyState).toBe(MockEventSource.CLOSED)
    source.fail()
    vi.advanceTimersByTime(60_000)
    expect(MockEventSource.instances).toHaveLength(1)
    s.connect()
    expect(MockEventSource.instances).toHaveLength(1)
  })

  it('closes when the snapshot already shows a finished job', () => {
    const s = stream()
    MockEventSource.last.emit('snapshot', { ...snapshot({ status: 'cancelled' }), running: false })
    expect(s.getState().closed).toBe(true)
  })

  it('records the failure reason of job.failed', () => {
    const s = stream()
    MockEventSource.last.emit('snapshot', snapshot())
    MockEventSource.last.emit('job.failed', event('job.failed', { error: 'boom', ...progress }), 'r-2')
    expect(s.status).toBe('failed')
    expect(s.getState().job?.reason).toBe('boom')
  })

  it('takes the pause details of a paused job from the snapshot', () => {
    const s = stream()
    MockEventSource.last.emit('snapshot', { ...snapshot({ status: 'paused', reason: 'auth_required' }), running: false })
    expect(s.getState().pause?.reason).toBe('auth_required')
    expect(s.getState().closed).toBe(false)
  })

  it('close() stops a pending reconnect', () => {
    const s = stream()
    MockEventSource.last.fail()
    s.close()
    vi.advanceTimersByTime(10_000)
    expect(MockEventSource.instances).toHaveLength(1)
  })
})

describe('JobStream controls', () => {
  it('keeps a pause pending until job.paused arrives, not when the request answers', async () => {
    const s = stream()
    const source = MockEventSource.last
    source.emit('snapshot', snapshot())
    // The server answers with the job before the change: still running.
    const request = vi.fn(async () => job())
    await s.control('pause', request)
    expect(request).toHaveBeenCalledOnce()
    expect(s.getState().pending).toBe('pause')
    source.emit('job.progress', event('job.progress', progress), 'r-1')
    expect(s.getState().pending).toBe('pause')
    source.emit('job.paused', event('job.paused', { reason: 'user' }), 'r-2')
    expect(s.getState().pending).toBeNull()
  })

  it('keeps a cancel pending until job.cancelled arrives', async () => {
    const s = stream()
    const source = MockEventSource.last
    source.emit('snapshot', snapshot())
    await s.control('cancel', async () => job())
    expect(s.getState().pending).toBe('cancel')
    source.emit('job.paused', event('job.paused', { reason: 'user' }), 'r-1')
    expect(s.getState().pending).toBe('cancel')
    source.emit('job.cancelled', event('job.cancelled', progress), 'r-2')
    expect(s.getState().pending).toBeNull()
    expect(s.getState().closed).toBe(true)
  })

  it('settles a resume on job.resumed', async () => {
    const s = stream()
    const source = MockEventSource.last
    source.emit('snapshot', { ...snapshot({ status: 'paused', reason: 'user' }), running: false })
    await s.control('resume', async () => job({ status: 'paused' }))
    expect(s.getState().pending).toBe('resume')
    source.emit('job.resumed', event('job.resumed'), 'r-1')
    expect(s.getState().pending).toBeNull()
  })

  it('clears the pending action when the request fails', async () => {
    const s = stream()
    MockEventSource.last.emit('snapshot', snapshot())
    const error = new Error('job_not_running')
    await expect(
      s.control('pause', async () => {
        throw error
      }),
    ).rejects.toBe(error)
    expect(s.getState().pending).toBeNull()
  })

  it('settles(): which statuses answer which action', () => {
    expect(settles('pause', 'paused')).toBe(true)
    expect(settles('pause', 'running')).toBe(false)
    expect(settles('pause', 'completed')).toBe(true)
    expect(settles('cancel', 'paused')).toBe(false)
    expect(settles('cancel', 'cancelled')).toBe(true)
    expect(settles('resume', 'running')).toBe(true)
    expect(settles('resume', null)).toBe(false)
  })
})

describe('useJobStream', () => {
  it('connects while mounted, re-renders on events and closes on unmount', () => {
    const onEvent = vi.fn()
    const onSnapshot = vi.fn()
    const { result, unmount } = renderHook(() => useJobStream('book', 1, { EventSource: asEventSource(MockEventSource), onEvent, onSnapshot }))
    expect(result.current.stream).not.toBeNull()
    expect(MockEventSource.instances).toHaveLength(1)
    const recent = [event('chunk.completed', { tokens: 10, block_ids: ['0:1'] })]
    act(() => MockEventSource.last.emit('snapshot', { ...snapshot(), recent_events: recent }))
    expect(result.current.state.running).toBe(true)
    expect(onSnapshot).toHaveBeenCalledWith(expect.objectContaining({ recent_events: recent }))
    act(() => MockEventSource.last.emit('job.progress', event('job.progress', { ...progress, done: 4, pending: 6 }), 'r-1'))
    expect(result.current.state.progress?.done).toBe(4)
    expect(onEvent).toHaveBeenCalledWith(expect.objectContaining({ type: 'job.progress' }))
    const source = MockEventSource.last
    unmount()
    expect(source.readyState).toBe(MockEventSource.CLOSED)
  })

  it('does nothing without a job, and follows a new job id', () => {
    const { result, rerender } = renderHook(({ id }: { id: number | null }) => useJobStream('book', id, { EventSource: asEventSource(MockEventSource) }), {
      initialProps: { id: null as number | null },
    })
    expect(result.current.stream).toBeNull()
    expect(result.current.state.job).toBeNull()
    expect(MockEventSource.instances).toHaveLength(0)
    rerender({ id: 2 })
    expect(MockEventSource.last.url).toBe('/api/projects/book/jobs/2/events')
    const first = MockEventSource.last
    rerender({ id: 3 })
    expect(first.readyState).toBe(MockEventSource.CLOSED)
    expect(MockEventSource.last.url).toBe('/api/projects/book/jobs/3/events')
  })
})
