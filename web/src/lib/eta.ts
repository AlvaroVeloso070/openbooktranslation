/**
 * Time-left estimate for a translation run.
 *
 * The rate is measured in source tokens per millisecond over a sliding window of the most recent
 * `chunk.completed` events, so a run that speeds up or slows down is reflected within a few chunks.
 *
 * The runner times each chunk: `elapsed_ms` is the time its worker spent since its previous chunk
 * done, and `workers` how many workers still run. The rate is then `workers × tokens / elapsed`:
 * each worker's speed, times the workers. This stays right with parallel requests, whose answers
 * arrive in bursts (four workers that started together answer within a second or two, and the time
 * between answers would make them look many times faster than they are), and it slows down as the
 * workers run out of chapters at the end.
 *
 * Chunks without timing (events from an older server) fall back to the time between the samples'
 * `at`. There, paused time (the user's pause or a provider rate limit) is cut out of the window, so
 * it never drags the rate down; timed chunks never include it.
 */
import { getT } from '@/i18n'

export interface EtaSample {
  /** When the chunk completed, in ms since the epoch (the event's `at`). */
  at: number
  /** Source tokens the chunk covered. */
  tokens: number
  /** The time its worker spent on it, in ms (the event's `elapsed_ms`), when the runner timed it. */
  elapsed?: number
  /** Workers still running when it completed (the event's `workers`), when the runner timed it. */
  workers?: number
}

export interface EtaState {
  window: EtaSample[]
  /** Set while the run is paused: when the pause started. */
  pausedAt: number | null
}

export interface EtaOptions {
  /** How many recent samples the rate is measured over. */
  windowSize: number
  /** Below this many samples the estimate is "still calculating". */
  minSamples: number
}

export const DEFAULT_ETA_OPTIONS: EtaOptions = { windowSize: 24, minSamples: 3 }

export function createEta(): EtaState {
  return { window: [], pausedAt: null }
}

export function recordChunk(state: EtaState, sample: EtaSample, options: EtaOptions = DEFAULT_ETA_OPTIONS): EtaState {
  const window = [...state.window, sample].sort((a, b) => a.at - b.at)
  return { ...state, window: window.slice(-options.windowSize) }
}

export function pauseEta(state: EtaState, at: number): EtaState {
  if (state.pausedAt !== null) return state
  return { ...state, pausedAt: at }
}

/** Shift the window forward by the paused time, so the gap does not count as slow progress. */
export function resumeEta(state: EtaState, at: number): EtaState {
  if (state.pausedAt === null) return state
  const gap = Math.max(0, at - state.pausedAt)
  return {
    pausedAt: null,
    window: state.window.map((s) => ({ ...s, at: s.at + gap })),
  }
}

type TimedSample = EtaSample & { elapsed: number; workers: number }

const isTimed = (s: EtaSample): s is TimedSample => s.elapsed !== undefined && s.workers !== undefined

/** Source tokens per millisecond, or null while there are too few samples. */
export function rate(state: EtaState, options: EtaOptions = DEFAULT_ETA_OPTIONS): number | null {
  const { window } = state
  if (window.length < Math.max(2, options.minSamples)) return null
  if (window.every(isTimed)) {
    const elapsed = window.reduce((sum, s) => sum + s.elapsed, 0)
    const tokens = window.reduce((sum, s) => sum + s.tokens, 0)
    const workers = window[window.length - 1].workers
    return elapsed > 0 && tokens > 0 && workers > 0 ? (workers * tokens) / elapsed : null
  }
  const span = window[window.length - 1].at - window[0].at
  if (span <= 0) return null
  // The first sample only opens the window: the work it reports happened before it.
  const tokens = window.slice(1).reduce((sum, s) => sum + s.tokens, 0)
  return tokens > 0 ? tokens / span : null
}

export interface Estimate {
  /** Milliseconds left, or null while calculating. */
  remainingMs: number | null
  /** Expected wall-clock finish (ms since epoch), or null while calculating. */
  finishAt: number | null
  /** Source tokens per minute, or null while calculating. */
  tokensPerMinute: number | null
}

export function estimate(state: EtaState, remainingTokens: number, now: number, options: EtaOptions = DEFAULT_ETA_OPTIONS): Estimate {
  if (remainingTokens <= 0) return { remainingMs: 0, finishAt: now, tokensPerMinute: null }
  const r = rate(state, options)
  if (r === null) return { remainingMs: null, finishAt: null, tokensPerMinute: null }
  const remainingMs = remainingTokens / r
  return { remainingMs, finishAt: now + remainingMs, tokensPerMinute: r * 60_000 }
}

/** "about 2 h 15 min", "about 12 min", "less than a minute". */
export function formatRemaining(ms: number | null): string {
  const t = getT().lib.remaining
  if (ms === null) return t.estimating
  if (ms <= 0) return t.finishing
  const minutes = Math.round(ms / 60_000)
  if (minutes < 1) return t.underAMinute
  if (minutes < 60) return t.about(`${minutes} min`)
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  if (hours >= 24) {
    const days = Math.floor(hours / 24)
    const h = hours % 24
    return t.about(h ? `${days} d ${h} h` : `${days} d`)
  }
  // Round to 5 minutes above an hour: more precision than that is noise.
  const rounded = Math.round(rest / 5) * 5
  if (rounded === 60) return t.about(`${hours + 1} h`)
  return t.about(rounded ? `${hours} h ${rounded} min` : `${hours} h`)
}

/** A time spent: "45 s", "12 min", "2 h 05 min", "1 d 3 h". */
export function formatDuration(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ${String(minutes % 60).padStart(2, '0')} min`
  const days = Math.floor(hours / 24)
  return hours % 24 ? `${days} d ${hours % 24} h` : `${days} d`
}
