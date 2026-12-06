/**
 * The glossary table: add, remove and edit terms inline; import and export CSV
 * (`term,translation,note`, see lib/csv.ts). Imported terms replace existing ones with the same
 * term (case-insensitive). Entries the analysis proposed are marked, so they are easy to review.
 * With `filterable`, a filter shows only the rows whose term, translation or note contain the
 * text (rows with an error always show); the rows keep their numbers.
 */
import { Download, Plus, Search, Sparkles, Upload, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { getT, useT } from '@/i18n'
import { CsvError, csvToGlossary, glossaryToCsv } from '@/lib/csv'
import { cn } from '@/lib/utils'
import { cellId, mergeImported, newRow, type GlossaryRow } from './glossaryRows'

/** The columns (labels: `t.book.glossary.columns`). */
const COLUMNS = [{ id: 'term' }, { id: 'translation' }, { id: 'note' }] as const

interface Props {
  rows: GlossaryRow[]
  onChange: (rows: GlossaryRow[]) => void
  /** Errors by `glossary.<row>.<column>`. */
  errors?: Record<string, string>
  filename: string
  disabled?: boolean
  /** Show a filter over the rows. */
  filterable?: boolean
}

export function GlossaryEditor({ rows, onChange, errors = {}, filename, disabled, filterable }: Props) {
  const t = useT().book.glossary
  const fileInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [query, setQuery] = useState('')
  const needle = filterable ? query.trim().toLocaleLowerCase() : ''

  const hasError = (index: number) => COLUMNS.some((c) => errors[`glossary.${index}.${c.id}`])
  const shown = (row: GlossaryRow, index: number) =>
    !needle || hasError(index) || COLUMNS.some((c) => (row.entry[c.id] ?? '').toLocaleLowerCase().includes(needle))
  const visible = rows.filter(shown).length

  const update = (index: number, column: (typeof COLUMNS)[number]['id'], value: string) =>
    onChange(rows.map((r, i) => (i === index ? { ...r, entry: { ...r.entry, [column]: value } } : r)))

  const add = () => {
    // A new (empty) term must be visible.
    setQuery('')
    onChange([...rows, newRow({ term: '', translation: '', note: '', kind: null, source: 'user' })])
    // Focus the new term once it is rendered.
    requestAnimationFrame(() => list.current?.querySelector<HTMLInputElement>(`#${cellId(rows.length, 'term')}`)?.focus())
  }

  const importFile = async (file: File) => {
    try {
      const imported = csvToGlossary(await file.text())
      const merged = mergeImported(rows, imported)
      onChange(merged.rows)
      const g = getT().book.glossary
      toast(g.imported(imported.length), { description: g.importedText(merged.added, merged.replaced) })
    } catch (error) {
      toast.error(getT().book.glossary.importFailed(file.name), { description: error instanceof CsvError ? error.message : String(error) })
    }
  }

  const exportCsv = () => {
    const blob = new Blob([glossaryToCsv(rows.map((r) => r.entry))], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1">
        <Button variant="outline" size="xs" onClick={add} disabled={disabled}>
          <Plus /> {t.addTerm}
        </Button>
        <Button variant="ghost" size="xs" onClick={() => fileInput.current?.click()} disabled={disabled}>
          <Upload /> {t.importCsv}
        </Button>
        <Button variant="ghost" size="xs" onClick={exportCsv} disabled={rows.length === 0}>
          <Download /> {t.exportCsv}
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept=".csv,text/csv"
          className="sr-only"
          tabIndex={-1}
          aria-label={t.csvFile}
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) void importFile(file).finally(() => (e.target.value = ''))
          }}
        />
        {filterable && rows.length > 0 && (
          <label className="relative ml-auto flex items-center">
            <Search className="pointer-events-none absolute left-2 size-3.5 text-faint" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t.filter}
              aria-label={t.filter}
              className="h-6 w-44 rounded-md bg-foreground/[0.05] pl-7 pr-2 text-[0.82rem] outline-none placeholder:text-faint focus:bg-foreground/[0.07] focus-visible:ring-2 focus-visible:ring-ring"
            />
          </label>
        )}
      </div>
      {rows.length === 0 ? (
        <p className="text-[0.82rem] leading-relaxed text-muted-foreground">{t.empty}</p>
      ) : visible === 0 ? (
        <p className="text-[0.82rem] leading-relaxed text-muted-foreground">{t.noMatch(query.trim())}</p>
      ) : (
        <div ref={list} role="table" aria-label={t.table} className="divide-y divide-border rounded-lg border border-border">
          <div role="row" className="grid grid-cols-[1fr_1fr_0.8fr_1.75rem] text-[0.75rem] text-faint">
            {COLUMNS.map((c) => (
              <span key={c.id} role="columnheader" className="px-2.5 py-1">
                {t.columns[c.id]}
              </span>
            ))}
            <span role="columnheader" className="sr-only">
              {t.actions}
            </span>
          </div>
          {rows.map((row, index) => {
            if (!shown(row, index)) return null
            const fromAnalysis = row.entry.source === 'analyze'
            const rowErrors = COLUMNS.flatMap((c) => {
              const message = errors[`glossary.${index}.${c.id}`]
              return message ? [{ column: c.id, message }] : []
            })
            return (
              <div key={row.key} role="row" className={cn('group', fromAnalysis && 'bg-tint/40')} data-source={row.entry.source}>
                <div className="grid grid-cols-[1fr_1fr_0.8fr_1.75rem] items-center">
                  {COLUMNS.map((c, ci) => {
                    const error = errors[`glossary.${index}.${c.id}`]
                    return (
                      <span key={c.id} role="cell" className={cn('min-w-0', ci > 0 && 'border-l border-border')}>
                        <input
                          id={cellId(index, c.id)}
                          aria-label={`${t.columns[c.id]} ${index + 1}`}
                          value={row.entry[c.id] ?? ''}
                          disabled={disabled}
                          aria-invalid={error ? true : undefined}
                          aria-describedby={error ? `${cellId(index, c.id)}-error` : undefined}
                          onChange={(e) => update(index, c.id, e.target.value)}
                          className={cn(
                            'h-8 w-full min-w-0 bg-transparent px-2.5 text-sm outline-none focus-visible:bg-foreground/[0.04]',
                            error && 'text-destructive',
                          )}
                        />
                      </span>
                    )
                  })}
                  <span role="cell" className="grid place-items-center">
                    <button
                      type="button"
                      aria-label={t.removeTerm(index + 1)}
                      disabled={disabled}
                      onClick={() => onChange(rows.filter((_, i) => i !== index))}
                      className="grid size-6 place-items-center rounded text-faint opacity-0 transition-opacity group-hover:opacity-100 hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    >
                      <X className="size-3.5" />
                    </button>
                  </span>
                </div>
                {fromAnalysis && (
                  <p className="flex items-center gap-1 px-2.5 pb-1 text-[0.72rem] text-primary">
                    <Sparkles className="size-3" /> {t.fromAnalysis}
                    {row.entry.kind ? ` · ${row.entry.kind}` : ''}
                  </p>
                )}
                {rowErrors.map((e) => (
                  <p key={e.column} id={`${cellId(index, e.column)}-error`} className="px-2.5 pb-1 text-[0.75rem] text-destructive">
                    {e.message}
                  </p>
                ))}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
