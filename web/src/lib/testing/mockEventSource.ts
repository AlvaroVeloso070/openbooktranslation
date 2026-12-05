/** A controllable EventSource for tests (jsdom has none). */
export class MockEventSource extends EventTarget {
  static instances: MockEventSource[] = []
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2

  readonly url: string
  readyState = MockEventSource.CONNECTING
  withCredentials = false
  onopen = null
  onmessage = null
  onerror = null

  constructor(url: string | URL) {
    super()
    this.url = String(url)
    MockEventSource.instances.push(this)
  }

  static reset() {
    MockEventSource.instances = []
  }

  static get last(): MockEventSource {
    const last = MockEventSource.instances.at(-1)
    if (!last) throw new Error('no EventSource was created')
    return last
  }

  open() {
    this.readyState = MockEventSource.OPEN
    this.dispatchEvent(new Event('open'))
  }

  /** Deliver a named SSE message. */
  emit(type: string, data: unknown, id = '') {
    this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data), lastEventId: id }))
  }

  /** A dropped connection. */
  fail() {
    this.dispatchEvent(new Event('error'))
  }

  close() {
    this.readyState = MockEventSource.CLOSED
  }
}

export const asEventSource = (cls: typeof MockEventSource) => cls as unknown as typeof EventSource
