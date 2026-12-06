/**
 * Glossary CSV import and export (RFC 4180: comma-separated, `"` quoting, `""` escapes).
 *
 * Columns: `term,translation,note`. A header row is optional on import (recognised by its
 * first cell being `term`); export always writes one.
 */
import { getT } from '@/i18n'
import type { GlossaryEntry } from '@/lib/api/types'

export class CsvError extends Error {}

/** Rows of cells. Accepts `\n` and `\r\n` line ends and quoted cells with line breaks. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let quoted = false
  let i = 0
  const input = text.replace(/^\uFEFF/, '')
  while (i < input.length) {
    const char = input[i]
    if (quoted) {
      if (char === '"') {
        if (input[i + 1] === '"') {
          cell += '"'
          i += 2
          continue
        }
        quoted = false
        i += 1
        continue
      }
      cell += char
      i += 1
      continue
    }
    if (char === '"' && cell === '') {
      quoted = true
    } else if (char === ',') {
      row.push(cell)
      cell = ''
    } else if (char === '\n' || char === '\r') {
      row.push(cell)
      rows.push(row)
      row = []
      cell = ''
      if (char === '\r' && input[i + 1] === '\n') i += 1
    } else {
      cell += char
    }
    i += 1
  }
  if (quoted) throw new CsvError(getT().lib.csv.unterminated)
  if (cell !== '' || row.length > 0) {
    row.push(cell)
    rows.push(row)
  }
  return rows.filter((r) => r.some((c) => c.trim() !== ''))
}

function quote(cell: string): string {
  return /[",\r\n]/.test(cell) || cell !== cell.trim() ? `"${cell.replaceAll('"', '""')}"` : cell
}

export function glossaryToCsv(entries: readonly GlossaryEntry[]): string {
  const lines = [['term', 'translation', 'note'], ...entries.map((e) => [e.term, e.translation, e.note ?? ''])]
  return lines.map((cells) => cells.map(quote).join(',')).join('\r\n') + '\r\n'
}

/** Glossary entries from CSV text. Raises {@link CsvError} with the offending line. */
export function csvToGlossary(text: string): GlossaryEntry[] {
  const rows = parseCsv(text)
  if (rows.length > 0 && rows[0][0]?.trim().toLowerCase() === 'term') rows.shift()
  return rows.map((cells, index) => {
    const [term = '', translation = '', note = ''] = cells
    if (!term.trim()) throw new CsvError(getT().lib.csv.emptyTerm(index + 1))
    if (cells.length > 3) throw new CsvError(getT().lib.csv.tooManyColumns(index + 1))
    return { term: term.trim(), translation: translation.trim(), note: note.trim(), source: 'user' }
  })
}
