/**
 * The books in the library (`GET /api/projects`), shared by the Library screen, the sidebar and
 * the command palette. Screens call `load()` when they need fresh data; there is no polling here.
 *
 * Two more things the sidebar shows, handed over by the book screens:
 * - `details`: the open book as `GET /api/projects/{slug}` has it (with its findings), from `BookRoute`;
 * - `live`: a running job's counts from its event stream, from the Translate screen, so the sidebar's
 *   "In progress" entry moves with the screen rather than with the last reload.
 */
import { create } from 'zustand'
import { api, type ApiError } from '@/lib/api/client'
import type { LibraryBook, ProjectOut } from '@/lib/api/types'

export type LoadStatus = 'idle' | 'loading' | 'ready' | 'error'

/** A job's live counts: translated (done or edited), failed and all paragraphs of the book. */
export interface LiveCounts {
  done: number
  failed: number
  total: number
}

export interface LibraryState {
  books: LibraryBook[]
  status: LoadStatus
  error: ApiError | null
  /** The book open in the book screens, with its details. */
  details: ProjectOut | null
  /** Live counts of running jobs, per book (set by the Translate screen). */
  live: Record<string, LiveCounts | undefined>
  /** Fetch the list. Concurrent calls share one request. */
  load: () => Promise<void>
  /** Add or replace one book (after an import), without a round trip. */
  upsert: (book: LibraryBook) => void
  /** The open book was (re)loaded: keep its details, and its list entry in step. */
  opened: (book: ProjectOut) => void
  setLive: (slug: string, counts: LiveCounts) => void
  /** Delete a book on the server, then drop it from the list. Rejects (and toasts) on failure. */
  remove: (slug: string) => Promise<void>
  /** Back to the first state (tests). */
  reset: () => void
}

let inflight: Promise<void> | null = null

export const useLibrary = create<LibraryState>()((set, get) => ({
  books: [],
  status: 'idle',
  error: null,
  details: null,
  live: {},
  load: () => {
    if (inflight) return inflight
    if (get().status !== 'ready') set({ status: 'loading' })
    inflight = api
      .projects({ toast: false })
      .then(
        (books) => set({ books, status: 'ready', error: null }),
        (error: ApiError) => set({ status: 'error', error }),
      )
      .finally(() => {
        inflight = null
      })
    return inflight
  },
  upsert: (book) =>
    set((s) => {
      const rest = s.books.filter((b) => b.slug !== book.slug)
      return { books: [book, ...rest] }
    }),
  opened: (book) =>
    set((s) => ({
      details: book,
      books: s.books.some((b) => b.slug === book.slug) ? s.books.map((b) => (b.slug === book.slug ? book : b)) : s.books,
    })),
  setLive: (slug, counts) => set((s) => ({ live: { ...s.live, [slug]: counts } })),
  remove: async (slug) => {
    await api.deleteProject(slug)
    set((s) => ({ books: s.books.filter((b) => b.slug !== slug) }))
  },
  reset: () => {
    inflight = null
    set({ books: [], status: 'idle', error: null, details: null, live: {} })
  },
}))

/** The library entry for `slug`, if the list has it. */
export function useLibraryBook(slug: string | undefined): LibraryBook | undefined {
  return useLibrary((s) => (slug ? s.books.find((b) => b.slug === slug) : undefined))
}
