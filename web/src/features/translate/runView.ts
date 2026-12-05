/** Pure logic of the Translate screen: what the progress panel shows, and the failed paragraphs. */
import type { BlockOut, EngineOut, JobOut, JobProgressCounts, ProjectOut, UsageSummary } from '@/lib/api/types'
import { blockDocument, formatUsd } from '@/lib/format'
import type { FailedChunk, PauseDetails } from '@/lib/jobStream'

/** Source tokens still to translate (the estimate's "work left"). */
export function remainingTokens(book: ProjectOut): number {
  return Math.max(0, book.tokens - book.tokens_done)
}

/** Paragraphs still to translate: pending, in progress and failed. */
export function remainingBlocks(book: ProjectOut): number {
  const c = book.progress
  return c.pending + c.in_progress + c.failed
}

/** The chapter being translated: the first with paragraphs in progress, else the first with pending ones; -1 when none. */
export function currentChapter(book: ProjectOut): number {
  const active = book.documents.find((d) => d.progress.in_progress > 0) ?? book.documents.find((d) => d.progress.pending > 0)
  return active?.idx ?? -1
}

export interface Overall {
  /** Translated paragraphs (edited ones count). */
  done: number
  failed: number
  total: number
}

/**
 * The book's progress. A run over the whole book reports its counts on the stream as they change,
 * so they are used while they are there; otherwise (no stream, or a run over some chapters) the
 * project's counts.
 */
export function overallProgress(book: ProjectOut, live: JobProgressCounts | null, job: JobOut | null): Overall {
  if (live && job && job.scope === null && job.blocks === null && live.total === book.progress.total) {
    return { done: live.done, failed: live.failed, total: live.total }
  }
  const c = book.progress
  return { done: c.done + c.edited, failed: c.failed, total: c.total }
}

export function percentOf({ done, total }: Overall): number {
  return total > 0 ? Math.min(100, (done / total) * 100) : 0
}

/** Whole percent for the label; never 100 before the last paragraph is done. */
export function percentText(o: Overall): string {
  const p = percentOf(o)
  return `${o.total > 0 && o.done >= o.total ? 100 : Math.min(99, Math.floor(p))}%`
}

export type RunPhase =
  'running' | 'starting' | 'rate_limited' | 'auth_required' | 'paused' | 'job_failed' | 'interrupted' | 'done' | 'needs_retry' | 'stopped' | 'not_started'

/** What the run is doing, for the status line and the banners. */
export function runPhase(job: JobOut | null, running: boolean, pause: PauseDetails | null, overall: Overall, remaining: number): RunPhase {
  const status = job?.status ?? null
  if (status === 'running') return running ? 'running' : 'starting'
  if (status === 'paused') {
    const reason = pause?.reason ?? job?.reason ?? null
    if (reason === 'rate_limited') return 'rate_limited'
    if (reason === 'auth_required') return 'auth_required'
    return 'paused'
  }
  if (status === 'failed' && remaining > 0) return 'job_failed'
  if (status === 'interrupted' && remaining > 0) return 'interrupted'
  if (overall.total > 0 && remaining === 0) return 'done'
  if (overall.failed > 0 && remaining === overall.failed) return 'needs_retry'
  if (overall.done > 0 || job) return 'stopped'
  return 'not_started'
}

const paragraphs = (n: number) => (n === 1 ? '1 paragraph' : `${n.toLocaleString('en')} paragraphs`)

/** The status line under the percentage. */
export function phaseText(phase: RunPhase, book: ProjectOut, failed: number): string {
  switch (phase) {
    case 'running': {
      const idx = currentChapter(book)
      const doc = book.documents.find((d) => d.idx === idx)
      return doc ? `Translating ${chapterTitle(book, doc.idx)}` : 'Finishing up'
    }
    case 'starting':
      return 'Starting'
    case 'rate_limited':
      return 'Waiting for the rate limit'
    case 'auth_required':
      return 'Waiting for you to sign in'
    case 'paused':
      return 'Paused'
    case 'job_failed':
      return 'Stopped by an error'
    case 'interrupted':
      return 'Interrupted'
    case 'done':
      return 'Translated'
    case 'needs_retry':
      return `${paragraphs(failed)} ${failed === 1 ? 'needs' : 'need'} another try`
    case 'stopped':
      return 'Stopped'
    case 'not_started':
      return 'Not started'
  }
}

/** A chapter's title, or "Part N" for an untitled one. */
export function chapterTitle(book: ProjectOut, idx: number): string {
  return book.documents.find((d) => d.idx === idx)?.title?.trim() || `Part ${idx + 1}`
}

/** Paragraphs that failed for the same reason in the same chapter: one Retry. */
export interface FailedGroup {
  key: string
  doc: number
  error: string
  blockIds: string[]
}

/** Stored failed paragraphs (from earlier runs), grouped by chapter and error. */
export function groupFailedBlocks(blocks: readonly Pick<BlockOut, 'id' | 'document_idx' | 'error'>[]): FailedGroup[] {
  const groups = new Map<string, FailedGroup>()
  for (const block of blocks) {
    const error = block.error ?? 'The translation failed.'
    const key = `${block.document_idx}:${error}`
    const group = groups.get(key) ?? { key, doc: block.document_idx, error, blockIds: [] }
    group.blockIds.push(block.id)
    groups.set(key, group)
  }
  return [...groups.values()]
}

/**
 * The failures to list: the stored ones (as last loaded), then those reported on the stream that
 * are not stored yet. Paragraphs retried since the stream reported them are left out of the
 * latter; the stored list is loaded again after a retry.
 */
export function mergeFailures(live: readonly FailedChunk[], stored: readonly FailedGroup[], retried: ReadonlySet<string>): FailedGroup[] {
  const seen = new Set(stored.flatMap((g) => g.blockIds))
  const fresh = live
    .map((chunk, i) => {
      const blockIds = chunk.blockIds.filter((id) => !seen.has(id) && !retried.has(id))
      return { key: `live-${i}`, doc: blockIds.length ? blockDocument(blockIds[0]) : 0, error: chunk.error, blockIds }
    })
    .filter((g) => g.blockIds.length > 0)
  return [...stored, ...fresh]
}

/** The cost line: dollars when the engine reports them, else what the engine is. */
export function costText(usage: UsageSummary, engine: EngineOut | undefined): string {
  if (usage.cost_usd !== null && usage.cost_usd !== undefined) return formatUsd(usage.cost_usd)
  if (engine?.subscription_based) return 'Included in your plan'
  if (engine?.id === 'ollama' || engine?.id === 'fake') return 'Free'
  return 'Not reported'
}
