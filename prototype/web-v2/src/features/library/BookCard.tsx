import { Check } from 'lucide-react'
import { motion } from 'motion/react'
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import type { ProjectOut } from '@/api/types'
import { CoverArt } from '@/components/CoverArt'
import { Bar } from '@/components/Motion'
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuSeparator, ContextMenuTrigger } from '@/components/ui/context-menu'
import { BOOK_FORMAT_LABEL, formatRelative, langCode } from '@/lib/format'
import { bookStatus, percent, percentLabel, STATUS_LABEL } from '@/lib/progress'
import { cn } from '@/lib/utils'
import { useLibrary } from '@/stores/library'

function useBookStatus(p: ProjectOut) {
  const run = useLibrary((s) => s.runs[p.slug])
  const job = run
    ? { ...p.latest_job!, status: run.status === 'running' ? 'running' : run.status === 'paused' ? 'paused' : p.latest_job!.status }
    : p.latest_job
  return bookStatus(p.progress, job)
}

function BookMenu({ p, children }: { p: ProjectOut; children: ReactNode }) {
  const navigate = useNavigate()
  const remove = () => {
    const snapshot = useLibrary.getState().projects
    useLibrary.getState().remove(p.slug)
    toast(`Removed “${p.title}”`, {
      description: 'Its translation and exports were deleted.',
      action: { label: 'Undo', onClick: () => useLibrary.setState({ projects: snapshot }) },
    })
  }
  return (
    <ContextMenu>
      <ContextMenuTrigger asChild>{children}</ContextMenuTrigger>
      <ContextMenuContent className="w-48">
        <ContextMenuItem onSelect={() => navigate(`/books/${p.slug}`)}>Open</ContextMenuItem>
        <ContextMenuItem onSelect={() => navigate(`/books/${p.slug}/preview`)}>Preview</ContextMenuItem>
        <ContextMenuItem onSelect={() => navigate(`/books/${p.slug}/export`)}>Export…</ContextMenuItem>
        <ContextMenuSeparator />
        <ContextMenuItem variant="destructive" onSelect={remove}>
          Remove from library
        </ContextMenuItem>
      </ContextMenuContent>
    </ContextMenu>
  )
}

function StatusLine({ p }: { p: ProjectOut }) {
  const status = useBookStatus(p)
  return (
    <div className="mt-1.5 flex items-center justify-between gap-2 text-[0.8rem]">
      <span className="text-faint">
        {langCode(p.source_language)} → {langCode(p.target_language)}
      </span>
      <span
        className={cn(
          'flex items-center gap-1.5 tabular',
          status === 'translating' && 'text-primary',
          status === 'attention' && 'text-warn',
          status === 'done' && 'text-ok',
          (status === 'new' || status === 'paused') && 'text-muted-foreground',
        )}
      >
        {status === 'translating' && <span className="size-1.5 animate-pulse rounded-full bg-primary" />}
        {status === 'new' ? STATUS_LABEL.new : status === 'attention' ? `${p.progress.failed} failed` : percentLabel(p.progress)}
      </span>
    </div>
  )
}

export function BookCard({ p, index }: { p: ProjectOut; index: number }) {
  const status = useBookStatus(p)
  const pct = percent(p.progress)
  return (
    <BookMenu p={p}>
      <motion.div
        layout
        initial={{ opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0, transition: { delay: Math.min(index, 12) * 0.035, duration: 0.45, ease: [0.22, 1, 0.36, 1] } }}
        exit={{ opacity: 0, scale: 0.96, transition: { duration: 0.15 } }}
        transition={{ type: 'spring', stiffness: 300, damping: 32 }}
      >
        <Link to={`/books/${p.slug}`} className="group block rounded-lg outline-none" aria-label={`${p.title}, ${STATUS_LABEL[status]}`}>
          <div className="relative transition-transform duration-300 ease-out group-hover:-translate-y-1 group-focus-visible:-translate-y-1">
            <CoverArt
              slug={p.slug}
              title={p.title}
              author={p.authors[0]}
              url={p.cover_url}
              layoutId={`cover-${p.slug}`}
              className="w-full transition-shadow duration-300 group-hover:[box-shadow:var(--shadow-lift)] group-focus-visible:ring-2 group-focus-visible:ring-ring"
            />
            {pct > 0 && pct < 100 && (
              <div className="absolute inset-x-2 bottom-2 rounded-full bg-black/35 p-[2px] backdrop-blur-sm">
                <Bar value={pct} active={status === 'translating'} className="h-[3px] bg-white/15" />
              </div>
            )}
            {status === 'done' && (
              <span className="absolute right-1.5 top-1.5 grid size-5 place-items-center rounded-full bg-black/40 text-white/90 backdrop-blur-sm">
                <Check className="size-3" strokeWidth={2.5} />
              </span>
            )}
          </div>
          <div className="mt-3 px-0.5">
            <p className="line-clamp-2 font-book text-[0.98rem] leading-snug text-foreground/90">{p.title}</p>
            <p className="mt-0.5 truncate text-[0.85rem] text-muted-foreground">{p.authors.join(', ')}</p>
            <StatusLine p={p} />
          </div>
        </Link>
      </motion.div>
    </BookMenu>
  )
}

export function BookRow({ p, index }: { p: ProjectOut; index: number }) {
  const status = useBookStatus(p)
  const pct = percent(p.progress)
  return (
    <BookMenu p={p}>
      <motion.div
        layout
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0, transition: { delay: Math.min(index, 14) * 0.02 } }}
        exit={{ opacity: 0 }}
        transition={{ type: 'spring', stiffness: 400, damping: 36 }}
      >
        <Link
          to={`/books/${p.slug}`}
          className="grid grid-cols-[2.25rem_minmax(0,2.4fr)_minmax(0,1fr)_5.5rem_minmax(7rem,1.2fr)_6.5rem] items-center gap-4 rounded-lg px-3 py-2 outline-none transition-colors hover:bg-foreground/[0.035] focus-visible:bg-foreground/[0.05]"
        >
          <CoverArt
            slug={p.slug}
            title={p.title}
            author={p.authors[0]}
            url={p.cover_url}
            layoutId={`cover-${p.slug}`}
            className="w-9 rounded-[2px_3px_3px_2px]"
          />
          <div className="min-w-0">
            <p className="truncate font-book text-[0.98rem] text-foreground/90">{p.title}</p>
            <p className="truncate text-[0.85rem] text-muted-foreground">{p.authors.join(', ')}</p>
          </div>
          <span className="truncate text-[0.85rem] text-muted-foreground">
            {langCode(p.source_language)} → {langCode(p.target_language)}
          </span>
          <span className="text-[0.85rem] text-faint">{BOOK_FORMAT_LABEL[p.source_format]}</span>
          <div className="flex items-center gap-3">
            <Bar value={pct} active={status === 'translating'} tone={status === 'done' ? 'ok' : 'primary'} className="flex-1" />
            <span className="w-10 text-right text-[0.85rem] text-muted-foreground tabular">{percentLabel(p.progress)}</span>
          </div>
          <span className="text-right text-[0.85rem] text-faint">{formatRelative(p.updated_at)}</span>
        </Link>
      </motion.div>
    </BookMenu>
  )
}
