/**
 * Follow the event stream of a setup task (an engine install, an Ollama model download; E15).
 *
 * The server sends numbered events (`seq`) and ends with one `finished` event. The stream is
 * closed after `finished` (an `EventSource` would otherwise reconnect when the server ends the
 * response). A dropped connection is left to the `EventSource`, which reconnects by itself and
 * sends `Last-Event-ID`, so the server resumes after the last event; events already seen are
 * skipped by their `seq` all the same. When the `EventSource` gives up (the task is gone, for
 * example after a server restart), `onLost` is called.
 */

export interface TaskEvent {
  type: string
  seq: number
}

export interface TaskStreamOptions<E extends TaskEvent, F extends TaskEvent> {
  /** Event types other than `finished` (`line`, `progress`). */
  types: readonly string[]
  onEvent: (event: E) => void
  onFinished: (event: F) => void
  /** The stream ended without a `finished` event and will not reconnect. */
  onLost?: () => void
  /** The EventSource implementation (tests pass a mock). */
  EventSource?: typeof EventSource
}

/** Start following `url`; returns a function that stops. */
export function followTask<E extends TaskEvent, F extends TaskEvent>(url: string, options: TaskStreamOptions<E, F>): () => void {
  const Source = options.EventSource ?? globalThis.EventSource
  const source = new Source(url)
  let last = 0
  let done = false
  const stop = () => {
    done = true
    source.close()
  }
  const parse = (message: Event) => JSON.parse((message as MessageEvent<string>).data) as TaskEvent
  for (const type of options.types) {
    source.addEventListener(type, (message) => {
      const event = parse(message)
      if (done || event.seq <= last) return
      last = event.seq
      options.onEvent(event as E)
    })
  }
  source.addEventListener('finished', (message) => {
    if (done) return
    const event = parse(message)
    stop()
    options.onFinished(event as F)
  })
  source.addEventListener('error', () => {
    if (done || source.readyState !== 2) return // 2 = CLOSED; otherwise it reconnects itself
    done = true
    options.onLost?.()
  })
  return stop
}
