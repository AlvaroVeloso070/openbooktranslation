/** Which blocks the Review screen shows: a filter, a text search, and moving between blocks. */
import type { BlockOut, CheckName, FindingOut } from '@/api/types'
import { stripPlaceholders } from './placeholders'

export type ReviewFilter = 'all' | 'attention' | 'corrected' | 'edited'

export type Dismissed = Readonly<Record<string, readonly CheckName[]>>

/** Findings nobody marked as fine. */
export function openFindings(block: BlockOut, dismissed: Dismissed): FindingOut[] {
  const hidden = dismissed[block.id] ?? []
  return block.findings.filter((f) => !hidden.includes(f.check))
}

/** A block needs attention when it failed or has an open finding. */
export function needsAttention(block: BlockOut, dismissed: Dismissed): boolean {
  return block.status === 'failed' || openFindings(block, dismissed).length > 0
}

export function matchesFilter(block: BlockOut, filter: ReviewFilter, dismissed: Dismissed): boolean {
  switch (filter) {
    case 'all':
      return true
    case 'attention':
      return needsAttention(block, dismissed)
    case 'corrected':
      return block.revision != null
    case 'edited':
      return block.status === 'edited'
  }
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

export function filterCounts(blocks: readonly BlockOut[], dismissed: Dismissed): Record<ReviewFilter, number> {
  const counts: Record<ReviewFilter, number> = { all: blocks.length, attention: 0, corrected: 0, edited: 0 }
  for (const b of blocks) {
    if (needsAttention(b, dismissed)) counts.attention += 1
    if (b.revision) counts.corrected += 1
    if (b.status === 'edited') counts.edited += 1
  }
  return counts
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

/** The next (or previous) block that needs attention after `current`, wrapping around the book. */
export function nextIssue(blocks: readonly BlockOut[], current: string | null, delta: 1 | -1, dismissed: Dismissed): string | null {
  const n = blocks.length
  if (n === 0) return null
  const at = current == null ? (delta > 0 ? -1 : n) : blocks.findIndex((b) => b.id === current)
  for (let i = 1; i <= n; i++) {
    const b = blocks[(((at + delta * i) % n) + n) % n]
    if (needsAttention(b, dismissed)) return b.id
  }
  return null
}
