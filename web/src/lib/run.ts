/** Pure logic of the Run screen: which controls are enabled, and the rate-limit countdown. */
import type { JobStatus } from '@/lib/api/types'

/** A control request sent to the server whose outcome is still awaited (on the stream). */
export type PendingAction = 'start' | 'pause' | 'resume' | 'cancel' | null

export interface RunControls {
  start: boolean
  pause: boolean
  resume: boolean
  cancel: boolean
}

export interface RunState {
  /** Status of the project's latest job, or `null` when it has none. */
  status: JobStatus | null
  /** Whether this server runs that job now (a job left `running` by another process is not). */
  running: boolean
  /** Blocks still to translate (`pending` and `failed`). */
  remaining: number
  pending: PendingAction
  /** The book's analysis runs (`POST .../analyze`): nothing else may start until it ends. */
  analyzing?: boolean
}

/** Which buttons are enabled. While a request is pending or the analysis runs, all are disabled. */
export function runControls(state: RunState): RunControls {
  const none = { start: false, pause: false, resume: false, cancel: false }
  if (state.pending !== null || state.analyzing) return none
  switch (state.status) {
    case 'running':
      return state.running ? { ...none, pause: true, cancel: true } : none
    case 'paused':
      return { ...none, resume: true, cancel: true }
    default:
      // No job yet, or the last one ended (completed, failed, cancelled, interrupted).
      return { ...none, start: state.remaining > 0 }
  }
}

/** Whole seconds left until `resumeAfter` (ISO 8601), never negative; `null` without a time. */
export function secondsUntil(resumeAfter: string | null, now: number): number | null {
  if (!resumeAfter) return null
  const at = Date.parse(resumeAfter)
  if (Number.isNaN(at)) return null
  return Math.max(0, Math.ceil((at - now) / 1000))
}

/** `75` → `1:15`, `3725` → `1:02:05`. */
export function formatCountdown(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m)
  return `${h > 0 ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`
}

/**
 * A once-per-second countdown to `resumeAfter`. `onTick` gets the seconds left; `onDone` runs
 * once when it reaches zero. Returns a function that stops it.
 */
export function startCountdown(resumeAfter: string, onTick: (seconds: number) => void, onDone: () => void, now: () => number = Date.now): () => void {
  let finished = false
  const tick = () => {
    const left = secondsUntil(resumeAfter, now()) ?? 0
    onTick(left)
    if (left <= 0 && !finished) {
      finished = true
      clearInterval(timer)
      onDone()
    }
  }
  const timer = setInterval(tick, 1000)
  tick()
  return () => {
    finished = true
    clearInterval(timer)
  }
}

export const AUTO_RESUME_KEY = (slug: string) => `obt.autoResume.${slug}`

export function loadAutoResume(slug: string): boolean {
  try {
    return localStorage.getItem(AUTO_RESUME_KEY(slug)) === '1'
  } catch {
    return false
  }
}

export function saveAutoResume(slug: string, on: boolean): void {
  try {
    localStorage.setItem(AUTO_RESUME_KEY(slug), on ? '1' : '0')
  } catch {
    // Storage can be unavailable (private mode); the toggle then lasts for the page only.
  }
}

export function percent(done: number, total: number): number {
  return total > 0 ? Math.round((done / total) * 1000) / 10 : 0
}
