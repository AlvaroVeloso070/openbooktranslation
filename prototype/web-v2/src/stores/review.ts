/**
 * The Review screen's data: blocks per book, and what changing them does.
 *
 * Mirrors the backend: saving is `PATCH /projects/{slug}/blocks/{id}` (status `edited`, then the
 * checks run again), retranslating is `POST .../blocks/{id}/retranslate` and "Run checks" is
 * `POST /projects/{slug}/qa`. Two things are PROPOSED: a note for the engine when retranslating,
 * and marking a finding as fine (no endpoint dismisses a finding today).
 */
import { create } from 'zustand'
import type { BlockOut, CheckName } from '@/api/types'
import { CHAPTER_TITLES, countsByDocument, FABLES_SLUG, fablesBlocks, findingsFor, referenceTranslation } from '@/mocks/review'
import { useLibrary } from './library'

export interface CheckRun {
  checked: number
  findings: number
  flagged: number
}

interface ReviewState {
  books: Record<string, BlockOut[]>
  /** Checks someone marked as fine, per block id (until the text changes). */
  dismissed: Record<string, CheckName[]>
  /** Blocks being translated again. */
  busy: Record<string, boolean>
  /** Books whose checks are running. */
  checking: Record<string, boolean>

  save: (slug: string, id: string, text: string) => void
  /** Put a block back as it was (Undo). */
  restore: (slug: string, block: BlockOut, dismissed?: CheckName[]) => void
  retranslate: (slug: string, id: string, options: { engine: string; model: string; note?: string }) => Promise<'changed' | 'same'>
  dismiss: (id: string, check: CheckName) => void
  runChecks: (slug: string) => Promise<CheckRun>
}

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export const useReview = create<ReviewState>()((set, get) => {
  const replace = (slug: string, id: string, fn: (b: BlockOut) => BlockOut) => {
    set((s) => ({ books: { ...s.books, [slug]: (s.books[slug] ?? []).map((b) => (b.id === id ? fn(b) : b)) } }))
    sync(slug)
  }
  const forget = (id: string) =>
    set((s) => {
      const dismissed = { ...s.dismissed }
      delete dismissed[id]
      return { dismissed }
    })
  /** Keep the library's progress in step with the blocks. */
  const sync = (slug: string) => {
    const blocks = get().books[slug]
    if (blocks) useLibrary.getState().setDocumentCounts(slug, countsByDocument(blocks, CHAPTER_TITLES.length))
  }
  const now = () => new Date().toISOString()

  return {
    books: { [FABLES_SLUG]: fablesBlocks() },
    dismissed: {},
    busy: {},
    checking: {},

    save: (slug, id, text) => {
      replace(slug, id, (b) => {
        const next: BlockOut = { ...b, translation: text, status: 'edited', error: null, updated_at: now() }
        return { ...next, findings: findingsFor(next, now()) }
      })
      forget(id)
    },

    restore: (slug, block, dismissed) => {
      replace(slug, block.id, () => block)
      if (dismissed) set((s) => ({ dismissed: { ...s.dismissed, [block.id]: dismissed } }))
    },

    retranslate: async (slug, id, { engine, model, note }) => {
      set((s) => ({ busy: { ...s.busy, [id]: true } }))
      // A note makes the engine take a little longer; it is only a prototype, the text is the same.
      await delay(1100 + Math.random() * 900 + (note ? 500 : 0))
      const before = get().books[slug]?.find((b) => b.id === id)
      const text = referenceTranslation(id) ?? before?.translation ?? ''
      const same = before?.translation === text && before.status !== 'failed'
      replace(slug, id, (b) => {
        const next: BlockOut = {
          ...b,
          translation: text,
          status: 'done',
          error: null,
          attempts: b.attempts + 1,
          engine,
          model,
          updated_at: now(),
          revision: null,
        }
        return { ...next, findings: findingsFor(next, now()) }
      })
      forget(id)
      set((s) => ({ busy: { ...s.busy, [id]: false } }))
      return same ? 'same' : 'changed'
    },

    dismiss: (id, check) => set((s) => ({ dismissed: { ...s.dismissed, [id]: [...(s.dismissed[id] ?? []), check] } })),

    runChecks: async (slug) => {
      set((s) => ({ checking: { ...s.checking, [slug]: true } }))
      await delay(900)
      const at = now()
      const blocks = (get().books[slug] ?? []).map((b) => ({ ...b, findings: findingsFor(b, at) }))
      const dismissed = get().dismissed
      const visible = (b: BlockOut) => b.findings.filter((f) => !(dismissed[b.id] ?? []).includes(f.check))
      set((s) => ({ books: { ...s.books, [slug]: blocks }, checking: { ...s.checking, [slug]: false } }))
      const checked = blocks.filter((b) => b.translation != null && b.status !== 'failed')
      return {
        checked: checked.length,
        findings: blocks.reduce((n, b) => n + visible(b).length, 0),
        flagged: blocks.filter((b) => visible(b).length > 0).length,
      }
    },
  }
})
