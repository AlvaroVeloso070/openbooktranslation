/**
 * The Review screen's data: the filter and the search (the toolbar and the list share them), the
 * blocks loaded so far per chapter, and which chapters have open findings.
 *
 * Blocks load chapter by chapter, a page at a time (`GET .../documents/{idx}/blocks`), as the
 * list scrolls: `loadMore(idx)` asks for the next page of one chapter with the filter's query.
 * Changing the filter or running the checks starts over; answers to an earlier generation are
 * dropped. A block that changes (`put`) is replaced wherever it is loaded.
 */
import { create } from 'zustand'
import { api } from '@/lib/api/client'
import type { BlockOut } from '@/lib/api/types'
import { filterQueries, indexFindings, mergeBySeq, reindex, type BlockQuery, type IssueIndex, type ReviewFilter } from '@/lib/reviewFilter'
import { reviewApi } from './reviewApi'

/** Blocks per page (the server allows up to 500). */
export const PAGE_SIZE = 200
/** A filtered listing (failed, findings, corrections) is small: it loads whole, in pages this big. */
const FILTERED_PAGE = 500

export interface ChapterBlocks {
  items: BlockOut[]
  /** How many blocks the listing has; null before the first page. */
  total: number | null
  loading: boolean
  error: boolean
}

export const isComplete = (c: ChapterBlocks | undefined): boolean => c != null && c.total != null && c.items.length >= c.total

interface ReviewState {
  slug: string | null
  filter: ReviewFilter
  query: string
  pageSize: number
  chapters: Record<number, ChapterBlocks>
  /** Blocks with open findings per chapter; null until loaded. */
  issues: IssueIndex | null
  /** Blocks being translated again. */
  busy: Record<string, boolean>
  generation: number
  /** In "Needs attention" and "Corrected", show what the review pass changed in every corrected paragraph. */
  showChanges: boolean

  /** Start over for a book. */
  open: (slug: string) => void
  setFilter: (filter: ReviewFilter) => void
  setQuery: (query: string) => void
  setShowChanges: (show: boolean) => void
  /** Load the next page of a chapter (or wait for the one on its way; nothing once complete). */
  loadMore: (idx: number) => Promise<void>
  /** Load the rest of these chapters, one page after another, while a search is on. */
  loadAll: (indexes: readonly number[]) => Promise<void>
  loadIssues: () => Promise<void>
  /** A block changed: replace it wherever it is loaded. */
  put: (block: BlockOut) => void
  setBusy: (id: string, busy: boolean) => void
  /** Forget the loaded blocks and the findings (after "Run checks"). */
  reset: () => void
}

const EMPTY: ChapterBlocks = { items: [], total: null, loading: false, error: false }

async function loadWhole(slug: string, idx: number, query: BlockQuery): Promise<BlockOut[]> {
  const items: BlockOut[] = []
  for (;;) {
    const page = await api.blocks(slug, idx, { ...query, offset: items.length, limit: FILTERED_PAGE }, { toast: false })
    items.push(...page.items)
    if (page.items.length === 0 || items.length >= page.total) return items
  }
}

export const useReviewStore = create<ReviewState>()((set, get) => {
  /** The latest findings request: earlier answers are dropped. */
  let issuesToken = 0
  /** Pages on their way, per generation and chapter. */
  const inflight = new Map<string, Promise<void>>()

  const patchChapter = (idx: number, patch: Partial<ChapterBlocks>) =>
    set((s) => ({ chapters: { ...s.chapters, [idx]: { ...(s.chapters[idx] ?? EMPTY), ...patch } } }))

  const fetchPage = async (slug: string, idx: number, filter: ReviewFilter, generation: number) => {
    const chapter = get().chapters[idx]
    patchChapter(idx, { loading: true, error: false })
    try {
      let items: BlockOut[]
      let total: number
      if (filter === 'all') {
        const page = await api.blocks(slug, idx, { offset: chapter?.items.length ?? 0, limit: get().pageSize }, { toast: false })
        items = mergeBySeq(chapter?.items ?? [], page.items)
        total = page.total
      } else {
        items = mergeBySeq(...(await Promise.all(filterQueries(filter).map((q) => loadWhole(slug, idx, q)))))
        total = items.length
      }
      if (get().generation !== generation) return
      // Blocks changed while the page was on its way keep their newer state.
      const changed = new Map((get().chapters[idx]?.items ?? []).map((b) => [b.id, b]))
      patchChapter(idx, { items: items.map((b) => changed.get(b.id) ?? b), total, loading: false })
    } catch {
      if (get().generation !== generation) return
      patchChapter(idx, { loading: false, error: true })
    }
  }

  return {
    slug: null,
    filter: 'all',
    query: '',
    pageSize: PAGE_SIZE,
    chapters: {},
    issues: null,
    busy: {},
    generation: 0,
    showChanges: true,

    open: (slug) => {
      set((s) => ({ slug, filter: 'all', query: '', chapters: {}, issues: null, busy: {}, generation: s.generation + 1, showChanges: true }))
      void get().loadIssues()
    },

    setFilter: (filter) => {
      if (filter === get().filter) return
      set((s) => ({ filter, chapters: {}, generation: s.generation + 1 }))
    },

    setQuery: (query) => set({ query }),

    setShowChanges: (showChanges) => set({ showChanges }),

    loadMore: (idx) => {
      const { slug, filter, generation } = get()
      const key = `${generation}:${idx}`
      const pending = inflight.get(key)
      if (pending) return pending
      if (!slug || isComplete(get().chapters[idx])) return Promise.resolve()
      const promise = fetchPage(slug, idx, filter, generation).finally(() => inflight.delete(key))
      inflight.set(key, promise)
      return promise
    },

    loadAll: async (indexes) => {
      const generation = get().generation
      for (const idx of indexes) {
        while (get().generation === generation && get().query.trim() && !isComplete(get().chapters[idx])) {
          await get().loadMore(idx)
          if (get().chapters[idx]?.error) break
        }
      }
    },

    loadIssues: async () => {
      const slug = get().slug
      if (!slug) return
      const token = ++issuesToken
      try {
        const findings = await reviewApi.openFindings(slug, { toast: false })
        if (token === issuesToken && get().slug === slug) set({ issues: indexFindings(findings) })
      } catch {
        // The rail falls back to the failed counts; the listing still filters on the server.
      }
    },

    put: (block) =>
      set((s) => {
        const chapter = s.chapters[block.document_idx]
        const items = chapter?.items.map((b) => (b.id === block.id ? block : b))
        return {
          chapters: chapter && items ? { ...s.chapters, [block.document_idx]: { ...chapter, items } } : s.chapters,
          issues: s.issues ? reindex(s.issues, block) : s.issues,
        }
      }),

    setBusy: (id, busy) => set((s) => ({ busy: { ...s.busy, [id]: busy } })),

    reset: () => {
      set((s) => ({ chapters: {}, issues: null, generation: s.generation + 1 }))
      void get().loadIssues()
    },
  }
})
