import { BookOpen, Download, Languages, Library, PenLine, Search, Settings } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import type { ReactNode } from 'react'
import { Link, useLocation, useMatch } from 'react-router'
import { CoverArt } from '@/components/CoverArt'
import { Ring } from '@/components/Motion'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { percent } from '@/lib/progress'
import { engineById, modelLabel } from '@/mocks/engines'
import { useLibrary, useProject } from '@/stores/library'
import { useSettings } from '@/stores/settings'
import { useReview } from '@/stores/review'
import { filterCounts } from '@/lib/reviewFilter'
import { useUi } from '@/stores/ui'
import { DemoControls } from './DemoControls'

function NavItem({
  to,
  icon,
  children,
  active,
  trailing,
  disabled,
}: {
  to: string
  icon: ReactNode
  children: ReactNode
  active: boolean
  trailing?: ReactNode
  disabled?: boolean
}) {
  const inner = (
    <>
      {active && (
        <motion.span
          layoutId="sidebar-active"
          className="absolute inset-0 rounded-md bg-sidebar-accent"
          transition={{ type: 'spring', stiffness: 500, damping: 40 }}
        />
      )}
      <span className="relative flex size-4 items-center justify-center text-muted-foreground [&_svg]:size-4">{icon}</span>
      <span className="relative min-w-0 flex-1 truncate">{children}</span>
      {trailing && <span className="relative text-xs text-faint tabular">{trailing}</span>}
    </>
  )
  const cls = cn(
    'relative flex h-7 items-center gap-2.5 rounded-md px-2 text-[0.93rem] outline-none transition-colors',
    active ? 'text-foreground' : 'text-foreground/75 hover:text-foreground',
    disabled && 'pointer-events-none opacity-45',
  )
  if (disabled)
    return (
      <span className={cls} aria-disabled>
        {inner}
      </span>
    )
  return (
    <Link to={to} className={cls} aria-current={active ? 'page' : undefined}>
      {inner}
    </Link>
  )
}

function SectionLabel({ children }: { children: ReactNode }) {
  return <div className="mb-1 mt-5 px-2 text-[0.78rem] font-medium text-faint">{children}</div>
}

export function Sidebar() {
  const location = useLocation()
  const bookMatch = useMatch('/books/:slug/*')
  const slug = bookMatch?.params.slug
  const book = useProject(slug)
  const projects = useLibrary((s) => s.projects)
  const runs = useLibrary((s) => s.runs)
  const defaults = useSettings((s) => s.defaults)
  const health = useSettings((s) => s.health)
  const openSettings = useUi((s) => s.openSettings)

  const active = projects.filter((p) => {
    const r = runs[p.slug]
    return r && (r.status === 'running' || r.status === 'paused')
  })
  const base = slug ? `/books/${slug}` : ''
  const sub = location.pathname.slice(base.length)
  const engine = engineById(defaults.engine)
  const reviewBlocks = useReview((s) => (slug ? s.books[slug] : undefined))
  const dismissed = useReview((s) => s.dismissed)
  const attention = reviewBlocks ? filterCounts(reviewBlocks, dismissed).attention : (book?.progress.failed ?? 0)

  return (
    <aside className="relative z-10 flex w-[15.5rem] shrink-0 flex-col border-r border-sidebar-border bg-sidebar backdrop-blur-xl backdrop-saturate-150">
      <div className="flex h-12 items-center gap-2 px-4">
        <span className="font-book text-[1.05rem] tracking-[-0.01em] text-foreground/90">OpenBook</span>
        <span className="font-book text-[1.05rem] italic text-muted-foreground">Translation</span>
      </div>

      <div className="px-3">
        <button
          type="button"
          onClick={() => useUi.getState().set({ paletteOpen: true })}
          className="flex h-7 w-full items-center gap-2 rounded-md bg-foreground/[0.045] px-2 text-[0.9rem] text-muted-foreground transition-colors hover:bg-foreground/[0.07]"
        >
          <Search className="size-3.5" />
          <span className="flex-1 text-left">Search</span>
          <kbd className="font-sans text-xs text-faint">⌘K</kbd>
        </button>
      </div>

      <nav className="mt-3 flex-1 overflow-y-auto px-3 pb-3" aria-label="Main">
        <NavItem to="/" icon={<Library />} active={location.pathname === '/'} trailing={projects.length}>
          Library
        </NavItem>

        <AnimatePresence initial={false}>
          {book && (
            <motion.div
              key={book.slug}
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="overflow-hidden"
            >
              <div className="mb-1.5 mt-5 flex items-center gap-2.5 px-2">
                <CoverArt
                  slug={book.slug}
                  title={book.title}
                  author={book.authors[0]}
                  url={book.cover_url}
                  className="w-5 shrink-0 rounded-[1.5px_3px_3px_1.5px]"
                />
                <span className="truncate font-book text-[0.95rem] text-foreground/90">{book.title}</span>
              </div>
              <div className="space-y-px">
                <NavItem to={base} icon={<Languages />} active={sub === '' || sub === '/'}>
                  Translate
                </NavItem>
                <NavItem to={`${base}/review`} icon={<PenLine />} active={sub === '/review'} trailing={attention || undefined}>
                  Review
                </NavItem>
                <NavItem to={`${base}/preview`} icon={<BookOpen />} active={sub === '/preview'}>
                  Preview
                </NavItem>
                <NavItem to={`${base}/export`} icon={<Download />} active={sub === '/export'}>
                  Export
                </NavItem>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {active.length > 0 && (
          <>
            <SectionLabel>In progress</SectionLabel>
            <div className="space-y-px">
              {active.map((p) => {
                const r = runs[p.slug]
                return (
                  <Link
                    key={p.slug}
                    to={`/books/${p.slug}`}
                    className="flex h-7 items-center gap-2.5 rounded-md px-2 text-[0.9rem] text-foreground/75 transition-colors hover:bg-sidebar-accent hover:text-foreground"
                  >
                    <Ring value={percent(p.progress)} size={15} />
                    <span className="min-w-0 flex-1 truncate">{p.title}</span>
                    <span className={cn('text-xs tabular', r.status === 'paused' ? 'text-warn' : 'text-faint')}>
                      {r.status === 'paused' ? 'Paused' : `${Math.floor(percent(p.progress))}%`}
                    </span>
                  </Link>
                )
              })}
            </div>
          </>
        )}
      </nav>

      <div className="flex items-center gap-1 border-t border-sidebar-border px-3 py-2.5">
        <button
          type="button"
          onClick={() => openSettings('engines', defaults.engine)}
          className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1 text-left transition-colors hover:bg-sidebar-accent"
        >
          <span className={cn('size-1.5 shrink-0 rounded-full', health[defaults.engine] === 'ok' ? 'bg-ok' : 'bg-warn')} />
          <span className="min-w-0 truncate text-[0.85rem] text-muted-foreground">
            {engine.display_name} {modelLabel(defaults.engine, defaults.model)}
          </span>
        </button>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={() => openSettings()}
              aria-label="Settings"
              className="grid size-7 place-items-center rounded-md text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-foreground"
            >
              <Settings className="size-4 transition-transform duration-500 ease-out hover:rotate-90" />
            </button>
          </TooltipTrigger>
          <TooltipContent side="top">Settings ⌘,</TooltipContent>
        </Tooltip>
        <DemoControls />
      </div>
    </aside>
  )
}
