/**
 * The analyses this tab knows of (`POST /api/projects/{slug}/analyze` runs in the background):
 * the latest per book, and which ones were seen running and which ones were announced. It
 * outlives the Translate screen, so leaving it during a run and coming back still shows the
 * analysis running, and its "Analysis done" toast shows once, whenever it ends.
 */
import { create } from 'zustand'
import type { AnalysisRunOut } from '@/lib/api/types'

/** Identifies one run of a book's analysis. */
export const runKey = (slug: string, run: AnalysisRunOut) => `${slug}@${run.started_at}`

/** The later of two records of a book's analysis (of the same run: the one that has ended). */
export function newerRun(a: AnalysisRunOut | null, b: AnalysisRunOut | null): AnalysisRunOut | null {
  if (!a || !b) return a ?? b
  const at = Date.parse(a.started_at)
  const bt = Date.parse(b.started_at)
  if (at !== bt) return at > bt ? a : b
  return a.status !== 'running' ? a : b
}

interface AnalysisRunsState {
  /** The latest run of each book (slug → run). */
  runs: Record<string, AnalysisRunOut>
  /** Runs seen running here (`runKey`): their end is announced. */
  watched: Record<string, true>
  /** Runs whose end was announced. */
  announced: Record<string, true>
  /** Keep `run` when it is the book's latest (and remember a running one as watched). */
  saw: (slug: string, run: AnalysisRunOut) => void
  /** Forget the book's run (the server no longer knows it, e.g. after a restart). */
  forget: (slug: string) => void
  /** Whether the end of `run` is to be announced now: it was seen running and not announced yet (it then is). */
  announce: (slug: string, run: AnalysisRunOut) => boolean
  reset: () => void
}

export const useAnalysisRuns = create<AnalysisRunsState>()((set, get) => ({
  runs: {},
  watched: {},
  announced: {},
  saw: (slug, run) =>
    set((s) => {
      const latest = newerRun(s.runs[slug] ?? null, run)
      const watch = run.status === 'running' && !s.watched[runKey(slug, run)]
      if (latest === s.runs[slug] && !watch) return s
      return {
        runs: latest === s.runs[slug] || !latest ? s.runs : { ...s.runs, [slug]: latest },
        watched: watch ? { ...s.watched, [runKey(slug, run)]: true } : s.watched,
      }
    }),
  forget: (slug) =>
    set((s) => {
      if (!(slug in s.runs)) return s
      const runs = { ...s.runs }
      delete runs[slug]
      return { runs }
    }),
  announce: (slug, run) => {
    const key = runKey(slug, run)
    const { watched, announced } = get()
    if (run.status === 'running' || !watched[key] || announced[key]) return false
    set({ announced: { ...announced, [key]: true } })
    return true
  },
  reset: () => set({ runs: {}, watched: {}, announced: {} }),
}))
