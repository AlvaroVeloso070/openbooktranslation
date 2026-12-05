import { AnimatePresence, motion } from 'motion/react'
import type { ProjectOut } from '@/api/types'
import { cn } from '@/lib/utils'
import type { FeedItem, Run } from '@/stores/library'

function time(at: number) {
  return new Date(at).toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
}

function describe(item: FeedItem, p: ProjectOut): { text: string; tone?: 'warn' | 'ok' | 'muted' } {
  const chapter = item.doc !== undefined ? p.documents[item.doc]?.title : ''
  switch (item.kind) {
    case 'chunk':
      return { text: `${chapter}: ${item.blocks} ${item.blocks === 1 ? 'paragraph' : 'paragraphs'}` }
    case 'failed':
      return { text: `${chapter}: ${item.blocks} ${item.blocks === 1 ? 'paragraph' : 'paragraphs'} failed. ${item.error}.`, tone: 'warn' }
    case 'started':
      return { text: 'Translation started', tone: 'muted' }
    case 'paused':
      return { text: 'Paused', tone: 'muted' }
    case 'rate_limit':
      return { text: 'Rate limit reached, waiting', tone: 'warn' }
    case 'resumed':
      return { text: 'Resumed', tone: 'muted' }
    case 'completed':
      return { text: 'Translation finished', tone: 'ok' }
    case 'cancelled':
      return { text: 'Stopped. Finished paragraphs are kept.', tone: 'muted' }
  }
}

export function ActivityFeed({ p, run }: { p: ProjectOut; run: Run | undefined }) {
  const items = run?.feed ?? []
  return (
    <section aria-labelledby="activity-title" className="lg:sticky lg:top-4 lg:self-start">
      <h3 id="activity-title" className="mb-2 text-[0.95rem] font-semibold">
        Activity
      </h3>
      {items.length === 0 ? (
        <p className="py-2 text-[0.88rem] text-muted-foreground">Each chunk shows up here as the engine finishes it.</p>
      ) : (
        <ol className="relative max-h-[30rem] space-y-0.5 overflow-hidden [mask-image:linear-gradient(to_bottom,black_80%,transparent)]" aria-live="polite">
          <AnimatePresence initial={false} mode="popLayout">
            {items.slice(0, 24).map((item) => {
              const d = describe(item, p)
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
