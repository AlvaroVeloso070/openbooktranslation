/**
 * The Translate screen's activity feed: one line per job event worth showing (chunks done or
 * failed, pauses, stages, the end of the run), newest first.
 */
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
  /** The line for a quality stage. */
  text?: string
  tone?: Tone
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
      return { at, kind: 'failed', doc, blocks: blockIds.length, error: str(data.error) ?? 'The engine could not translate it.' }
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
      const stage = str(data.stage)
      if (stage === 'metadata') return metadataActivity(event.type, data, at)
      if (stage !== 'analyze' && stage !== 'review') return null
      const status = event.type === 'stage.started' ? 'running' : event.type === 'stage.completed' ? 'completed' : 'failed'
      return { at, kind: 'stage', text: stageText(stage, status, data), tone: status === 'failed' ? 'warn' : 'muted' }
    }
    default:
      return null
  }
}

/**
 * The line for the title stage (E16): a job asks the engine for the book's title and authors in
 * the target language before translating, when none are stored. A failure never stops the job.
 */
function metadataActivity(type: JobEvent['type'], data: Record<string, unknown>, at: number): Omit<ActivityItem, 'id'> | null {
  if (type === 'stage.started') return { at, kind: 'stage', text: 'Translating the title…', tone: 'muted' }
  if (type === 'stage.failed') {
    const error = str(data.error)
    return { at, kind: 'stage', text: error ? `Could not translate the title: ${error}` : 'Could not translate the title.', tone: 'warn' }
  }
  // `saved: false`: the engine suggested nothing (or a title was stored meanwhile).
  const title = str(data.title)
  return data.saved === true && title ? { at, kind: 'stage', text: `Title translated: “${title}”`, tone: 'muted' } : null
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

const paragraphs = (n: number) => `${n} ${n === 1 ? 'paragraph' : 'paragraphs'}`
const sentence = (text: string) => (/[.!?…]$/.test(text) ? text : `${text}.`)

/** The text and tone of a feed line. `chapter` names a document by its index. */
export function describeActivity(item: ActivityItem, chapter: (idx: number) => string): { text: string; tone?: Tone } {
  const where = item.doc !== undefined ? `${chapter(item.doc)}: ` : ''
  switch (item.kind) {
    case 'chunk':
      return { text: `${where}${paragraphs(item.blocks ?? 0)}` }
    case 'failed':
      return { text: `${where}${paragraphs(item.blocks ?? 0)} failed. ${sentence(item.error ?? '')}`, tone: 'warn' }
    case 'started':
      return { text: 'Translation started', tone: 'muted' }
    case 'paused':
      return { text: 'Paused', tone: 'muted' }
    case 'rate_limited':
      return { text: 'Rate limit reached, waiting', tone: 'warn' }
    case 'auth_required':
      return { text: 'The engine needs you to sign in', tone: 'warn' }
    case 'resumed':
      return { text: 'Resumed', tone: 'muted' }
    case 'completed':
      return { text: 'Translation finished', tone: 'ok' }
    case 'cancelled':
      return { text: 'Stopped. Finished paragraphs are kept.', tone: 'muted' }
    case 'job_failed':
      return { text: item.error ? `The run stopped: ${item.error}` : 'The run stopped because of an error', tone: 'warn' }
    case 'stage':
      return { text: item.text ?? '', tone: item.tone }
  }
}
