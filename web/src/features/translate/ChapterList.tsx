import { useState } from 'react'
import { Bar } from '@/components/Motion'
import { Button } from '@/components/ui/button'
import { useT } from '@/i18n'
import type { ProjectOut } from '@/lib/api/types'
import { percent } from '@/lib/progress'
import { cn } from '@/lib/utils'
import { chapterTitle, currentChapter } from './runView'

const COLLAPSED = 14

/** Per-chapter progress. Long books show the chapters around the one being translated. */
export function ChapterList({ book, running }: { book: ProjectOut; running: boolean }) {
  const t = useT().translate.chapterList
  const current = currentChapter(book)
  const [expanded, setExpanded] = useState(false)
  const docs = book.documents
  const currentPos = Math.max(
    0,
    docs.findIndex((d) => d.idx === current),
  )
  const start = expanded || docs.length <= COLLAPSED ? 0 : Math.max(0, Math.min(docs.length - COLLAPSED, currentPos - 4))
  const shown = expanded ? docs : docs.slice(start, start + COLLAPSED)

  return (
    <section aria-labelledby="chapters-title">
      <div className="mb-2 flex items-baseline justify-between">
        <h3 id="chapters-title" className="text-[0.95rem] font-semibold">
          {t.title}
        </h3>
        {docs.length > COLLAPSED && (
          <Button variant="link" size="sm" className="h-auto p-0 text-[0.85rem]" onClick={() => setExpanded((e) => !e)}>
            {expanded ? t.showFewer : t.showAll(docs.length)}
          </Button>
        )}
      </div>
      {docs.length === 0 && <p className="py-2 text-[0.88rem] text-muted-foreground">{t.empty}</p>}
      {!expanded && start > 0 && <p className="px-2 py-1.5 text-[0.82rem] text-faint">{t.above(start)}</p>}
      <ol className="divide-y divide-border/60">
        {shown.map((d) => {
          const pct = percent(d.progress)
          const done = pct >= 100
          const isCurrent = d.idx === current && running
          const title = chapterTitle(book, d.idx)
          return (
            <li
              key={d.idx}
              className={cn(
                'grid grid-cols-[2.25rem_minmax(0,1fr)_8rem_3rem] items-center gap-3 px-2 py-2 text-[0.9rem] transition-colors',
                isCurrent && 'rounded-md bg-tint',
              )}
              aria-current={isCurrent ? 'step' : undefined}
            >
              <span className="text-right text-faint tabular">{d.idx + 1}</span>
              <span className={cn('truncate', done ? 'text-muted-foreground' : 'text-foreground/90')} title={title}>
                {title}
                {d.progress.failed > 0 && <span className="ml-2 text-[0.8rem] text-warn">{t.failed(d.progress.failed)}</span>}
              </span>
              <div role="progressbar" aria-label={title} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor(pct)}>
                <Bar value={pct} active={isCurrent} tone={done ? 'muted' : 'primary'} />
              </div>
              <span className="text-right text-[0.82rem] text-muted-foreground tabular">{done ? '100%' : `${Math.floor(pct)}%`}</span>
            </li>
          )
        })}
      </ol>
      {!expanded && start + COLLAPSED < docs.length && <p className="px-2 py-1.5 text-[0.82rem] text-faint">{t.below(docs.length - start - COLLAPSED)}</p>}
    </section>
  )
}
