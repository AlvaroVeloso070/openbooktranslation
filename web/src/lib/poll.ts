/**
 * Ask something again and again until it says yes, gives up after a while, or is stopped: the
 * engine health check while the user signs in, in a terminal window the app cannot watch
 * (E15-4: every 5 seconds, for up to 10 minutes).
 *
 * The first check runs one `interval` after the start, and the next one only after the previous
 * answer came back, so slow checks never pile up.
 */
export interface PollOptions {
  /** Milliseconds between checks. */
  interval: number
  /** Give up once this many milliseconds have passed since the start. */
  limit: number
  onDone: () => void
  onTimeout: () => void
  now?: () => number
}

/** Start polling `check` (resolves true when done); returns a function that stops. */
export function pollUntil(check: () => Promise<boolean>, { interval, limit, onDone, onTimeout, now = Date.now }: PollOptions): () => void {
  const started = now()
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | null = null

  const tick = async () => {
    timer = null
    let done = false
    try {
      done = await check()
    } catch {
      done = false // a failed check is a "not yet"
    }
    if (stopped) return
    if (done) {
      stopped = true
      return onDone()
    }
    if (now() - started + interval > limit) {
      stopped = true
      return onTimeout()
    }
    timer = setTimeout(() => void tick(), interval)
  }

  timer = setTimeout(() => void tick(), interval)
  return () => {
    stopped = true
    if (timer !== null) clearTimeout(timer)
    timer = null
  }
}
