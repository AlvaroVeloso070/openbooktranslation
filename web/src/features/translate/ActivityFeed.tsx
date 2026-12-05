/** The right column of the Translate screen: quality, failed paragraphs with Retry, and the activity feed. */
import { Loader2, RotateCcw } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { Link } from 'react-router'
import { bookPath } from '@/app/routes'
import { Button } from '@/components/ui/button'
import type { CheckName, ProjectOut } from '@/lib/api/types'
import type { StageName, StageState } from '@/lib/jobStream'
import { CHECK_LABELS, stageText } from '@/lib/quality'
import { cn } from '@/lib/utils'
import { describeActivity, type ActivityItem } from './activity'
import { chapterTitle, type FailedGroup } from './runView'

function time(at: number) {
  return new Date(at).toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
}

function Heading({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <h3 id={id} className="mb-2 text-[0.95rem] font-semibold">
      {children}
    </h3>
  )
}

/** Quality stages as they run, and the book's findings. */
export function QualitySummary({ book, stages, revised }: { book: ProjectOut; stages: Partial<Record<StageName, StageState>>; revised: number }) {
  const lines = (['analyze', 'review'] as const).flatMap((name) => {
    const s = stages[name]
    return s ? [{ name, text: stageText(name, s.status, s.data, revised), running: s.status === 'running' }] : []
  })
  const findings = book.findings
  const checks = Object.entries(findings.by_check).filter(([, n]) => n > 0) as [CheckName, number][]
  if (lines.length === 0 && findings.total === 0) return null
  return (
    <section aria-labelledby="quality-title">
      <Heading id="quality-title">Quality</Heading>
      <div className="space-y-1.5 text-[0.88rem]">
        {lines.map((l) => (
          <p key={l.name} role="status" className="flex items-center gap-2 text-foreground/80">
            {l.running && <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" />}
            {l.text}
          </p>
        ))}
        {findings.total > 0 && (
          <p className="text-foreground/80">
            {findings.total === 1 ? '1 finding' : `${findings.total.toLocaleString('en')} findings`} to look at
            {checks.length > 0 && `: ${checks.map(([check, n]) => `${CHECK_LABELS[check] ?? check} ${n}`).join(', ')}`}.{' '}
            <Link to={bookPath(book.slug, 'review')} className="text-primary underline-offset-4 hover:underline">
              Review them
            </Link>
          </p>
        )}
      </div>
    </section>
  )
}

/** Failed paragraphs, grouped by chapter and error, each group with Retry. */
export function FailedList({
  book,
  failures,
  retrying,
  busy,
  onRetry,
}: {
  book: ProjectOut
  failures: FailedGroup[]
  retrying: string | null
  busy: boolean
  onRetry: (group: FailedGroup) => void
}) {
  if (failures.length === 0) return null
  return (
    <section aria-labelledby="failed-title">
      <Heading id="failed-title">Could not translate</Heading>
      {busy && <p className="mb-2 text-[0.82rem] text-muted-foreground">Retry is available when the translation is not running.</p>}
      <ul className="divide-y divide-border/60">
        {failures.map((g) => (
          <li key={g.key} className="flex items-start gap-3 py-2">
            <div className="min-w-0 flex-1 text-[0.85rem]">
              <p className="truncate text-foreground/85">
                {chapterTitle(book, g.doc)}, {g.blockIds.length === 1 ? '1 paragraph' : `${g.blockIds.length} paragraphs`}
              </p>
              <p className="text-muted-foreground">{g.error}</p>
            </div>
            <Button
              size="xs"
              variant="outline"
              disabled={busy || retrying !== null}
              onClick={() => onRetry(g)}
              aria-label={`Retry ${chapterTitle(book, g.doc)}, ${g.blockIds.length === 1 ? '1 paragraph' : `${g.blockIds.length} paragraphs`}`}
            >
              {retrying === g.key ? <Loader2 className="animate-spin" /> : <RotateCcw />} Retry
            </Button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function ActivityFeed({ book, items }: { book: ProjectOut; items: ActivityItem[] }) {
  return (
    <section aria-labelledby="activity-title">
      <Heading id="activity-title">Activity</Heading>
      {items.length === 0 ? (
        <p className="py-2 text-[0.88rem] text-muted-foreground">Each chunk shows up here as the engine finishes it.</p>
      ) : (
        <ol
          aria-labelledby="activity-title"
          className="relative max-h-[30rem] space-y-0.5 overflow-hidden [mask-image:linear-gradient(to_bottom,black_80%,transparent)]"
        >
          <AnimatePresence initial={false} mode="popLayout">
            {items.slice(0, 24).map((item) => {
              const d = describeActivity(item, (idx) => chapterTitle(book, idx))
              return (
                <motion.li
                  key={item.id}
                  layout
                  initial={{ opacity: 0, y: -8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ type: 'spring', stiffness: 400, damping: 36 }}
                  className="grid grid-cols-[4.25rem_minmax(0,1fr)] gap-2 py-1 text-[0.85rem]"
                >
                  <span className="text-faint tabular">{time(item.at)}</span>
                  <span
                    className={cn(
                      'truncate',
                      d.tone === 'warn' && 'text-warn',
                      d.tone === 'ok' && 'text-ok',
                      d.tone === 'muted' && 'text-muted-foreground',
                      !d.tone && 'text-foreground/80',
                    )}
                    title={d.text}
                  >
                    {d.text}
                  </span>
                </motion.li>
              )
            })}
          </AnimatePresence>
        </ol>
      )}
    </section>
  )
}
