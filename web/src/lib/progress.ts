import type { JobOut, StatusCounts } from '@/lib/api/types'

/** Share of the book that is translated (edited blocks count as translated), 0–100. */
export function percent(counts: StatusCounts): number {
  if (counts.total <= 0) return 0
  return Math.min(100, ((counts.done + counts.edited) / counts.total) * 100)
}

/** Whole percent for labels; never shows 100 before the last block is done. */
export function percentLabel(counts: StatusCounts): string {
  const p = percent(counts)
  const whole = p >= 100 ? 100 : Math.min(99, Math.floor(p))
  return `${whole}%`
}

export type BookStatus = 'new' | 'translating' | 'paused' | 'done' | 'attention'

export function bookStatus(counts: StatusCounts, job: JobOut | null): BookStatus {
  if (job?.status === 'running') return 'translating'
  if (job?.status === 'paused') return 'paused'
  if (counts.failed > 0) return 'attention'
  if (counts.total > 0 && counts.done + counts.edited >= counts.total) return 'done'
  if (counts.done + counts.edited === 0) return 'new'
  return 'paused'
}

export const STATUS_LABEL: Record<BookStatus, string> = {
  new: 'Not started',
  translating: 'Translating',
  paused: 'Paused',
  done: 'Translated',
  attention: 'Needs attention',
}

export function emptyCounts(total = 0): StatusCounts {
  return { pending: total, in_progress: 0, done: 0, failed: 0, edited: 0, total }
}
