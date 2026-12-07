/** The Library screen's search, filter and sort (pure, so they are tested without the UI). */
import type { LibraryBook } from '@/lib/api/types'
import type { LiveCounts } from '@/stores/library'
import { getT } from '@/i18n'
import { bookStatus, percent, type BookStatus } from '@/lib/progress'
import { shownTitle, titleHaystack } from '@/lib/bookTitle'

export type LibraryFilter = 'all' | 'progress' | 'done' | 'new'
export type LibrarySort = 'recent' | 'title' | 'progress'

/** The filters, in the order the Library shows them (labels: `t.library.filters`). */
export const FILTERS: readonly LibraryFilter[] = ['all', 'progress', 'done', 'new']

export function statusOf(book: LibraryBook): BookStatus {
  return bookStatus(book.progress, book.latest_job)
}

function matchesFilter(status: BookStatus, filter: LibraryFilter): boolean {
  switch (filter) {
    case 'progress':
      return status === 'translating' || status === 'paused' || status === 'attention'
    case 'done':
      return status === 'done'
    case 'new':
      return status === 'new'
    default:
      return true
  }
}

/**
 * Whether `book` matches a search: every word must appear in the title or the authors (translated
 * or original) or the file name.
 */
export function matchesQuery(book: LibraryBook, query: string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const haystack = `${titleHaystack(book)} ${book.original_filename}`.toLowerCase()
  return words.every((w) => haystack.includes(w))
}

const byTitle = (a: LibraryBook, b: LibraryBook) => shownTitle(a).localeCompare(shownTitle(b), 'en', { sensitivity: 'base' })

export function compareBooks(sort: LibrarySort): (a: LibraryBook, b: LibraryBook) => number {
  switch (sort) {
    case 'title':
      return byTitle
    case 'progress':
      return (a, b) => percent(b.progress) - percent(a.progress) || byTitle(a, b)
    default:
      return (a, b) => b.updated_at.localeCompare(a.updated_at) || byTitle(a, b)
  }
}

export function visibleBooks(books: readonly LibraryBook[], options: { query: string; filter: LibraryFilter; sort: LibrarySort }): LibraryBook[] {
  return books.filter((b) => matchesQuery(b, options.query) && matchesFilter(statusOf(b), options.filter)).sort(compareBooks(options.sort))
}

/**
 * How much of a book is translated (0–100) for the sidebar: the stored counts, or a job's live
 * counts (the Translate screen's) when they are further along for the same book.
 */
export function livePercent(book: LibraryBook, live: LiveCounts | undefined): number {
  const stored = percent(book.progress)
  if (!live || live.total <= 0 || live.total !== book.progress.total) return stored
  return Math.max(stored, Math.min(100, (live.done / live.total) * 100))
}

/** Books whose latest job runs or is paused (for the sidebar's "In progress"). */
export function activeBooks(books: readonly LibraryBook[]): LibraryBook[] {
  return books.filter((b) => b.latest_job?.status === 'running' || b.latest_job?.status === 'paused')
}

/** "12 chapters", or null for a book without chapters. */
export function chaptersLabel(book: LibraryBook): string | null {
  const n = book.chapters
  if (n <= 0) return null
  return getT().library.chapters(n)
}
