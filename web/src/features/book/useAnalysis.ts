/**
 * "Run analysis": the analyze stage, which the server runs in the background
 * (`POST /api/projects/{slug}/analyze` answers at once). New terms go into the glossary and the
 * style notes into `pipeline.yaml`; a toast says what changed, or why it failed. The Translate
 * screen's card and the Glossary and style sheet share one, so both see it running.
 *
 * The running analysis comes from the book (`analysis`) and from what this tab already knows
 * (`useAnalysisRuns`), so a screen opened again during a run (after Review or Preview) shows it
 * running too. While it runs, `GET .../analysis` is polled until it ends; its end is announced
 * once, also when it ended while the screen was closed.
 */
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { getT } from '@/i18n'
import { ApiError, api } from '@/lib/api/client'
import type { ProjectOut } from '@/lib/api/types'
import { pollUntil } from '@/lib/poll'
import { newerRun, runKey, useAnalysisRuns } from '@/stores/analysis'

export type Analysis = ReturnType<typeof useAnalysis>

/** Milliseconds between two checks of a running analysis. */
export const ANALYSIS_POLL_MS = 1500

/** `refresh` reloads what the analysis changed (glossary, pipeline, the book's `analyzed_at`). */
export function useAnalysis(book: ProjectOut, refresh: () => Promise<unknown>) {
  const slug = book.slug
  const known = useAnalysisRuns((s) => s.runs[slug] ?? null)
  const latest = newerRun(book.analysis ?? null, known)
  const [starting, setStarting] = useState(false)
  /** `run()` calls waiting for the end of their analysis (`runKey` → resolve). */
  const waiters = useRef(new Map<string, (ok: boolean) => void>())
  const latestRefresh = useRef(refresh)
  useEffect(() => {
    latestRefresh.current = refresh
  })

  // What the book says (e.g. a run that started before this screen opened).
  const fromBook = book.analysis ?? null
  useEffect(() => {
    if (fromBook) useAnalysisRuns.getState().saw(slug, fromBook)
  }, [slug, fromBook])

  // Follow a running analysis until it ends.
  const runningSince = latest?.status === 'running' ? latest.started_at : null
  useEffect(() => {
    if (runningSince === null) return
    return pollUntil(
      async () => {
        try {
          const run = await api.analysis(slug, { toast: false })
          useAnalysisRuns.getState().saw(slug, run)
          return run.status !== 'running'
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 404)) throw error
          // The server restarted: the run is gone, and the book says what is left of it.
          useAnalysisRuns.getState().forget(slug)
          await latestRefresh.current()
          return true
        }
      },
      { interval: ANALYSIS_POLL_MS, limit: Infinity, onDone: () => {}, onTimeout: () => {} },
    )
  }, [slug, runningSince])

  // Announce the end of a run seen running (once).
  useEffect(() => {
    if (!latest || latest.status === 'running') return
    if (!useAnalysisRuns.getState().announce(slug, latest)) return
    void latestRefresh.current()
    const t = getT().book.analysis
    const ok = latest.status === 'completed'
    if (ok && latest.result) {
      const { result } = latest
      toast(t.done(result.added.length), { description: result.style_notes ? t.styleNotesUpdated : t.proposed(result.proposed) })
    } else if (!ok) {
      const description = [latest.error, latest.hint].filter(Boolean).join(' ')
      toast.error(t.failed, description ? { description } : undefined)
    }
    const key = runKey(slug, latest)
    waiters.current.get(key)?.(ok)
    waiters.current.delete(key)
  }, [slug, latest])

  // A screen that closes stops waiting (the run goes on, and is announced when it is back).
  useEffect(() => {
    const pending = waiters.current
    return () => {
      for (const resolve of pending.values()) resolve(false)
      pending.clear()
    }
  }, [])

  /** Starts the analysis and resolves `true` once it completed (a failure is toasted). */
  const run = async (): Promise<boolean> => {
    setStarting(true)
    let started
    try {
      started = await api.analyze(slug)
    } catch {
      // The toast carries the server's message (a running job, an unknown engine, ...).
      setStarting(false)
      return false
    }
    const done = new Promise<boolean>((resolve) => waiters.current.set(runKey(slug, started), resolve))
    useAnalysisRuns.getState().saw(slug, started)
    setStarting(false)
    return done
  }

  return { running: starting || runningSince !== null, run }
}
