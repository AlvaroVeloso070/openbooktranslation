/**
 * The Review screen's calls that `api` in `@/lib/api/client` does not cover yet (E12-6 and
 * E12-7): retranslate with a note and a model, mark a finding as fine and undo it, an engine's
 * models, and every open finding of the book.
 */
import { call, client, type CallOptions } from '@/lib/api/client'
import type { BlockOut, CheckName, FindingOut } from '@/lib/api/types'

const atBlock = (slug: string, blockId: string) => ({ params: { path: { slug, block_id: blockId } } })
const atDismissal = (slug: string, blockId: string, check: CheckName) => ({ params: { path: { slug, block_id: blockId, check } } })

export interface RetranslateOptions {
  /** Replace a translation edited by hand (the server answers 409 `block_edited` otherwise). */
  force?: boolean
  /** What was wrong, for the engine (at most 2000 characters; never stored). */
  note?: string | null
  /** Another model of the book's engine, for this time only. */
  model?: string | null
}

/** The most findings `GET .../findings` returns at once. */
const FINDINGS_PAGE = 500

export const reviewApi = {
  retranslate: (slug: string, blockId: string, { force = false, note = null, model = null }: RetranslateOptions = {}, o?: CallOptions) =>
    call(() => client.POST('/api/projects/{slug}/blocks/{block_id}/retranslate', { ...atBlock(slug, blockId), body: { force, note, model } }), o),

  /** Mark the block's `check` finding as fine; answers with the block. */
  dismiss: (slug: string, blockId: string, check: CheckName, o?: CallOptions): Promise<BlockOut> =>
    call(() => client.PUT('/api/projects/{slug}/blocks/{block_id}/dismissals/{check}', atDismissal(slug, blockId, check)), o),

  /** Undo `dismiss`; answers with the block. */
  undismiss: (slug: string, blockId: string, check: CheckName, o?: CallOptions): Promise<BlockOut> =>
    call(() => client.DELETE('/api/projects/{slug}/blocks/{block_id}/dismissals/{check}', atDismissal(slug, blockId, check)), o),

  models: (engineId: string, o?: CallOptions) => call(() => client.GET('/api/engines/{engine_id}/models', { params: { path: { engine_id: engineId } } }), o),

  /** Every open (not dismissed) finding of the book, page by page. */
  openFindings: async (slug: string, o?: CallOptions): Promise<FindingOut[]> => {
    const items: FindingOut[] = []
    for (;;) {
      const page = await call(
        () => client.GET('/api/projects/{slug}/findings', { params: { path: { slug }, query: { offset: items.length, limit: FINDINGS_PAGE } } }),
        o,
      )
      items.push(...page.items)
      if (page.items.length === 0 || items.length >= page.total) return items
    }
  },
}
