import { BookOpen, Download, Info, Languages, Library, MoreHorizontal, PenLine, Power, Search, Settings } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, type ReactNode } from 'react'
import { Link, useLocation, useMatch } from 'react-router'
import { CoverArt } from '@/components/CoverArt'
import { Ring } from '@/components/Motion'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { activeBooks, livePercent } from '@/features/library/libraryView'
import { requestQuit } from '@/features/system/quit'
import { useT } from '@/i18n'
import { shownAuthors, shownTitle } from '@/lib/bookTitle'
import { cn } from '@/lib/utils'
import { useLibrary, useLibraryBook } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { HEALTH_TEXT } from '@/features/settings/labels'
import { defaultEngine, useAppSettings } from '@/stores/appSettings'
import { shortEngineName, useEngines } from '@/stores/engines'
import { bookPath, BOOK_SECTIONS, type BookSection } from './routes'
import { modKey } from './shortcuts'

const SECTION_ICON: Record<BookSection, ReactNode> = {
  translate: <Languages />,
  review: <PenLine />,
  preview: <BookOpen />,
  export: <Download />,
}

function NavItem({ to, icon, children, active, trailing }: { to: string; icon: ReactNode; children: ReactNode; active: boolean; trailing?: ReactNode }) {
  return (
    <Link
      to={to}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'relative flex h-7 items-center gap-2.5 rounded-md px-2 text-[0.93rem] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
        active ? 'text-foreground' : 'text-foreground/75 hover:text-foreground',
      )}
    >
      {active && (
        <motion.span
          layoutId="sidebar-active"
          className="absolute inset-0 rounded-md bg-sidebar-accent"
          transition={{ type: 'spring', stiffness: 500, damping: 40 }}
        />
      )}
      <span className="relative flex size-4 items-center justify-center text-muted-foreground [&_svg]:size-4">{icon}</span>
      <span className="relative min-w-0 flex-1 truncate">{children}</span>
      {trailing !== undefined && <span className="relative text-xs text-faint tabular">{trailing}</span>}
    </Link>
  )
}

function SectionLabel({ children }: { children: ReactNode }) {
  return <div className="mb-1 mt-5 px-2 text-[0.78rem] font-medium text-faint">{children}</div>
}

function ServerStatus() {
  const health = useServer((s) => s.health)
  const offline = useServer((s) => s.offline)
  const openSettings = useUi((s) => s.openSettings)
  const t = useT().shell.sidebar
  // The default engine (E12 settings) and its last on-demand health check; no check runs here.
  const settings = useAppSettings((s) => s.settings)
  const presets = useAppSettings((s) => s.presets)
  const engine = settings ? defaultEngine({ settings, presets }) : null
  const engineName = useEngines((s) => (engine ? s.engines.find((e) => e.id === engine.id)?.display_name : undefined))
  const engineHealth = useEngines((s) => (engine ? s.health[engine.id]?.result : undefined))
  useEffect(() => {
    void useAppSettings.getState().load()
    void useEngines.getState().load()
  }, [])
  const showEngine = !!health && !health.engine_override && !!engineName
  const label = offline
    ? t.offline
    : health
      ? health.engine_override
        ? t.fakeEngine(health.version)
        : showEngine
          ? `${shortEngineName(engineName)}${engineHealth ? ` · ${HEALTH_TEXT[engineHealth.status].label}` : ''}`
          : t.local(health.version)
      : t.connecting
  const dot = offline
    ? 'bg-destructive'
    : showEngine && engineHealth
      ? engineHealth.status === 'ok'
        ? 'bg-ok'
        : engineHealth.status === 'error'
          ? 'bg-destructive'
          : 'bg-warn'
      : health
        ? 'bg-ok'
        : 'bg-faint'
  return (
    <button
      type="button"
      onClick={() => (showEngine && engine ? openSettings('engines', engine.id) : openSettings('about'))}
      title={showEngine && health ? t.engineTitle(engineName, !!engineHealth, health.version) : undefined}
      className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1 text-left transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring outline-none"
    >
      <span className={cn('size-1.5 shrink-0 rounded-full', dot)} />
      <span className="min-w-0 truncate text-[0.85rem] text-muted-foreground">{label}</span>
    </button>
  )
}

/** The ⋯ menu in the footer: About, and Quit (stops the local server, E14-1). */
function AppMenu() {
  const openSettings = useUi((s) => s.openSettings)
  const t = useT().shell.sidebar
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={t.more}
          className="grid size-7 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-sidebar-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          <MoreHorizontal className="size-4" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="end" className="w-52">
        <DropdownMenuItem onSelect={() => openSettings('about')}>
          <Info /> {t.about}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={requestQuit}>
          <Power /> {t.quit}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function Sidebar() {
  const location = useLocation()
  const slug = useMatch('/books/:slug/*')?.params.slug
  const book = useLibraryBook(slug)
  const books = useLibrary((s) => s.books)
  const live = useLibrary((s) => s.live)
  const details = useLibrary((s) => (slug && s.details?.slug === slug ? s.details : null))
  const openSettings = useUi((s) => s.openSettings)
  const t = useT()
  const sb = t.shell.sidebar
  const active = activeBooks(books)
  // Paragraphs to look at in Review: failed ones and those with open findings.
  const failed = (details ?? book)?.progress.failed ?? 0
  const toReview = failed + (details?.findings.blocks ?? 0)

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
          className="flex h-7 w-full items-center gap-2 rounded-md bg-foreground/[0.045] px-2 text-[0.9rem] text-muted-foreground outline-none transition-colors hover:bg-foreground/[0.07] focus-visible:ring-2 focus-visible:ring-ring"
        >
          <Search className="size-3.5" />
          <span className="flex-1 text-left">{sb.search}</span>
          <kbd className="font-sans text-xs text-faint">{modKey()}K</kbd>
        </button>
      </div>

      <nav className="mt-3 flex-1 overflow-y-auto px-3 pb-3" aria-label={sb.main}>
        <NavItem to="/" icon={<Library />} active={location.pathname === '/'} trailing={books.length || undefined}>
          {sb.library}
        </NavItem>

        <AnimatePresence initial={false}>
          {slug && (
            <motion.div
              key={slug}
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="overflow-hidden"
            >
              <div className="mb-1.5 mt-5 flex items-center gap-2.5 px-2">
                {book && (
                  <CoverArt
                    slug={book.slug}
                    title={shownTitle(book)}
                    author={shownAuthors(book)[0]}
                    url={book.cover_url}
                    className="w-5 shrink-0 rounded-[1.5px_3px_3px_1.5px]"
                  />
                )}
                <span className="truncate font-book text-[0.95rem] text-foreground/90">{book ? shownTitle(book) : ' '}</span>
              </div>
              <div className="space-y-px" role="group" aria-label={sb.thisBook}>
                {BOOK_SECTIONS.map((section) => {
                  const to = bookPath(slug, section.id)
                  return (
                    <NavItem
                      key={section.id}
                      to={to}
                      icon={SECTION_ICON[section.id]}
                      active={location.pathname === to}
                      trailing={section.id === 'review' && toReview ? toReview : undefined}
                    >
                      {t.shell.sections[section.id]}
                    </NavItem>
                  )
                })}
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {active.length > 0 && (
          <>
            <SectionLabel>{sb.inProgress}</SectionLabel>
            <div className="space-y-px">
              {active.map((b) => {
                const paused = b.latest_job?.status === 'paused'
                const pct = livePercent(b, live[b.slug])
                return (
                  <Link
                    key={b.slug}
                    to={bookPath(b.slug)}
                    className="flex h-7 items-center gap-2.5 rounded-md px-2 text-[0.9rem] text-foreground/75 outline-none transition-colors hover:bg-sidebar-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <Ring value={pct} size={15} />
                    <span className="min-w-0 flex-1 truncate">{shownTitle(b)}</span>
                    <span className={cn('text-xs tabular', paused ? 'text-warn' : 'text-faint')}>{paused ? sb.paused : `${Math.floor(pct)}%`}</span>
                  </Link>
                )
              })}
            </div>
          </>
        )}
      </nav>

      <div className="flex items-center gap-1 border-t border-sidebar-border px-3 py-2.5">
        <ServerStatus />
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={() => openSettings()}
              aria-label={sb.settings}
              className="grid size-7 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-sidebar-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Settings className="size-4 transition-transform duration-500 ease-out hover:rotate-90" />
            </button>
          </TooltipTrigger>
          <TooltipContent side="top">
            {sb.settings} {modKey()},
          </TooltipContent>
        </Tooltip>
        <AppMenu />
      </div>
    </aside>
  )
}
