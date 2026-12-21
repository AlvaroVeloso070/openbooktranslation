/**
 * Which blocks the Review screen shows: a filter, a text search, and moving between blocks.
 *
 * The server filters each chapter's listing (`filterQueries`); the same rules run again in the
 * browser (`matchesFilter`), so a block that a change takes out of the filter leaves the list
 * once the selection moves on. Findings marked as fine (`dismissed`) do not count.
 */
import type { BlockOut, CheckFilter, DocumentOut, FindingOut, Severity, TranslationStatus } from '@/lib/api/types'
import { stripPlaceholders } from './placeholders'

export type ReviewFilter = 'all' | 'attention' | 'corrected' | 'edited' | 'failed'

/** Findings nobody marked as fine. */
export function openFindings(block: BlockOut): FindingOut[] {
  return block.findings.filter((f) => !f.dismissed)
}

/** A block needs attention when it failed or has an open finding. */
export function needsAttention(block: BlockOut): boolean {
  return block.status === 'failed' || openFindings(block).length > 0
}

/** The filters where every corrected paragraph can show its changes at once (the "Show changes" switch). */
export function showsChanges(filter: ReviewFilter): boolean {
  return filter === 'attention' || filter === 'corrected'
}

export function matchesFilter(block: BlockOut, filter: ReviewFilter): boolean {
  switch (filter) {
    case 'all':
      return true
    case 'attention':
      return needsAttention(block)
    case 'corrected':
      return block.revision != null
    case 'edited':
      return block.status === 'edited'
    case 'failed':
      return block.status === 'failed'
  }
}

/** The block listing's query parameters for a filter (several listings are merged by `seq`). */
export interface BlockQuery {
  status?: TranslationStatus
  check?: CheckFilter
  revised?: boolean
}

export function filterQueries(filter: ReviewFilter): BlockQuery[] {
  switch (filter) {
    case 'all':
      return [{}]
    case 'attention':
      return [{ check: 'any' }, { status: 'failed' }]
    case 'corrected':
      return [{ revised: true }]
    case 'edited':
      return [{ status: 'edited' }]
    case 'failed':
      return [{ status: 'failed' }]
  }
}

/** Blocks of several listings of one chapter, once each, in reading order. */
export function mergeBySeq(...lists: readonly BlockOut[][]): BlockOut[] {
  const byId = new Map<string, BlockOut>()
  for (const list of lists) for (const b of list) byId.set(b.id, b)
  return [...byId.values()].sort((a, b) => a.seq - b.seq)
}

/** Case- and accent-insensitive search in the original and the translation. */
export function matchesQuery(block: BlockOut, query: string): boolean {
  const q = fold(query.trim())
  if (!q) return true
  return fold(stripPlaceholders(block.source)).includes(q) || fold(stripPlaceholders(block.translation ?? '')).includes(q)
}

function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

/** Per chapter, the blocks with open findings (from `GET .../findings`). */
export type IssueIndex = Readonly<Record<number, readonly string[]>>

export function indexFindings(findings: readonly Pick<FindingOut, 'block_id' | 'document_idx' | 'dismissed'>[]): IssueIndex {
  const index: Record<number, string[]> = {}
  for (const f of findings) {
    if (f.dismissed) continue
    const ids = (index[f.document_idx] ??= [])
    if (!ids.includes(f.block_id)) ids.push(f.block_id)
  }
  return index
}

/** The index after `block` changed (edited, translated again, a finding marked as fine). */
export function reindex(index: IssueIndex, block: BlockOut): IssueIndex {
  const ids = index[block.document_idx] ?? []
  const has = ids.includes(block.id)
  const open = openFindings(block).length > 0
  if (has === open) return index
  return { ...index, [block.document_idx]: open ? [...ids, block.id] : ids.filter((id) => id !== block.id) }
}

/** Paragraphs of a chapter that need attention: failed ones and those with open findings. */
export function chapterIssues(doc: Pick<DocumentOut, 'idx' | 'progress'>, index: IssueIndex | null): number {
  return doc.progress.failed + (index?.[doc.idx]?.length ?? 0)
}

/**
 * Whether a chapter can have blocks in the filter, from what the book's counts say. Unknown
 * cases (corrections, findings before the index loads) say yes; the listing settles them.
 */
export function chapterMayMatch(doc: Pick<DocumentOut, 'idx' | 'blocks' | 'progress'>, filter: ReviewFilter, index: IssueIndex | null): boolean {
  if (doc.blocks === 0) return false
  switch (filter) {
    case 'all':
      return true
    case 'attention':
      return index == null || chapterIssues(doc, index) > 0
    case 'corrected':
      return doc.progress.done + doc.progress.edited > 0
    case 'edited':
      return doc.progress.edited > 0
    case 'failed':
      return doc.progress.failed > 0
  }
}

const SEVERITY_RANK: Record<Severity, number> = { info: 0, warning: 1, error: 2 }

/** The most serious severity among findings, if any. */
export function worstSeverity(findings: readonly { severity: Severity }[]): Severity | null {
  let worst: Severity | null = null
  for (const f of findings) if (worst == null || SEVERITY_RANK[f.severity] > SEVERITY_RANK[worst]) worst = f.severity
  return worst
}

/**
 * The block `step` places away from `current` among `ids` (the visible ones), stopping at the
 * ends. With no current block, moving forward starts at the first and back at the last.
 */
export function step(ids: readonly string[], current: string | null, delta: 1 | -1): string | null {
  if (ids.length === 0) return null
  const at = current == null ? -1 : ids.indexOf(current)
  if (at < 0) return delta > 0 ? ids[0] : ids[ids.length - 1]
  return ids[Math.min(ids.length - 1, Math.max(0, at + delta))]
}

/** The next (or previous) block that needs attention after `current`, wrapping around. */
export function nextIssue(blocks: readonly BlockOut[], current: string | null, delta: 1 | -1): string | null {
  const n = blocks.length
  if (n === 0) return null
  const at = current == null ? (delta > 0 ? -1 : n) : blocks.findIndex((b) => b.id === current)
  for (let i = 1; i <= n; i++) {
    const b = blocks[(((at + delta * i) % n) + n) % n]
    if (needsAttention(b)) return b.id
  }
  return null
}
