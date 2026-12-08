/** The Review screen's chapter list: how far the translation is, and where the issues are. */
import { Check } from 'lucide-react'
import { motion } from 'motion/react'
import { useT } from '@/i18n'
import type { ProjectOut } from '@/lib/api/types'
import { chapterIssues, type IssueIndex } from '@/lib/reviewFilter'
import { cn } from '@/lib/utils'

export function ChapterRail({
  book,
  issues,
  active,
  shown,
  onPick,
}: {
  book: ProjectOut
  issues: IssueIndex | null
  active: number
  /** The chapters the list shows; the others (left empty by a filter or a search) are dimmed. */
  shown: ReadonlySet<number>
  onPick: (idx: number) => void
}) {
  const t = useT().review
  const translated = book.progress.done + book.progress.edited
  const total = book.progress.total
  return (
    <nav aria-label={t.rail.label} className="flex w-60 shrink-0 flex-col border-r border-border/70">
      <div className="px-4 pb-3 pt-4">
        <p className="text-[0.8rem] text-faint">
          <span className="text-muted-foreground tabular">{translated}</span>
          {t.rail.of}
          <span className="tabular">{total}</span>
          {t.rail.translated}
        </p>
        <div className="mt-2 h-[3px] overflow-hidden rounded-full bg-foreground/[0.07]">
          <motion.div className="h-full rounded-full bg-primary/70" initial={false} animate={{ width: `${total ? (translated / total) * 100 : 0}%` }} />
        </div>
      </div>
      <div className="flex-1 space-y-px overflow-y-auto px-2 pb-4">
        {book.documents
          .filter((d) => d.blocks > 0)
          .map((d) => {
            const count = chapterIssues(d, issues)
            const fallback = d.title ?? t.chapter(d.idx + 1)
            const [num, ...rest] = fallback.split('. ')
            const title = rest.length ? rest.join('. ') : fallback
            const off = !shown.has(d.idx)
            const current = active === d.idx && !off
            return (
              <button
                key={d.idx}
                type="button"
                // Not `disabled`: the chapter stays in the tab order, for its counts.
                onClick={() => !off && onPick(d.idx)}
                aria-disabled={off || undefined}
                title={off ? t.rail.notShown : undefined}
                aria-current={current ? 'location' : undefined}
                className={cn(
                  'relative flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left text-[0.88rem] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  off ? 'cursor-default text-faint opacity-60' : current ? 'text-foreground' : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {current && (
                  <motion.span
                    layoutId="review-chapter"
                    className="absolute inset-0 rounded-md bg-foreground/[0.06]"
                    transition={{ type: 'spring', stiffness: 500, damping: 40 }}
                  />
                )}
                {rest.length > 0 && <span className="relative w-7 shrink-0 font-book text-faint">{num}</span>}
                <span className="relative min-w-0 flex-1 leading-snug">
                  {title}
                  {off && <span className="sr-only">. {t.rail.notShown}</span>}
                </span>
                <span className="relative mt-px shrink-0">
                  {count > 0 ? (
                    <span className="inline-flex items-center gap-1 text-[0.78rem] text-warn tabular">
                      <span className="size-1.5 rounded-full bg-warn" />
                      {count}
                      <span className="sr-only">{t.rail.needAttention}</span>
                    </span>
                  ) : (
                    <>
                      <Check className="size-3.5 text-faint/70" />
                      <span className="sr-only">{t.rail.nothingToFix}</span>
                    </>
                  )}
                </span>
              </button>
            )
          })}
      </div>
    </nav>
  )
}
