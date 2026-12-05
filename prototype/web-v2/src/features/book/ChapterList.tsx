import { useState } from 'react'
import type { ProjectOut } from '@/api/types'
import { Bar } from '@/components/Motion'
import { Button } from '@/components/ui/button'
import { percent } from '@/lib/progress'
import { cn } from '@/lib/utils'
import { currentChapter, type Run } from '@/stores/library'

const COLLAPSED = 14

export function ChapterList({ p, run }: { p: ProjectOut; run: Run | undefined }) {
  const current = currentChapter(p)
  const running = run?.status === 'running'
  const [expanded, setExpanded] = useState(false)
  // Long books: show the chapters around the one being translated, not all 148.
  const start = expanded || p.documents.length <= COLLAPSED ? 0 : Math.max(0, Math.min(p.documents.length - COLLAPSED, (current < 0 ? 0 : current) - 4))
  const docs = expanded ? p.documents : p.documents.slice(start, start + COLLAPSED)

  return (
    <section aria-labelledby="chapters-title">
      <div className="mb-2 flex items-baseline justify-between">
        <h3 id="chapters-title" className="text-[0.95rem] font-semibold">
          Chapters
        </h3>
        {p.documents.length > COLLAPSED && (
          <Button variant="link" size="sm" className="h-auto p-0 text-[0.85rem]" onClick={() => setExpanded((e) => !e)}>
            {expanded ? 'Show fewer' : `Show all ${p.documents.length}`}
          </Button>
        )}
      </div>
      {!expanded && start > 0 && <p className="px-2 py-1.5 text-[0.82rem] text-faint">{start} chapters above are translated</p>}
      <ol className="divide-y divide-border/60">
        {docs.map((d) => {
          const pct = percent(d.progress)
          const isCurrent = d.idx === current && running
          return (
            <li
              key={d.idx}
              className={cn(
                'grid grid-cols-[2.25rem_minmax(0,1fr)_8rem_3rem] items-center gap-3 px-2 py-2 text-[0.9rem] transition-colors',
                isCurrent && 'rounded-md bg-tint',
              )}
            >
              <span className="text-right text-faint tabular">{d.idx + 1}</span>
              <span className={cn('truncate', pct >= 100 ? 'text-foreground/70' : 'text-foreground/90')}>
                {d.title}
                {d.progress.failed > 0 && <span className="ml-2 text-[0.8rem] text-warn">{d.progress.failed} failed</span>}
              </span>
              <Bar value={pct} active={isCurrent} tone={pct >= 100 ? 'muted' : 'primary'} />
              <span className="text-right text-[0.82rem] text-muted-foreground tabular">{pct >= 100 ? '100%' : `${Math.floor(pct)}%`}</span>
            </li>
          )
        })}
      </ol>
      {!expanded && start + COLLAPSED < p.documents.length && (
        <p className="px-2 py-1.5 text-[0.82rem] text-faint">{p.documents.length - start - COLLAPSED} more chapters below</p>
      )}
    </section>
  )
}
