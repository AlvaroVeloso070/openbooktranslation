import { beforeEach, describe, expect, it, vi } from 'vitest'
import { asEventSource, MockEventSource } from './testing/mockEventSource'
import { followTask } from './taskStream'

beforeEach(() => MockEventSource.reset())

function follow() {
  const onEvent = vi.fn()
  const onFinished = vi.fn()
  const onLost = vi.fn()
  const stop = followTask('/api/engines/claude-subscription/install/events', {
    types: ['line'],
    onEvent,
    onFinished,
    onLost,
    EventSource: asEventSource(MockEventSource),
  })
  return { onEvent, onFinished, onLost, stop, source: MockEventSource.last }
}

describe('followTask', () => {
  it('passes events on in order, skips repeats and closes after finished', () => {
    const { onEvent, onFinished, source } = follow()
    expect(source.url).toBe('/api/engines/claude-subscription/install/events')
    source.emit('line', { type: 'line', seq: 1, text: 'one' }, 'i1-1')
    source.emit('line', { type: 'line', seq: 2, text: 'two' }, 'i1-2')
    // After a reconnect the server resumes after Last-Event-ID; a repeat is skipped all the same.
    source.emit('line', { type: 'line', seq: 2, text: 'two' }, 'i1-2')
    source.emit('finished', { type: 'finished', seq: 3, status: 'succeeded', exit_code: 0, message: 'done' }, 'i1-3')
    source.emit('line', { type: 'line', seq: 4, text: 'late' })

    expect(onEvent.mock.calls.map(([e]) => (e as { text: string }).text)).toEqual(['one', 'two'])
    expect(onFinished).toHaveBeenCalledWith(expect.objectContaining({ status: 'succeeded' }))
    expect(source.readyState).toBe(MockEventSource.CLOSED)
  })

  it('leaves reconnecting to the EventSource and reports a stream that gave up', () => {
    const { onLost, source } = follow()
    source.fail() // still CONNECTING: it reconnects by itself
    expect(onLost).not.toHaveBeenCalled()
    source.readyState = MockEventSource.CLOSED
    source.fail()
    source.fail()
    expect(onLost).toHaveBeenCalledTimes(1)
  })

  it('stops on request', () => {
    const { onEvent, onFinished, stop, source } = follow()
    stop()
    source.emit('line', { type: 'line', seq: 1, text: 'one' })
    source.emit('finished', { type: 'finished', seq: 2 })
    expect(onEvent).not.toHaveBeenCalled()
    expect(onFinished).not.toHaveBeenCalled()
    expect(source.readyState).toBe(MockEventSource.CLOSED)
  })
})
