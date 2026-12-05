import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pollUntil } from './poll'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

function start(answers: (boolean | Error)[], limit = 60_000) {
  const check = vi.fn(async () => {
    const answer = answers.shift() ?? false
    if (answer instanceof Error) throw answer
    return answer
  })
  const onDone = vi.fn()
  const onTimeout = vi.fn()
  const stop = pollUntil(check, { interval: 5000, limit, onDone, onTimeout })
  return { check, onDone, onTimeout, stop }
}

describe('pollUntil', () => {
  it('checks every interval and stops once the check says yes', async () => {
    const { check, onDone, onTimeout } = start([false, new Error('network'), true])
    await vi.advanceTimersByTimeAsync(4999)
    expect(check).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(check).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(check).toHaveBeenCalledTimes(3)
    expect(onDone).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(check).toHaveBeenCalledTimes(3)
    expect(onTimeout).not.toHaveBeenCalled()
  })

  it('gives up after the limit', async () => {
    const { check, onDone, onTimeout } = start([], 20_000)
    await vi.advanceTimersByTimeAsync(20_000)
    expect(check).toHaveBeenCalledTimes(4)
    expect(onTimeout).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(check).toHaveBeenCalledTimes(4)
    expect(onDone).not.toHaveBeenCalled()
  })

  it('stops when asked, also while a check is out', async () => {
    let answer: (value: boolean) => void = () => {}
    const check = vi.fn(() => new Promise<boolean>((resolve) => (answer = resolve)))
    const onDone = vi.fn()
    const stop = pollUntil(check, { interval: 5000, limit: 60_000, onDone, onTimeout: vi.fn() })
    await vi.advanceTimersByTimeAsync(5000)
    stop()
    answer(true)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(check).toHaveBeenCalledTimes(1)
    expect(onDone).not.toHaveBeenCalled()

    const idle = start([true])
    idle.stop()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(idle.check).not.toHaveBeenCalled()
  })
})
