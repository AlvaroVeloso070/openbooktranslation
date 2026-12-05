/**
 * A controllable XMLHttpRequest for upload tests: `vi.stubGlobal('XMLHttpRequest', MockXhr)`,
 * then drive the last request with `progress()`, `respond()`, `fail()`.
 */
export class MockXhr {
  static instances: MockXhr[] = []
  method = ''
  url = ''
  body: unknown = null
  status = 0
  responseText = ''
  responseType = ''
  aborted = false
  readonly upload = new EventTarget()
  #events = new EventTarget()

  constructor() {
    MockXhr.instances.push(this)
  }

  static reset() {
    MockXhr.instances = []
  }

  static get last(): MockXhr {
    const last = MockXhr.instances.at(-1)
    if (!last) throw new Error('no XMLHttpRequest was created')
    return last
  }

  open(method: string, url: string) {
    this.method = method
    this.url = url
  }

  send(body: unknown) {
    this.body = body
  }

  abort() {
    this.aborted = true
    this.#events.dispatchEvent(new Event('abort'))
  }

  addEventListener(type: string, listener: EventListener) {
    this.#events.addEventListener(type, listener)
  }

  /** Upload progress: `loaded` of `total` bytes. */
  progress(loaded: number, total: number) {
    const event = Object.assign(new Event('progress'), { lengthComputable: true, loaded, total })
    this.upload.dispatchEvent(event)
  }

  respond(status: number, body: unknown) {
    this.status = status
    this.responseText = typeof body === 'string' ? body : JSON.stringify(body)
    this.#events.dispatchEvent(new Event('load'))
  }

  /** A network error. */
  fail() {
    this.#events.dispatchEvent(new Event('error'))
  }
}
