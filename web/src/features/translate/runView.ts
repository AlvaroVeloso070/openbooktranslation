/** Pure logic of the Translate screen: what the progress panel shows, and the failed paragraphs. */
import { getT } from '@/i18n'
import type { BlockOut, EngineOut, JobEvent, JobOut, JobProgressCounts, ProjectOut, StageDurations, UsageSummary } from '@/lib/api/types'
import { createEta, pauseEta, recordChunk, resumeEta, type EtaState } from '@/lib/eta'
import { blockDocument, formatUsd } from '@/lib/format'
import type { FailedChunk, PauseDetails, ReviewProgress, StageState } from '@/lib/jobStream'

/**
 * Three estimates: over the translated chunks, source tokens (time left) and paragraphs (speed);
 * over the reviewed chunks, paragraphs (both).
 */
export interface Rates {
  tokens: EtaState
  blocks: EtaState
  review: EtaState
}

export const freshRates = (): Rates => ({ tokens: createEta(), blocks: createEta(), review: createEta() })

/** The rates after one job event: a chunk done adds a sample, a pause and its resume cut the gap out. */
export function applyRateEvent(rates: Rates, event: JobEvent): Rates {
  const rest = applyTranslateRate(rates, event)
  const at = Date.parse(event.at)
  switch (event.type) {
    case 'review.progress': {
      // The first one (`blocks` 0) opens the window: the pass starts there.
      const blocks = typeof event.data.blocks === 'number' ? event.data.blocks : 0
      return { ...rest, review: recordChunk(rates.review, { at, tokens: blocks }) }
    }
    case 'job.paused':
      return { ...rest, review: pauseEta(rates.review, at) }
    case 'job.resumed':
    case 'job.started':
      return { ...rest, review: resumeEta(rates.review, at) }
    default:
      return rest === rates ? rates : { ...rest, review: rates.review }
  }
}

function applyTranslateRate(rates: Rates, event: JobEvent): Omit<Rates, 'review'> {
  const at = Date.parse(event.at)
  const data = event.data
  switch (event.type) {
    case 'chunk.completed': {
      const tokens = typeof data.tokens === 'number' ? data.tokens : 0
      const blocks = Array.isArray(data.block_ids) ? data.block_ids.length : 0
      // The runner's timing (absent from older servers' events): see `rate` in lib/eta.
      const timing = typeof data.elapsed_ms === 'number' && typeof data.workers === 'number' ? { elapsed: data.elapsed_ms, workers: data.workers } : {}
      return {
        tokens: recordChunk(rates.tokens, { at, tokens, ...timing }),
        blocks: recordChunk(rates.blocks, { at, tokens: blocks, ...timing }),
      }
    }
    case 'job.paused':
      return { tokens: pauseEta(rates.tokens, at), blocks: pauseEta(rates.blocks, at) }
    case 'job.resumed':
    case 'job.started':
      return { tokens: resumeEta(rates.tokens, at), blocks: resumeEta(rates.blocks, at) }
    default:
      return rates
  }
}

/** The rates measured over a run's recent events (a stream snapshot's `recent_events`), oldest first. */
export function ratesFromEvents(events: readonly JobEvent[]): Rates {
  return events.reduce(applyRateEvent, freshRates())
}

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

/** The status line under the percentage, in the current language. */
export function phaseText(phase: RunPhase, book: ProjectOut, failed: number, reviewing = false): string {
  const t = getT().translate.phases
  switch (phase) {
    case 'running': {
      const idx = currentChapter(book)
      const doc = book.documents.find((d) => d.idx === idx)
      return doc ? t.running(chapterTitle(book, doc.idx)) : reviewing ? t.reviewing : t.finishingUp
    }
    case 'needs_retry':
      return t.needsRetry(failed)
    default:
      return t[phase]
  }
}

/**
 * The review stage as the progress panel shows it:
 * - `checking`: the checks run (also the whole stage when the LLM pass is off), or the stage runs
 *   and the stream has not said more yet;
 * - `running`: the LLM pass, `done` of `total` paragraphs;
 * - `done`: finished (`corrected` is unknown after a reload, when the stream no longer has it).
 */
export interface ReviewView {
  status: 'checking' | 'running' | 'done'
  done: number
  total: number
  corrected: number | null
  /** Percent of the pass, 0-100; `null` while only checking. */
  pct: number | null
}

export function reviewView(stage: StageState | undefined, progress: ReviewProgress | null, revised: number, durations: StageDurations): ReviewView | null {
  const status = stage?.status
  if (status === 'running' && progress) {
    const pct = progress.total > 0 ? Math.min(100, (progress.done / progress.total) * 100) : 100
    return { status: 'running', done: progress.done, total: progress.total, corrected: revised, pct }
  }
  if (status === 'running') return { status: 'checking', done: 0, total: 0, corrected: null, pct: null }
  if (status === 'completed') {
    const corrected = typeof stage?.data.revised === 'number' ? stage.data.revised : revised
    return { status: 'done', done: progress?.total ?? 0, total: progress?.total ?? 0, corrected, pct: 100 }
  }
  // Nothing on the stream (an earlier run, or a stream not connected yet): what the book recorded.
  if (durations.current_stage === 'review') return { status: 'checking', done: 0, total: 0, corrected: null, pct: null }
  if (durations.review_ms > 0) return { status: 'done', done: 0, total: 0, corrected: null, pct: 100 }
  return null
}

/** How long the book's stages ran, in ms, with the stage running now counted up to `now`. */
export interface StageTimes {
  /** The analysis and the title suggestion before translating. */
  preparation: number
  translation: number
  review: number
  total: number
}

export function stageTimes(d: StageDurations, now: number): StageTimes | null {
  const running = d.current_started_at ? Math.max(0, now - Date.parse(d.current_started_at)) : 0
  const add = (stage: StageDurations['current_stage']) => (d.current_stage === stage ? running : 0)
  const preparation = d.analyze_ms + add('analyze')
  const translation = d.translate_ms + add('translate')
  const review = d.review_ms + add('review')
  const total = preparation + translation + review
  if (total <= 0 && !d.current_stage) return null
  return { preparation, translation, review, total }
}

/** A chapter's title, or "Part N" (in the current language) for an untitled one. */
export function chapterTitle(book: ProjectOut, idx: number): string {
  return book.documents.find((d) => d.idx === idx)?.title?.trim() || getT().translate.part(idx + 1)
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
    const error = block.error ?? getT().translate.translationFailed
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

/** The cost line: dollars when the engine reports them, else what the engine is (in the current language). */
export function costText(usage: UsageSummary, engine: EngineOut | undefined): string {
  if (usage.cost_usd !== null && usage.cost_usd !== undefined) return formatUsd(usage.cost_usd)
  const t = getT().translate.cost
  if (engine?.subscription_based) return t.included
  if (engine?.id === 'ollama' || engine?.id === 'fake') return t.free
  return t.notReported
}
