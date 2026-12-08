/**
 * Live state of one job, fed by its server-sent event stream
 * (`GET /api/projects/{slug}/jobs/{id}/events`, architecture §7). Framework-free: React reads it
 * through {@link useJobStream} (`useSyncExternalStore`).
 *
 * - The first message is a `snapshot` (job row, progress counts, whether it runs).
 * - Then job events, each with an `id` used to resume: after a dropped connection the stream
 *   reconnects itself with `?last_event_id=<id>` (EventSource cannot set the `Last-Event-ID`
 *   header on a new connection), and the server replays what was missed.
 * - The stream ends after `job.completed`, `job.failed` or `job.cancelled` (or a snapshot of a
 *   finished job); it closes and does not reconnect. A paused job's stream stays open.
 * - Pause and cancel answer with the job *before* the change. {@link JobStream.control} keeps
 *   `pending` set until the stream reports the outcome (`job.paused`, `job.cancelled`, ...), so a
 *   screen keeps its buttons disabled until then.
 */
import { getT } from '@/i18n'
import { eventsUrl } from '@/lib/api/client'
import type { EventType, JobEvent, JobOut, JobProgressCounts, JobSnapshot, JobStatus } from '@/lib/api/types'

export const EVENT_TYPES: readonly EventType[] = [
  'job.started',
  'job.progress',
  'chunk.completed',
  'chunk.failed',
  'job.paused',
  'job.resumed',
  'job.completed',
  'job.failed',
  'job.cancelled',
  'stage.started',
  'stage.completed',
  'stage.failed',
  'chunk.revised',
  'review.progress',
]

const TERMINAL: Partial<Record<EventType, JobStatus>> = {
  'job.completed': 'completed',
  'job.failed': 'failed',
  'job.cancelled': 'cancelled',
}

export const TERMINAL_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>(['completed', 'failed', 'cancelled', 'interrupted'])

export interface FailedChunk {
  blockIds: string[]
  error: string
  kind: string
}

export interface PauseDetails {
  reason: string | null
  resumeAfter: string | null
  message: string | null
  hint: string | null
}

/** The stages a job runs around the translation: the quality stages (E07) and the title (E16). */
export type StageName = 'analyze' | 'review' | 'metadata'

export interface StageState {
  status: 'running' | 'completed' | 'failed'
  /** The event's data: counts (`added`, `findings`, `revised`, ...) or `error`. */
  data: Record<string, unknown>
}

/** The LLM review pass so far (`review.progress`): paragraphs sent of the pass's total, and corrected. */
export interface ReviewProgress {
  done: number
  total: number
  corrected: number
}

/** A control request sent to the server whose outcome is still awaited on the stream. */
export type ControlAction = 'pause' | 'resume' | 'cancel'

export interface JobStreamState {
  job: JobOut | null
  progress: JobProgressCounts | null
  /** Whether this server runs the job right now (from the snapshot and later events). */
  running: boolean
  connected: boolean
  /** The stream ended for good (terminal event, or `close()`). */
  closed: boolean
  pause: PauseDetails | null
  failedChunks: FailedChunk[]
  /** The analyze, review and metadata stages seen on this stream. */
  stages: Partial<Record<StageName, StageState>>
  /** Blocks the LLM review corrected so far. */
  revised: number
  /** The LLM review pass, once it has started on this stream (or in the snapshot's recent events). */
  review: ReviewProgress | null
  pending: ControlAction | null
  reconnects: number
}

export const INITIAL_STATE: JobStreamState = Object.freeze({
  job: null,
  progress: null,
  running: false,
  connected: false,
  closed: false,
  pause: null,
  failedChunks: [],
  stages: {},
  revised: 0,
  review: null,
  pending: null,
  reconnects: 0,
})

export interface JobStreamOptions {
  /** The EventSource implementation (tests pass a mock). */
  EventSource?: typeof EventSource
  /** Delay before reconnect attempt `attempt` (1-based), in ms. */
  reconnectDelay?: (attempt: number) => number
  /** Called for every job event after the stream has applied it (e.g. to feed the time-left estimate). */
  onEvent?: (event: JobEvent) => void
  /**
   * Called for every snapshot after the stream has applied it. On a new connection it carries the
   * job's recent chunks (`recent_events`), so the speed can be measured at once.
   */
  onSnapshot?: (snapshot: JobSnapshot) => void
}

export const defaultReconnectDelay = (attempt: number) => Math.min(1000 * 2 ** (attempt - 1), 15000)

type Data = Record<string, unknown>

const str = (value: unknown): string | null => (typeof value === 'string' ? value : null)

function counts(data: Data): JobProgressCounts | null {
  const { done, failed, pending, total } = data
  if ([done, failed, pending, total].every((v) => typeof v === 'number')) {
    return { done, failed, pending, total } as JobProgressCounts
  }
  return null
}

/** Whether a job in `status` answers the `action` the screen is waiting on. */
export function settles(action: ControlAction, status: JobStatus | null): boolean {
  if (status === null) return false
  if (TERMINAL_STATUSES.has(status)) return true
  if (action === 'pause') return status === 'paused'
  if (action === 'resume') return status === 'running'
  return false
}

export class JobStream {
  readonly slug: string
  readonly jobId: number
  lastEventId: string | null = null
  #state: JobStreamState = INITIAL_STATE
  #listeners = new Set<() => void>()
  #options: JobStreamOptions
  #source: EventSource | null = null
  #timer: ReturnType<typeof setTimeout> | null = null
  #attempt = 0

  constructor(slug: string, jobId: number, options: JobStreamOptions = {}) {
    this.slug = slug
    this.jobId = jobId
    this.#options = options
  }

  // ------------------------------------------------------------------ store

  /** The current state (a new object after every change). */
  getState = (): JobStreamState => this.#state

  subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener)
    return () => this.#listeners.delete(listener)
  }

  get status(): JobStatus | null {
    return this.#state.job?.status ?? null
  }

  #set(patch: Partial<JobStreamState>) {
    let next = { ...this.#state, ...patch }
    if (next.pending !== null && settles(next.pending, next.job?.status ?? null)) next = { ...next, pending: null }
    this.#state = next
    for (const listener of this.#listeners) listener()
  }

  // ------------------------------------------------------------------ connection

  /** The URL to (re)connect to, with the last seen event id. */
  url(): string {
    const base = eventsUrl(this.slug, this.jobId)
    return this.lastEventId === null ? base : `${base}?last_event_id=${encodeURIComponent(this.lastEventId)}`
  }

  connect(): void {
    if (this.#state.closed) return
    const Source = this.#options.EventSource ?? globalThis.EventSource
    const source = new Source(this.url())
    this.#source = source
    source.addEventListener('open', () => this.#set({ connected: true }))
    source.addEventListener('snapshot', (event) => this.#onSnapshot(event as MessageEvent<string>))
    for (const type of EVENT_TYPES) {
      source.addEventListener(type, (event) => this.#onEvent(event as MessageEvent<string>))
    }
    source.addEventListener('error', () => this.#onError(source))
  }

  close(): void {
    if (this.#timer !== null) clearTimeout(this.#timer)
    this.#timer = null
    this.#source?.close()
    this.#source = null
    if (!this.#state.closed || this.#state.connected) this.#set({ closed: true, connected: false })
  }

  // ------------------------------------------------------------------ controls

  /**
   * Send a control request (`api.pauseJob(...)` etc.) and keep `pending` set until the stream
   * reports its outcome. A failed request clears `pending` and rethrows.
   */
  async control<T>(action: ControlAction, request: () => Promise<T>): Promise<T> {
    this.#set({ pending: action })
    try {
      return await request()
    } catch (error) {
      if (this.#state.pending === action) this.#set({ pending: null })
      throw error
    }
  }

  // ------------------------------------------------------------------ messages

  #onSnapshot(message: MessageEvent<string>) {
    const snapshot = JSON.parse(message.data) as JobSnapshot
    this.#attempt = 0
    const paused = snapshot.job.status === 'paused'
    const previous = this.#state.pause
    this.#set({
      connected: true,
      job: snapshot.job,
      progress: snapshot.progress,
      running: snapshot.running,
      pause: paused
        ? {
            reason: snapshot.job.reason,
            resumeAfter: snapshot.job.resume_after,
            message: previous?.message ?? null,
            hint: previous?.hint ?? null,
          }
        : this.#state.pause,
    })
    // A new connection gets the job's recent stages and review progress: what runs now.
    for (const event of snapshot.recent_events ?? []) {
      if (event.type.startsWith('stage.') || event.type === 'review.progress') this.apply(event)
    }
    this.#options.onSnapshot?.(snapshot)
    if (TERMINAL_STATUSES.has(snapshot.job.status)) this.#finish()
  }

  #onEvent(message: MessageEvent<string>) {
    if (message.lastEventId) this.lastEventId = message.lastEventId
    const event = JSON.parse(message.data) as JobEvent
    this.#attempt = 0
    this.apply(event)
    this.#options.onEvent?.(event)
    if (TERMINAL[event.type]) this.#finish()
  }

  /** Apply one event to the state (public for optimistic updates and tests). */
  apply(event: JobEvent): void {
    const data = event.data as Data
    const patch: Partial<JobStreamState> = {}
    const progress = counts(data)
    if (progress) patch.progress = progress
    const job = this.#state.job
    const setStatus = (status: JobStatus, reason: string | null = null) => {
      if (job) patch.job = { ...job, status, reason, resume_after: str(data.resume_after) }
    }
    switch (event.type) {
      case 'job.started':
      case 'job.resumed':
        setStatus('running')
        patch.running = true
        patch.pause = null
        break
      case 'job.paused':
        setStatus('paused', str(data.reason))
        patch.running = false
        patch.pause = {
          reason: str(data.reason),
          resumeAfter: str(data.resume_after),
          message: str(data.message),
          hint: str(data.hint),
        }
        break
      case 'chunk.failed':
        patch.failedChunks = [
          ...this.#state.failedChunks,
          {
            blockIds: Array.isArray(data.block_ids) ? (data.block_ids as string[]) : [],
            error: str(data.error) ?? getT().lib.chunkFailed,
            kind: str(data.kind) ?? 'EngineError',
          },
        ]
        break
      case 'stage.started':
      case 'stage.completed':
      case 'stage.failed': {
        const stage = str(data.stage)
        if (stage === 'analyze' || stage === 'review' || stage === 'metadata') {
          const status = event.type === 'stage.started' ? 'running' : event.type.slice(6)
          patch.stages = { ...this.#state.stages, [stage]: { status, data } as StageState }
        }
        break
      }
      case 'chunk.revised':
        patch.revised = this.#state.revised + (Array.isArray(data.block_ids) ? data.block_ids.length : 0)
        break
      case 'review.progress': {
        const num = (value: unknown) => (typeof value === 'number' ? value : 0)
        const review = { done: num(data.done), total: num(data.total), corrected: num(data.corrected) }
        patch.review = review
        // The pass's own count: right after a reload too, when the corrections came before it.
        patch.revised = Math.max(this.#state.revised, review.corrected)
        break
      }
      default: {
        const terminal = TERMINAL[event.type]
        if (terminal) {
          setStatus(terminal, event.type === 'job.failed' ? str(data.error) : null)
          patch.running = false
          patch.pause = null
        }
      }
    }
    this.#set(patch)
  }

  #finish() {
    this.#set({ running: false })
    this.close()
  }

  #onError(source: EventSource) {
    if (this.#state.closed || source !== this.#source) return
    // Take over reconnecting, so the next request carries `?last_event_id=`.
    source.close()
    this.#source = null
    this.#attempt += 1
    this.#set({ connected: false, reconnects: this.#state.reconnects + 1 })
    const delay = (this.#options.reconnectDelay ?? defaultReconnectDelay)(this.#attempt)
    this.#timer = setTimeout(() => {
      this.#timer = null
      this.connect()
    }, delay)
  }
}
