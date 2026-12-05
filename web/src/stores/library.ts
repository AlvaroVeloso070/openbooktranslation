/**
 * The books in the library (`GET /api/projects`), shared by the Library screen, the sidebar and
 * the command palette. Screens call `load()` when they need fresh data; there is no polling here.
 */
import { create } from 'zustand'
import { api, type ApiError } from '@/lib/api/client'
import type { LibraryBook } from '@/lib/api/types'

export type LoadStatus = 'idle' | 'loading' | 'ready' | 'error'

interface LibraryState {
  books: LibraryBook[]
  status: LoadStatus
  error: ApiError | null
  /** Fetch the list. Concurrent calls share one request. */
  load: () => Promise<void>
  /** Add or replace one book (after an import), without a round trip. */
  upsert: (book: LibraryBook) => void
  /** Replace a book already in the list (e.g. with fresher details); does nothing otherwise. */
  upsertIfPresent: (book: LibraryBook) => void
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
  upsertIfPresent: (book) => set((s) => (s.books.some((b) => b.slug === book.slug) ? { books: s.books.map((b) => (b.slug === book.slug ? book : b)) } : s)),
  remove: async (slug) => {
    await api.deleteProject(slug)
    set((s) => ({ books: s.books.filter((b) => b.slug !== slug) }))
  },
  reset: () => {
    inflight = null
    set({ books: [], status: 'idle', error: null })
  },
}))

/** The library entry for `slug`, if the list has it. */
export function useLibraryBook(slug: string | undefined): LibraryBook | undefined {
  return useLibrary((s) => (slug ? s.books.find((b) => b.slug === slug) : undefined))
}
