/** The glossary editor's rows: entries with a stable key, and the CSV import merge. */
import type { GlossaryEntry } from '@/lib/api/types'

/** A glossary entry with a stable key for the list. */
export interface GlossaryRow {
  key: number
  entry: GlossaryEntry
}

let nextKey = 0

export const newRow = (entry: GlossaryEntry): GlossaryRow => ({ key: ++nextKey, entry })

export const toRows = (entries: readonly GlossaryEntry[]): GlossaryRow[] => entries.map(newRow)

/** `rows` with `imported` merged in: the same term (case-insensitive) replaces, new terms are appended. */
export function mergeImported(rows: readonly GlossaryRow[], imported: readonly GlossaryEntry[]): { rows: GlossaryRow[]; added: number; replaced: number } {
  const next = [...rows]
  let added = 0
  let replaced = 0
  for (const entry of imported) {
    const index = next.findIndex((r) => r.entry.term.trim().toLowerCase() === entry.term.trim().toLowerCase())
    if (index >= 0) {
      next[index] = { ...next[index], entry }
      replaced += 1
    } else {
      next.push(newRow(entry))
      added += 1
    }
  }
  return { rows: next, added, replaced }
}

/** DOM id of a glossary cell's input (`glossary-3-term`). */
export const cellId = (index: number, column: string) => `glossary-${index}-${column}`
