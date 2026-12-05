/**
 * The glossary table: add, remove and edit terms inline; import and export CSV
 * (`term,translation,note`, see lib/csv.ts). Imported terms replace existing ones with the same
 * term (case-insensitive). Entries the analysis proposed are marked, so they are easy to review.
 */
import { Download, Plus, Sparkles, Upload, X } from 'lucide-react'
import { useRef } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { CsvError, csvToGlossary, glossaryToCsv } from '@/lib/csv'
import { cn } from '@/lib/utils'
import { cellId, mergeImported, newRow, type GlossaryRow } from './glossaryRows'

const COLUMNS = [
  { id: 'term', label: 'Term' },
  { id: 'translation', label: 'Translation' },
  { id: 'note', label: 'Note' },
] as const

interface Props {
  rows: GlossaryRow[]
  onChange: (rows: GlossaryRow[]) => void
  /** Errors by `glossary.<row>.<column>`. */
  errors?: Record<string, string>
  filename: string
  disabled?: boolean
}

export function GlossaryEditor({ rows, onChange, errors = {}, filename, disabled }: Props) {
  const fileInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)

  const update = (index: number, column: (typeof COLUMNS)[number]['id'], value: string) =>
    onChange(rows.map((r, i) => (i === index ? { ...r, entry: { ...r.entry, [column]: value } } : r)))

  const add = () => {
    onChange([...rows, newRow({ term: '', translation: '', note: '', kind: null, source: 'user' })])
    // Focus the new term once it is rendered.
    requestAnimationFrame(() => list.current?.querySelector<HTMLInputElement>(`#${cellId(rows.length, 'term')}`)?.focus())
  }

  const importFile = async (file: File) => {
    try {
      const imported = csvToGlossary(await file.text())
      const merged = mergeImported(rows, imported)
      onChange(merged.rows)
      toast(`Imported ${imported.length} ${imported.length === 1 ? 'term' : 'terms'}`, {
        description: `${merged.added} new, ${merged.replaced} replaced. Save to keep them.`,
      })
    } catch (error) {
      toast.error(`Could not import “${file.name}”`, { description: error instanceof CsvError ? error.message : String(error) })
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
          <Plus /> Add term
        </Button>
        <Button variant="ghost" size="xs" onClick={() => fileInput.current?.click()} disabled={disabled}>
          <Upload /> Import CSV
        </Button>
        <Button variant="ghost" size="xs" onClick={exportCsv} disabled={rows.length === 0}>
          <Download /> Export CSV
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept=".csv,text/csv"
          className="sr-only"
          tabIndex={-1}
          aria-label="Glossary CSV file"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) void importFile(file).finally(() => (e.target.value = ''))
          }}
        />
      </div>
      {rows.length === 0 ? (
        <p className="text-[0.82rem] leading-relaxed text-muted-foreground">
          No terms yet. Add names and recurring terms so they are translated the same way every time. The analysis fills this in too.
        </p>
      ) : (
        <div ref={list} role="table" aria-label="Glossary" className="divide-y divide-border rounded-lg border border-border">
          <div role="row" className="grid grid-cols-[1fr_1fr_0.8fr_1.75rem] text-[0.75rem] text-faint">
            {COLUMNS.map((c) => (
              <span key={c.id} role="columnheader" className="px-2.5 py-1">
                {c.label}
              </span>
            ))}
            <span role="columnheader" className="sr-only">
              Actions
            </span>
          </div>
          {rows.map((row, index) => {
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
                          aria-label={`${c.label} ${index + 1}`}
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
                      aria-label={`Remove term ${index + 1}`}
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
                    <Sparkles className="size-3" /> From the analysis{row.entry.kind ? ` · ${row.entry.kind}` : ''}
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
