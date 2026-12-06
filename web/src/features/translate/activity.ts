/**
 * The Translate screen's activity feed: one line per job event worth showing (chunks done or
 * failed, pauses, stages, the end of the run), newest first. An item keeps what happened; its
 * text is written when it is shown ({@link describeActivity}), in the current language.
 */
import { getT } from '@/i18n'
import type { JobEvent, JobOut } from '@/lib/api/types'
import { blockDocument } from '@/lib/format'
import { stageText } from '@/lib/quality'

export type ActivityKind =
  'started' | 'chunk' | 'failed' | 'paused' | 'rate_limited' | 'auth_required' | 'resumed' | 'completed' | 'cancelled' | 'job_failed' | 'stage'

export interface ActivityItem {
  id: number
  /** When it happened (ms since the epoch; the event's `at`). */
  at: number
  kind: ActivityKind
  /** Chapter (document index) of a chunk. */
  doc?: number
  /** Paragraphs in a chunk. */
  blocks?: number
  /** Why a chunk or the job failed. */
  error?: string
  /** A quality stage (analysis, checks) or the title stage. */
  stage?: StageEvent
  tone?: Tone
}

/** A stage event, kept to describe it later. */
export interface StageEvent {
  name: 'analyze' | 'review' | 'metadata'
  status: 'running' | 'completed' | 'failed'
  data: Record<string, unknown>
}

export type Tone = 'warn' | 'ok' | 'muted'

/** How many lines the feed keeps. */
export const FEED_LIMIT = 60

const str = (value: unknown): string | null => (typeof value === 'string' ? value : null)
const ids = (value: unknown): string[] => (Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [])

/** The feed line for an event, or `null` for events the feed does not show (`job.progress`, ...). */
export function activityFromEvent(event: JobEvent): Omit<ActivityItem, 'id'> | null {
  const at = Date.parse(event.at)
  const data = event.data
  switch (event.type) {
    case 'job.started':
      return { at, kind: 'started' }
    case 'job.resumed':
      return { at, kind: 'resumed' }
    case 'chunk.completed':
    case 'chunk.failed': {
      const blockIds = ids(data.block_ids)
      if (blockIds.length === 0) return null
      const doc = blockDocument(blockIds[0])
      if (event.type === 'chunk.completed') return { at, kind: 'chunk', doc, blocks: blockIds.length }
      return { at, kind: 'failed', doc, blocks: blockIds.length, error: str(data.error) ?? undefined }
    }
    case 'job.paused': {
      const reason = str(data.reason)
      const kind = reason === 'rate_limited' ? 'rate_limited' : reason === 'auth_required' ? 'auth_required' : 'paused'
      return { at, kind }
    }
    case 'job.completed':
      return { at, kind: 'completed' }
    case 'job.cancelled':
      return { at, kind: 'cancelled' }
    case 'job.failed':
      return { at, kind: 'job_failed', error: str(data.error) ?? undefined }
    case 'stage.started':
    case 'stage.completed':
    case 'stage.failed': {
      const name = str(data.stage)
      if (name !== 'analyze' && name !== 'review' && name !== 'metadata') return null
      const status = event.type === 'stage.started' ? 'running' : event.type === 'stage.completed' ? 'completed' : 'failed'
      // The title stage's `saved: false`: the engine suggested nothing (or a title was stored meanwhile).
      if (name === 'metadata' && status === 'completed' && !(data.saved === true && str(data.title))) return null
      return { at, kind: 'stage', stage: { name, status, data }, tone: status === 'failed' ? 'warn' : 'muted' }
    }
    default:
      return null
  }
}

/**
 * The line for the title stage (E16): a job asks the engine for the book's title and authors in
 * the target language before translating, when none are stored. A failure never stops the job.
 */
function metadataText({ status, data }: StageEvent): string {
  const t = getT().translate.feed
  if (status === 'running') return t.titleRunning
  if (status === 'failed') {
    const error = str(data.error)
    return error ? t.titleFailedWith(error) : t.titleFailed
  }
  return t.titleTranslated(str(data.title) ?? '')
}

function stageLine(stage: StageEvent): string {
  return stage.name === 'metadata' ? metadataText(stage) : stageText(stage.name, stage.status, stage.data)
}

/**
 * The feed line for a job that ended before its event stream connected (only the stream's
 * snapshot says so): the end of the run, as its terminal event would have put it.
 */
export function activityFromEndedJob(job: JobOut): Omit<ActivityItem, 'id'> | null {
  const at = Date.parse(job.finished_at ?? '') || Date.now()
  switch (job.status) {
    case 'completed':
      return { at, kind: 'completed' }
    case 'cancelled':
      return { at, kind: 'cancelled' }
    case 'failed':
      return { at, kind: 'job_failed', error: job.reason ?? undefined }
    default:
      return null
  }
}

/** Add a line at the top, keeping at most {@link FEED_LIMIT}. */
export function pushActivity(feed: readonly ActivityItem[], item: ActivityItem): ActivityItem[] {
  return [item, ...feed].slice(0, FEED_LIMIT)
}

const sentence = (text: string) => (/[.!?…]$/.test(text) ? text : `${text}.`)

/** The text (in the current language) and tone of a feed line. `chapter` names a document by its index. */
export function describeActivity(item: ActivityItem, chapter: (idx: number) => string): { text: string; tone?: Tone } {
  const t = getT().translate
  const where = item.doc !== undefined ? `${chapter(item.doc)}: ` : ''
  switch (item.kind) {
    case 'chunk':
      return { text: `${where}${t.feed.chunk(item.blocks ?? 0)}` }
    case 'failed':
      return { text: `${where}${t.feed.chunkFailed(item.blocks ?? 0)} ${sentence(item.error ?? t.feed.engineCouldNotTranslate)}`, tone: 'warn' }
    case 'started':
      return { text: t.feed.started, tone: 'muted' }
    case 'paused':
      return { text: t.feed.paused, tone: 'muted' }
    case 'rate_limited':
      return { text: t.feed.rateLimited, tone: 'warn' }
    case 'auth_required':
      return { text: t.feed.authRequired, tone: 'warn' }
    case 'resumed':
      return { text: t.feed.resumed, tone: 'muted' }
    case 'completed':
      return { text: t.feed.completed, tone: 'ok' }
    case 'cancelled':
      return { text: t.feed.cancelled, tone: 'muted' }
    case 'job_failed':
      return { text: item.error ? t.feed.jobFailedWith(item.error) : t.runStoppedByError, tone: 'warn' }
    case 'stage':
      return { text: item.stage ? stageLine(item.stage) : '', tone: item.tone }
  }
}
