/**
 * The reader: the original, the translation (an export) or both side by side, in the theme's
 * page colours, with the chapter, the page and the progress in the footer.
 *
 * - EPUB files open in foliate's paginator (`useReader`), on one page or two pages as an open book.
 * - Side by side is built from the blocks (`ParallelView`), chapter by chapter.
 * - Text and Markdown files show as plain text (`TextView`).
 *
 * Changing the layout keeps the place: each view hands the next a {@link ReaderPlace} (the chapter
 * file and how far into it).
 */
import { BookOpen, ChevronLeft, Expand, FileText, List, Loader2, Minimize, RectangleVertical } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { bookPath } from '@/app/routes'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { sourceUrl } from '@/lib/api/client'
import type { ExportFileOut, ProjectOut } from '@/lib/api/types'
import type { TocEntry } from '@/lib/foliate'
import { BOOK_FORMAT_LABEL, formatDateTime, langName } from '@/lib/format'
import { chapterAt, formatMinutes, type ReaderPlace } from '@/lib/readerLocation'
import { READER_COLORS, useResolvedTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { useReaderPrefs, type ReaderPrefs } from '@/stores/reader'
import { fileKind, parallelChapters } from './files'
import type { ReaderLook } from './look'
import { ParallelView, type ParallelHandle, type ParallelPosition } from './ParallelView'
import { LookPopover, PageSpread, PageZone, ProgressScrubber } from './parts'
import { TextView, type TextHandle } from './TextView'
import { useReader } from './useReader'

export type Version = 'original' | 'translation' | 'parallel'

type Shown = { kind: 'epub' | 'text'; url: string; label: string } | { kind: 'parallel' } | { kind: 'no-export' } | { kind: 'unreadable-original' }

interface Props {
  book: ProjectOut
  /** The exports the reader can show, newest first. */
  exports: ExportFileOut[]
  /** The export shown as the translation (null: none yet). */
  current: ExportFileOut | null
  /** Show another export (keeps the place). */
  onChooseExport: (name: string) => void
  /** Build an export now (there is none yet). */
  onBuild: () => void
  building: boolean
  initialVersion: Version
}

export function Reader({ book, exports, current, onChooseExport, onBuild, building, initialVersion }: Props) {
  const theme = useResolvedTheme()
  const colors = READER_COLORS[theme]
  const prefs = useReaderPrefs()
  const setPrefs = useReaderPrefs((s) => s.set)
  const look = useMemo<ReaderLook>(
    () => ({
      fontSize: prefs.fontSize,
      typeface: prefs.typeface,
      lineHeight: prefs.lineHeight,
      margin: prefs.margin,
      spread: prefs.spread,
      colors,
      scheme: theme,
    }),
    [prefs.fontSize, prefs.typeface, prefs.lineHeight, prefs.margin, prefs.spread, colors, theme],
  )

  const [version, setVersion] = useState<Version>(initialVersion)
  // Where the next view opens: the place the previous one showed.
  const [start, setStart] = useState<ReaderPlace | null>(null)
  const [tocOpen, setTocOpen] = useState(false)
  const [scrub, setScrub] = useState<number | null>(null)
  const [chromeVisible, setChromeVisible] = useState(true)
  const [fullscreen, setFullscreen] = useState(false)
  const overChrome = useRef(false)
  const stage = useRef<HTMLDivElement>(null)

  const hasChapters = parallelChapters(book.documents).length > 0
  const shown = useMemo<Shown>(() => {
    if (version === 'parallel') return { kind: 'parallel' }
    if (version === 'original') {
      const kind = fileKind(`.${book.source_format}`)
      return kind ? { kind, url: sourceUrl(book.slug), label: 'Original book' } : { kind: 'unreadable-original' }
    }
    if (!current) return { kind: 'no-export' }
    return { kind: fileKind(current.name) ?? 'text', url: current.url, label: 'Translated book' }
  }, [version, book.source_format, book.slug, current])

  const epub = shown.kind === 'epub'
  const reader = useReader(epub ? shown.url : null, look, start)
  const pos = epub ? reader.position : null

  const parallelRef = useRef<ParallelHandle>(null)
  const [ppos, setPpos] = useState<ParallelPosition | null>(null)
  const [ptoc, setPtoc] = useState<TocEntry[]>([])
  const onParallelPosition = useCallback((p: ParallelPosition) => setPpos(p), [])
  const onParallelToc = useCallback((t: TocEntry[]) => setPtoc(t), [])

  const textRef = useRef<TextHandle>(null)
  const [textFraction, setTextFraction] = useState<number | null>(null)

  /** The place shown now, whatever the layout. */
  const currentPlace = (): ReaderPlace | null => {
    if (shown.kind === 'parallel') return parallelRef.current?.place() ?? null
    if (shown.kind === 'epub') return reader.place()
    if (shown.kind === 'text') return { href: null, within: 0, fraction: textRef.current?.fraction() ?? 0 }
    return null
  }

  const switchVersion = (v: Version) => {
    if (v === version) return
    setStart(currentPlace())
    setScrub(null)
    setVersion(v)
  }

  const chooseExport = (name: string) => {
    if (name === current?.name) return
    setStart(currentPlace())
    onChooseExport(name)
  }

  const parallel = shown.kind === 'parallel'
  const text = shown.kind === 'text'
  const goLeft = () => (parallel ? parallelRef.current?.page(-1) : text ? textRef.current?.page(-1) : reader.goLeft())
  const goRight = () => (parallel ? parallelRef.current?.page(1) : text ? textRef.current?.page(1) : reader.goRight())
  const toc = parallel ? ptoc : epub ? reader.toc : []
  const chapterLabel = parallel ? (ptoc[ppos?.chapter ?? 0]?.label ?? '') : (pos?.chapter ?? '')
  const percentRead = parallel ? (ppos ? ppos.fraction * 100 : null) : epub ? (pos?.percent ?? null) : text && textFraction !== null ? textFraction * 100 : null
  const minutesLeft = parallel ? (ppos?.minutesLeftInChapter ?? null) : (pos?.minutesLeftInChapter ?? null)
  const readable = epub || parallel || text

  // Keyboard: arrows and Page Up/Down turn pages, T opens the contents, F hides the chrome.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const target = e.target instanceof Element ? e.target : null
      // Typing is never a shortcut; menus and dialogs keep their keys (T still closes the contents).
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
      const inPopup = !!target?.closest('[role="dialog"], [role="menu"]')
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
      if (key === 't') {
        if (inPopup && !tocOpen) return
        if (toc.length || tocOpen) setTocOpen((o) => !o)
      } else if (key === 'f') {
        if (inPopup) return
        setChromeVisible((v) => !v)
      } else {
        // Radios and sliders move with the arrows; buttons take the space bar.
        if (inPopup || target?.closest('[role="radio"], [role="slider"]') || (key === ' ' && target?.closest('button, a'))) return
        const scrolls = parallel || text
        if (key === 'ArrowLeft' || key === 'PageUp' || (scrolls && key === 'ArrowUp')) goLeft()
        else if (key === 'ArrowRight' || key === 'PageDown' || key === ' ' || (scrolls && key === 'ArrowDown')) goRight()
        else return
      }
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // Tuck the toolbar and footer away after a few idle seconds; any movement brings them back.
  useEffect(() => {
    let timer = window.setTimeout(() => !overChrome.current && setChromeVisible(false), 3500)
    const wake = () => {
      setChromeVisible(true)
      window.clearTimeout(timer)
      timer = window.setTimeout(() => !overChrome.current && setChromeVisible(false), 3500)
    }
    window.addEventListener('mousemove', wake)
    return () => {
      window.removeEventListener('mousemove', wake)
      window.clearTimeout(timer)
    }
  }, [])

  useEffect(() => {
    const onChange = () => setFullscreen(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  const shownFraction = scrub ?? (percentRead !== null ? percentRead / 100 : 0)
  const chromeMotion = { animate: { opacity: chromeVisible ? 1 : 0 }, transition: { duration: 0.35 } }
  const chromeEvents = {
    onMouseEnter: () => (overChrome.current = true),
    onMouseLeave: () => (overChrome.current = false),
    onFocus: () => setChromeVisible(true),
  }

  return (
    <div className="relative flex h-full flex-col overflow-hidden" style={{ background: colors.bg }} data-version={version}>
      <motion.header
        {...chromeMotion}
        {...chromeEvents}
        className="relative z-20 grid h-12 shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-3 px-4"
        style={{ pointerEvents: chromeVisible ? 'auto' : 'none' }}
      >
        <Link to={bookPath(book.slug)} className="flex min-w-0 items-center gap-1 text-[0.92rem] text-muted-foreground transition-colors hover:text-foreground">
          <ChevronLeft className="size-4 shrink-0" />
          <h1 className="truncate font-book font-normal">{book.title}</h1>
        </Link>
        <Segmented
          aria-label="Version"
          value={version}
          onValueChange={switchVersion}
          items={[
            {
              value: 'original',
              label: (
                <>
                  Original <span className="text-faint">{langName(book.source_language)}</span>
                </>
              ),
            },
            {
              value: 'translation',
              label: (
                <>
                  Translation <span className="text-faint">{langName(book.target_language)}</span>
                </>
              ),
            },
            ...(hasChapters ? [{ value: 'parallel' as const, label: 'Side by side' }] : []),
          ]}
        />
        <div className="flex items-center justify-end gap-1">
          <AnimatePresence initial={false}>
            {epub && (
              <motion.div key="pages" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="mr-1">
                <Segmented
                  aria-label="Pages"
                  value={prefs.spread}
                  onValueChange={(spread: ReaderPrefs['spread']) => setPrefs({ spread })}
                  items={[
                    { value: 'single', label: <RectangleVertical />, ariaLabel: 'One page' },
                    { value: 'double', label: <BookOpen />, ariaLabel: 'Two pages' },
                  ]}
                />
              </motion.div>
            )}
          </AnimatePresence>
          {version === 'translation' && exports.length > 0 && <ExportPicker exports={exports} current={current} onChoose={chooseExport} />}
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-sm" onClick={() => setTocOpen(true)} aria-label="Contents" disabled={!toc.length}>
                <List />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Contents (T)</TooltipContent>
          </Tooltip>
          <LookPopover prefs={prefs} onChange={setPrefs} />
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={fullscreen ? 'Exit full screen' : 'Full screen'}
                onClick={() => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())}
              >
                {fullscreen ? <Minimize /> : <Expand />}
              </Button>
            </TooltipTrigger>
            <TooltipContent>{fullscreen ? 'Exit full screen' : 'Full screen (F hides the bars)'}</TooltipContent>
          </Tooltip>
        </div>
      </motion.header>

      <div ref={stage} className="relative min-h-0 flex-1">
        <AnimatePresence>
          {epub && prefs.spread === 'double' && reader.state !== 'error' && <PageSpread key="spread" stage={stage} look={look} />}
        </AnimatePresence>
        {shown.kind === 'parallel' ? (
          <ParallelView
            ref={parallelRef}
            slug={book.slug}
            documents={book.documents}
            from={book.source_language}
            to={book.target_language}
            look={look}
            start={start}
            onPosition={onParallelPosition}
            onToc={onParallelToc}
          />
        ) : shown.kind === 'text' ? (
          <TextView key={shown.url} ref={textRef} url={shown.url} label={shown.label} look={look} start={start?.fraction ?? 0} onFraction={setTextFraction} />
        ) : shown.kind === 'epub' ? (
          <motion.div
            key={shown.url}
            ref={reader.hostRef}
            role="region"
            aria-label={shown.label}
            aria-busy={reader.state === 'loading'}
            className="absolute inset-0"
            initial={{ opacity: 0 }}
            animate={{ opacity: reader.state === 'ready' ? 1 : 0 }}
            transition={{ duration: 0.35, ease: 'easeOut' }}
          />
        ) : shown.kind === 'no-export' ? (
          <Empty title="There is no export to read yet">
            <p>Build one to read the translated book here, or read the original and the translation side by side.</p>
            <div className="mt-5 flex justify-center gap-2">
              <Button variant="outline" asChild>
                <Link to={bookPath(book.slug, 'export')}>Export options</Link>
              </Button>
              <Button onClick={onBuild} disabled={building}>
                {building && <Loader2 className="animate-spin" />}
                Build an export
              </Button>
            </div>
          </Empty>
        ) : (
          <Empty title={`The original ${BOOK_FORMAT_LABEL[book.source_format]} file cannot be shown here`}>
            <p>
              <a href={sourceUrl(book.slug)} download={book.original_filename} className="text-primary underline-offset-4 hover:underline">
                Download it
              </a>
              , or read the translation.
            </p>
          </Empty>
        )}
        <AnimatePresence>
          {epub && reader.state === 'loading' && (
            <motion.p
              initial={{ opacity: 0 }}
              animate={{ opacity: 1, transition: { delay: 0.3 } }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 grid place-items-center text-muted-foreground"
            >
              Opening the book…
            </motion.p>
          )}
        </AnimatePresence>
        {epub && reader.state === 'error' && (
          <p className="absolute inset-0 grid place-items-center text-destructive">This book could not be opened: {reader.error}</p>
        )}
        {epub && (
          <>
            <PageZone side="left" onClick={goLeft} />
            <PageZone side="right" onClick={goRight} />
          </>
        )}
      </div>

      <motion.footer
        {...chromeMotion}
        {...chromeEvents}
        className={cn('relative z-20 shrink-0 px-8 pt-2 pb-4', !readable && 'invisible')}
        style={{ pointerEvents: chromeVisible ? 'auto' : 'none' }}
      >
        <div className="mb-2 flex items-baseline justify-between gap-6 text-[0.85rem]">
          <span className="truncate font-book text-foreground/75" data-testid="reader-chapter">
            {scrub !== null ? chapterAt(toc, scrub) : chapterLabel}
          </span>
          {parallel ? (
            <span className="shrink-0 text-foreground/75 tabular" data-testid="reader-page">
              {ppos ? (
                <>
                  Paragraph {ppos.paragraph} <span className="text-muted-foreground">of {ppos.paragraphs}</span>
                </>
              ) : (
                '—'
              )}
            </span>
          ) : epub ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="shrink-0 text-foreground/75 tabular" data-testid="reader-page">
                  {pos?.page ? (
                    <>
                      Page {pos.page} <span className="text-muted-foreground">of {pos.pageTotal}</span>
                    </>
                  ) : (
                    '—'
                  )}
                </span>
              </TooltipTrigger>
              <TooltipContent>
                {pos?.pageSource === 'page-list'
                  ? 'Page numbers from the book’s page list, the same on every device.'
                  : 'Approximate pages: this book has no page list.'}
              </TooltipContent>
            </Tooltip>
          ) : null}
        </div>
        <ProgressScrubber
          value={shownFraction}
          toc={toc}
          onScrub={setScrub}
          onCommit={(f) => {
            setScrub(null)
            if (parallel) parallelRef.current?.goToFraction(f)
            else if (text) textRef.current?.goToFraction(f)
            else reader.goToFraction(f)
          }}
        />
        <div className="mt-2 flex justify-between text-[0.8rem] text-muted-foreground">
          <span>{formatMinutes(minutesLeft, 'chapter') ?? ''}</span>
          <span className="tabular">{scrub !== null ? `${Math.round(scrub * 100)}%` : percentRead !== null ? `${Math.round(percentRead)}% read` : ''}</span>
        </div>
      </motion.footer>

      <Sheet open={tocOpen} onOpenChange={setTocOpen}>
        <SheetContent side="left" className="w-80 gap-0">
          <SheetHeader className="border-b border-border">
            <SheetTitle className="font-book text-lg font-normal">{(epub && reader.title) || book.title}</SheetTitle>
            <SheetDescription>
              {toc.length} {toc.length === 1 ? 'chapter' : 'chapters'}
            </SheetDescription>
          </SheetHeader>
          <nav className="flex-1 overflow-y-auto p-2" aria-label="Contents">
            {toc.map((t, i) => {
              const here = parallel ? ppos?.chapter === i : pos?.chapter === t.label
              return (
                <button
                  key={`${t.href}-${i}`}
                  type="button"
                  aria-current={here ? 'location' : undefined}
                  onClick={() => {
                    if (parallel) parallelRef.current?.goToChapter(i)
                    else reader.goTo(t.href)
                    setTocOpen(false)
                  }}
                  className={cn(
                    'flex w-full items-baseline justify-between gap-3 rounded-md px-3 py-2 text-left text-[0.92rem] transition-colors hover:bg-foreground/[0.05]',
                    here && 'bg-tint text-foreground',
                  )}
                  style={{ paddingLeft: `${0.75 + t.depth}rem` }}
                >
                  <span className="font-book">{t.label}</span>
                  <span className="text-xs text-muted-foreground tabular">{Math.round(t.fraction * 100)}%</span>
                </button>
              )
            })}
          </nav>
        </SheetContent>
      </Sheet>
    </div>
  )
}

function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="absolute inset-0 grid place-items-center p-10 text-center">
      <div className="max-w-md text-muted-foreground">
        <p className="mb-2 font-book text-xl text-foreground/90">{title}</p>
        {children}
      </div>
    </div>
  )
}

function ExportPicker({ exports, current, onChoose }: { exports: ExportFileOut[]; current: ExportFileOut | null; onChoose: (name: string) => void }) {
  return (
    <DropdownMenu>
      <Tooltip>
        <TooltipTrigger asChild>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label="Export shown">
              <FileText />
            </Button>
          </DropdownMenuTrigger>
        </TooltipTrigger>
        <TooltipContent>{current ? `Showing ${current.name}` : 'Choose an export'}</TooltipContent>
      </Tooltip>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuLabel>Export shown</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={current?.name ?? ''} onValueChange={onChoose}>
          {exports.map((e) => (
            <DropdownMenuRadioItem key={e.name} value={e.name} className="flex-col items-start gap-0">
              <span className="truncate">{e.name}</span>
              <span className="text-xs text-muted-foreground">{formatDateTime(e.modified_at)}</span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
