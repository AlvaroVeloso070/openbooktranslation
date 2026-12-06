/**
 * Preview (E13-7): read the original, the translation (an export) or both side by side.
 *
 * The translation is the latest export the reader can show (`latestExport`), or the one named by
 * `?export=<file name>` (as `GET .../exports` lists it; the Export screen links here with it).
 * This screen is a lazy route, so foliate-js loads only with it.
 */
import { Loader2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { useBook } from '@/features/book/useBook'
import { getT, useT } from '@/i18n'
import { api } from '@/lib/api/client'
import type { ExportFileOut } from '@/lib/api/types'
import { latestExport, previewFormat, readableExports } from './files'
import { Reader } from './Reader'

/** The query parameter that names the export to show. */
export const EXPORT_PARAM = 'export'

export function PreviewPage() {
  const { book } = useBook()
  const t = useT()
  const [params, setParams] = useSearchParams()
  const requested = params.get(EXPORT_PARAM)
  const [exports, setExports] = useState<{ slug: string; list: ExportFileOut[] } | null>(null)
  const [building, setBuilding] = useState(false)

  // No list: the reader still shows the original and side by side.
  const fetchExports = useCallback(() => api.exports(book.slug, { toast: false }).catch((): ExportFileOut[] => []), [book.slug])

  useEffect(() => {
    let cancelled = false
    fetchExports().then((list) => !cancelled && setExports({ slug: book.slug, list }))
    return () => {
      cancelled = true
    }
  }, [fetchExports, book.slug])

  const list = exports?.slug === book.slug ? exports.list : null
  const readable = list ? readableExports(list) : []
  const named = requested ? (readable.find((e) => e.name === requested) ?? null) : null
  const current = named ?? (list ? latestExport(list, book.source_format) : null)

  useEffect(() => {
    if (!list || !requested || named) return
    const p = getT().preview
    toast.error(p.noExportNamed(requested), { description: p.showingLatest })
  }, [list, requested, named])

  const choose = (name: string) =>
    setParams(
      (p) => {
        p.set(EXPORT_PARAM, name)
        return p
      },
      { replace: true },
    )

  const build = async () => {
    setBuilding(true)
    try {
      const report = await api.buildExport(book.slug, previewFormat(book.output_formats))
      toast.success(getT().preview.built(report.name))
      setExports({ slug: book.slug, list: await fetchExports() })
      choose(report.name)
    } catch {
      // the client showed the error
    } finally {
      setBuilding(false)
    }
  }

  if (!list)
    return (
      <div className="grid h-full place-items-center text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label={t.preview.loading} />
      </div>
    )

  return (
    <Reader
      key={book.slug}
      book={book}
      exports={readable}
      current={current}
      onChooseExport={choose}
      onBuild={() => void build()}
      building={building}
      initialVersion={current || requested ? 'translation' : 'original'}
    />
  )
}
