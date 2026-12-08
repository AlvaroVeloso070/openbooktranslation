/**
 * The Translate screen's run: the latest job's live state (through {@link useJobStream}), the
 * time-left estimate fed by `chunk.completed` events, the activity feed, the failed paragraphs
 * and the controls.
 *
 * - The project is fetched again after job events (at once for pauses and the end of a run,
 *   at most every 800 ms for progress), so chapters, tokens and usage stay current.
 * - Pause and cancel answer with the job before the change: the stream keeps the action pending
 *   until `job.paused` or `job.cancelled` arrives, and the buttons stay disabled until then.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { getT } from '@/i18n'
import { ApiError, api, reportError } from '@/lib/api/client'
import type { JobEvent, JobOut, JobSnapshot, ProjectOut } from '@/lib/api/types'
import { estimate, rate } from '@/lib/eta'
import { runControls } from '@/lib/run'
import { TERMINAL_STATUSES } from '@/lib/jobStream'
import { useJobStream } from '@/lib/useJobStream'
import { useLibrary } from '@/stores/library'
import { activityFromEndedJob, activityFromEvent, pushActivity, type ActivityItem } from './activity'
import {
  applyRateEvent,
  freshRates,
  groupFailedBlocks,
  mergeFailures,
  overallProgress,
  ratesFromEvents,
  remainingBlocks,
  remainingTokens,
  reviewView,
  type FailedGroup,
  type Rates,
} from './runView'

const LIFECYCLE = new Set<JobEvent['type']>(['job.started', 'job.paused', 'job.resumed', 'job.completed', 'job.failed', 'job.cancelled', 'stage.completed'])
const TERMINAL = new Set<JobEvent['type']>(['job.completed', 'job.failed', 'job.cancelled'])
const REFRESH_MS = 800

/** Codes that mean "the job changed meanwhile": the stream or a reload brings the real state. */
const STALE = new Set(['job_not_running', 'job_not_paused', 'job_running'])

/** `analyzing`: the book's analysis runs, so no run can start, resume or stop until it ends. */
export function useTranslateRun(book: ProjectOut, reload: () => Promise<ProjectOut | null>, analyzing = false) {
  const slug = book.slug
  const [started, setStarted] = useState<JobOut | null>(null)
  const [starting, setStarting] = useState(false)
  const [feed, setFeed] = useState<ActivityItem[]>([])
  const [rates, setRates] = useState<Rates>(freshRates)
  const [stored, setStored] = useState<FailedGroup[]>([])
  const [retried, setRetried] = useState<ReadonlySet<string>>(() => new Set())
  const [retrying, setRetrying] = useState<string | null>(null)
  const feedId = useRef(0)
  /** The last job whose end arrived as an event (`onEvent` then brought the project up to date). */
  const endedByEvent = useRef<number | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const live = useRef(true)

  const latestId = book.latest_job?.id ?? null
  const jobId = started && (latestId === null || started.id >= latestId) ? started.id : latestId

  // The stored list is the truth when it loads: the stream's failures reported before that
  // (`covered` of the current job's) are in it, or were translated since.
  const [covered, setCovered] = useState<{ job: number | null; count: number }>({ job: null, count: 0 })
  const streamFailures = useRef<{ job: number | null; count: number }>({ job: null, count: 0 })

  /** Failed paragraphs stored in the project, grouped for Retry. */
  const loadFailures = useCallback(
    async (b: ProjectOut) => {
      const seen = streamFailures.current
      const docs = b.documents.filter((d) => d.progress.failed > 0)
      const pages = await Promise.all(docs.map((d) => api.blocks(slug, d.idx, { status: 'failed', limit: 500 }, { toast: false }).catch(() => null)))
      if (!live.current) return
      setStored(groupFailedBlocks(pages.flatMap((p) => p?.items ?? [])))
      setCovered(seen)
    },
    [slug],
  )

  const refresh = useCallback(
    async (withFailures = false) => {
      const next = await reload()
      if (next && withFailures) await loadFailures(next)
    },
    [reload, loadFailures],
  )

  const scheduleRefresh = useCallback(
    (delay: number, withFailures = false) => {
      if (timer.current !== null) {
        if (delay > 0 && !withFailures) return
        clearTimeout(timer.current)
      }
      timer.current = setTimeout(() => {
        timer.current = null
        void refresh(withFailures)
      }, delay)
    },
    [refresh],
  )

  // The book as the screen opened: stored failures are loaded once, later ones come with events.
  const opened = useRef(book)
  useEffect(() => {
    live.current = true
    if (opened.current.progress.failed > 0) void loadFailures(opened.current)
    return () => {
      live.current = false
      if (timer.current !== null) clearTimeout(timer.current)
    }
  }, [loadFailures])

  // A screen opened (or reloaded) during a run measures the speed from the run's recent chunks
  // at once. A stream that resumes after a dropped connection gets none: its missed events follow.
  const onSnapshot = (snapshot: JobSnapshot) => {
    const recent = snapshot.recent_events ?? []
    if (recent.length > 0) setRates(ratesFromEvents(recent))
  }

  const onEvent = (event: JobEvent) => {
    setRates((r) => applyRateEvent(r, event))
    const item = activityFromEvent(event)
    if (item) setFeed((f) => pushActivity(f, { ...item, id: ++feedId.current }))
    if (TERMINAL.has(event.type)) {
      endedByEvent.current = event.job_id
      scheduleRefresh(0, true)
      if (event.type === 'job.completed') toast(getT().translate.finished)
    } else if (event.type === 'chunk.failed') {
      scheduleRefresh(REFRESH_MS, true)
    } else {
      scheduleRefresh(LIFECYCLE.has(event.type) ? 0 : REFRESH_MS)
    }
  }

  const { stream, state } = useJobStream(slug, jobId, { onEvent, onSnapshot })

  // A run can end before its stream connects (a short book on a quick engine): the stream then
  // brings only a snapshot with the final status, and no event to bring the project up to date.
  const ended = state.job && TERMINAL_STATUSES.has(state.job.status) ? state.job : null
  const knownId = book.latest_job?.id ?? null
  const knownStatus = book.latest_job?.status ?? null
  useEffect(() => {
    if (!ended || endedByEvent.current === ended.id) return
    endedByEvent.current = ended.id
    // The project already knew (a book opened after its run): nothing to catch up on.
    if (knownId === ended.id && knownStatus === ended.status) return
    scheduleRefresh(0, true)
    const item = activityFromEndedJob(ended)
    if (item) setFeed((f) => pushActivity(f, { ...item, id: ++feedId.current }))
    if (ended.status === 'completed') toast(getT().translate.finished)
  }, [ended, knownId, knownStatus, scheduleRefresh])

  const job = state.job ?? (started && started.id === jobId ? started : (book.latest_job ?? null))
  const remaining = remainingBlocks(book)
  const pending = starting ? 'start' : state.pending
  const controls = runControls({ status: job?.status ?? null, running: state.running, remaining, pending, analyzing })
  const overall = overallProgress(book, state.progress, job)
  // The sidebar's "In progress" entry follows the same counts as the screen.
  const { done, failed, total } = overall
  useEffect(() => {
    useLibrary.getState().setLive(slug, { done, failed, total })
  }, [slug, done, failed, total])

  // Only the time left is used: the screen adds it to its own clock for the expected finish.
  const eta = estimate(rates.tokens, remainingTokens(book), 0)
  const blocksPerMs = rate(rates.blocks)
  const paragraphsPerMinute = blocksPerMs === null ? null : blocksPerMs * 60_000
  const reviewState = reviewView(state.stages.review, state.review, state.revised, book.durations)
  const reviewedPerMs = rate(rates.review)
  const review = reviewState && {
    ...reviewState,
    eta: estimate(rates.review, reviewState.total - reviewState.done, 0),
    perMinute: reviewedPerMs === null ? null : reviewedPerMs * 60_000,
  }

  useEffect(() => {
    streamFailures.current = { job: jobId, count: state.failedChunks.length }
  }, [jobId, state.failedChunks])
  const coveredCount = covered.job === jobId ? covered.count : 0
  const failures = useMemo(() => mergeFailures(state.failedChunks.slice(coveredCount), stored, retried), [state.failedChunks, coveredCount, stored, retried])

  const controlFailed = (error: unknown) => {
    if (error instanceof ApiError && STALE.has(error.code)) void refresh()
    else reportError(error)
  }

  const start = async () => {
    setStarting(true)
    try {
      const created = await api.startJob(slug, null, { toast: false })
      setRates(freshRates())
      setRetried(new Set())
      setStarted(created)
    } catch (error) {
      controlFailed(error)
    } finally {
      setStarting(false)
    }
  }

  const control = (action: 'pause' | 'resume' | 'cancel') => {
    if (!stream || !job) return
    const id = job.id
    const request =
      action === 'pause'
        ? () => api.pauseJob(slug, id, { toast: false })
        : action === 'resume'
          ? () => api.resumeJob(slug, id, { toast: false })
          : () => api.cancelJob(slug, id, { toast: false })
    stream.control(action, request).catch(controlFailed)
  }

  /** Translate a group of failed paragraphs again, one by one (`POST .../retranslate`). */
  const retry = async (group: FailedGroup) => {
    setRetrying(group.key)
    let ok = 0
    for (const id of group.blockIds) {
      try {
        await api.retranslate(slug, id, false, { toast: false })
        ok += 1
      } catch (error) {
        reportError(error)
        break
      }
    }
    if (!live.current) return
    if (ok > 0) {
      toast(getT().translate.translatedAgain(ok, group.blockIds.length))
      setRetried((r) => new Set([...r, ...group.blockIds.slice(0, ok)]))
    }
    await refresh(true)
    if (live.current) setRetrying(null)
  }

  return {
    job,
    state,
    controls,
    pending,
    overall,
    remaining,
    eta,
    paragraphsPerMinute,
    /** The review stage (its bar, time left and speed), or `null` before it starts. */
    review,
    feed,
    failures,
    retrying,
    /** Whether a run is active (the analysis must wait). */
    jobRunning: job?.status === 'running',
    /** The book's analysis runs. */
    analyzing,
    /** Whether a run or the analysis is active (retrying single paragraphs must wait). */
    busy: job?.status === 'running' || analyzing,
    start,
    pause: () => control('pause'),
    resume: () => control('resume'),
    cancel: () => control('cancel'),
    retry,
  }
}

export type TranslateRun = ReturnType<typeof useTranslateRun>
