import { BookOpen, ChevronLeft, ChevronRight, Expand, List, Minimize, RectangleVertical, Type } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { Link, useParams } from 'react-router'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Slider } from '@/components/ui/slider'
import { Segmented } from '@/components/Segmented'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { langName } from '@/lib/format'
import { formatMinutes } from '@/lib/readerLocation'
import { READER_COLORS, useResolvedTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { sampleFor } from '@/mocks/books'
import { useProject } from '@/stores/library'
import { useReview } from '@/stores/review'
import { useSettings, type ReaderPrefs } from '@/stores/settings'
import type { DocumentOut } from '@/api/types'
import { ParallelView, type ParallelHandle, type ParallelPosition } from './ParallelView'
import { measure, useReader, type ReaderLook, type TocEntry } from './useReader'

type Version = 'translation' | 'original' | 'parallel'

export function ReaderPage() {
  const { slug } = useParams()
  const p = useProject(slug)!
  const sample = sampleFor(p.slug)
  if (!sample) return <NoExport slug={p.slug} title={p.title} />
  return <Reader slug={p.slug} title={p.title} from={p.source_language} to={p.target_language} files={sample} documents={p.documents} />
}

function NoExport({ slug, title }: { slug: string; title: string }) {
  return (
    <div className="grid h-full place-items-center p-10 text-center">
      <div className="max-w-md">
        <p className="font-book text-xl text-foreground/90">Nothing to preview for “{title}” yet</p>
        <p className="mt-2 text-muted-foreground">
          The preview opens the latest EPUB export next to the original. In this prototype only “Fables Retold” has real files.
        </p>
        <div className="mt-5 flex justify-center gap-2">
          <Button variant="outline" asChild>
            <Link to={`/books/${slug}/export`}>Export this book</Link>
          </Button>
          <Button asChild>
            <Link to="/books/fables-retold/preview">Open Fables Retold</Link>
          </Button>
        </div>
      </div>
    </div>
  )
}

function Reader({
  slug,
  title,
  from,
  to,
  files,
  documents,
}: {
  slug: string
  title: string
  from: string | null
  to: string
  files: { original: string; translation: string }
  documents: DocumentOut[]
}) {
  const theme = useResolvedTheme()
  const [version, setVersion] = useState<Version>('translation')
  const prefs = useSettings((st) => st.reader)
  const setPref =
    <K extends keyof ReaderPrefs>(key: K) =>
    (value: ReaderPrefs[K]) =>
      useSettings.getState().patch('reader', { [key]: value })
  const blocks = useReview((st) => st.books[slug])
  const [tocOpen, setTocOpen] = useState(false)
  const [startAt, setStartAt] = useState<number | null>(null)
  const [scrub, setScrub] = useState<number | null>(null)
  const [chromeVisible, setChromeVisible] = useState(true)
  const [fullscreen, setFullscreen] = useState(false)
  const overChrome = useRef(false)
  const stage = useRef<HTMLDivElement>(null)

  const colors = READER_COLORS[theme]
  const look = useMemo<ReaderLook>(() => ({ ...prefs, colors }), [prefs, colors])
  const parallel = version === 'parallel'
  const reader = useReader(parallel ? null : version === 'translation' ? files.translation : files.original, look, startAt)
  const pos = reader.position

  // Side by side keeps its own position; the EPUB's chapter list maps one onto the other.
  const parallelRef = useRef<ParallelHandle>(null)
  const [ppos, setPpos] = useState<ParallelPosition | null>(null)
  const [ptoc, setPtoc] = useState<TocEntry[]>([])
  const [parallelStart, setParallelStart] = useState<{ chapter: number; within: number } | null>(null)
  const onParallelPosition = useCallback((p: ParallelPosition) => setPpos(p), [])
  const onParallelToc = useCallback((t: TocEntry[]) => setPtoc(t), [])

  // Keep the place when switching between the original, the translation and both.
  const switchVersion = (v: Version) => {
    if (v === version) return
    // The EPUB's chapter list stays known while side by side is shown.
    const toc = reader.toc
    if (v === 'parallel') {
      const f = reader.fraction()
      // The chapter the reader names wins: at the end of a spread the fraction can already point
      // into the next one.
      const named = toc.findIndex((t) => t.label === pos?.chapter)
      const i =
        named >= 0
          ? named
          : Math.max(
              0,
              toc.findLastIndex((t) => t.fraction <= f + 1e-6),
            )
      const end = toc[i + 1]?.fraction ?? 1
      // A spread that shows a whole chapter reports where it ends: start at the chapter's top.
      const within = toc.length ? (f - toc[i].fraction) / Math.max(1e-6, end - toc[i].fraction) : 0
      setParallelStart(toc.length ? { chapter: i, within: within < 0.95 ? Math.max(0, within) : 0 } : null)
    } else if (parallel && ppos && toc[ppos.chapter]) {
      const end = toc[ppos.chapter + 1]?.fraction ?? 1
      setStartAt(toc[ppos.chapter].fraction + ppos.withinChapter * (end - toc[ppos.chapter].fraction))
    } else if (!parallel) setStartAt(reader.fraction())
    setVersion(v)
  }

  const goLeft = () => (parallel ? parallelRef.current?.page(-1) : reader.goLeft())
  const goRight = () => (parallel ? parallelRef.current?.page(1) : reader.goRight())
  const toc = parallel ? ptoc : reader.toc
  const chapterLabel = parallel ? (ptoc[ppos?.chapter ?? 0]?.label ?? '') : (pos?.chapter ?? '')
  const percentRead = parallel ? (ppos ? ppos.fraction * 100 : null) : (pos?.percent ?? null)
  const minutesLeft = parallel ? (ppos?.minutesLeftInChapter ?? null) : (pos?.minutesLeftInChapter ?? null)

  // Keyboard: arrows and Page Up/Down turn pages, T opens the contents, F hides the chrome.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.metaKey || e.ctrlKey) return
      if (e.key === 'ArrowLeft' || e.key === 'PageUp' || (parallel && e.key === 'ArrowUp')) goLeft()
      else if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ' || (parallel && e.key === 'ArrowDown')) goRight()
      else if (e.key.toLowerCase() === 't') setTocOpen((o) => !o)
      else if (e.key.toLowerCase() === 'f') setChromeVisible((v) => !v)
      else return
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

  const chapterAt = (f: number) => [...toc].reverse().find((t) => t.fraction <= f + 1e-6)?.label ?? ''
  const shown = scrub ?? (percentRead !== null ? percentRead / 100 : 0)
  const chromeMotion = { animate: { opacity: chromeVisible ? 1 : 0 }, transition: { duration: 0.35 } }

  return (
    <div className="relative flex h-full flex-col overflow-hidden" style={{ background: colors.bg }}>
      <motion.header
        {...chromeMotion}
        onMouseEnter={() => (overChrome.current = true)}
        onMouseLeave={() => (overChrome.current = false)}
        className="relative z-20 grid h-12 shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-3 px-4"
        style={{ pointerEvents: chromeVisible ? 'auto' : 'none' }}
      >
        <Link to={`/books/${slug}`} className="flex min-w-0 items-center gap-1 text-[0.92rem] text-muted-foreground transition-colors hover:text-foreground">
          <ChevronLeft className="size-4 shrink-0" />
          <span className="truncate font-book">{title}</span>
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
                  Original <span className="text-faint">{langName(from)}</span>
                </>
              ),
            },
            {
              value: 'translation',
              label: (
                <>
                  Translation <span className="text-faint">{langName(to)}</span>
                </>
              ),
            },
            ...(blocks ? [{ value: 'parallel' as const, label: 'Side by side' }] : []),
          ]}
        />
        <div className="flex items-center justify-end gap-1">
          <AnimatePresence initial={false}>
            {!parallel && (
              <motion.div key="pages" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="mr-1">
                <Segmented
                  aria-label="Pages"
                  value={prefs.spread}
                  onValueChange={(v) => setPref('spread')(v)}
                  items={[
                    { value: 'single', label: <RectangleVertical />, ariaLabel: 'One page' },
                    { value: 'double', label: <BookOpen />, ariaLabel: 'Two pages' },
                  ]}
                />
              </motion.div>
            )}
          </AnimatePresence>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-sm" onClick={() => setTocOpen(true)} aria-label="Contents">
                <List />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Contents (T)</TooltipContent>
          </Tooltip>
          <LookPopover
            fontSize={prefs.fontSize}
            setFontSize={setPref('fontSize')}
            typeface={prefs.typeface}
            setTypeface={setPref('typeface')}
            lineHeight={prefs.lineHeight}
            setLineHeight={setPref('lineHeight')}
            margin={prefs.margin}
            setMargin={setPref('margin')}
          />
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={fullscreen ? 'Exit full screen' : 'Full screen'}
                onClick={() => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())}
              >
                {fullscreen ? <Minimize /> : <Expand />}
              </Button>
            </TooltipTrigger>
            <TooltipContent>{fullscreen ? 'Exit full screen' : 'Full screen'}</TooltipContent>
          </Tooltip>
        </div>
      </motion.header>

      <div ref={stage} className="relative min-h-0 flex-1">
        <AnimatePresence>{!parallel && prefs.spread === 'double' && <PageSpread key="spread" stage={stage} look={look} />}</AnimatePresence>
        {parallel && blocks ? (
          <ParallelView
            ref={parallelRef}
            blocks={blocks}
            documents={documents}
            from={from}
            to={to}
            look={look}
            start={parallelStart}
            onPosition={onParallelPosition}
            onToc={onParallelToc}
          />
        ) : (
          <motion.div
            key={version}
            ref={reader.hostRef}
            className="absolute inset-0"
            initial={{ opacity: 0 }}
            animate={{ opacity: reader.state === 'ready' ? 1 : 0 }}
            transition={{ duration: 0.35, ease: 'easeOut' }}
          />
        )}
        <AnimatePresence>
          {!parallel && reader.state === 'loading' && (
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
        {!parallel && reader.state === 'error' && (
          <p className="absolute inset-0 grid place-items-center text-destructive">This book could not be opened: {reader.error}</p>
        )}
        {!parallel && (
          <>
            <PageZone side="left" onClick={goLeft} />
            <PageZone side="right" onClick={goRight} />
          </>
        )}
      </div>

      <motion.footer
        {...chromeMotion}
        onMouseEnter={() => (overChrome.current = true)}
        onMouseLeave={() => (overChrome.current = false)}
        className="relative z-20 shrink-0 px-8 pb-4 pt-2"
        style={{ pointerEvents: chromeVisible ? 'auto' : 'none' }}
      >
        <div className="mb-2 flex items-baseline justify-between gap-6 text-[0.85rem]">
          <span className="truncate font-book text-foreground/75">{scrub !== null ? chapterAt(scrub) : chapterLabel}</span>
          {parallel ? (
            <span className="shrink-0 text-foreground/75 tabular">
              {ppos ? (
                <>
                  Paragraph {ppos.paragraph} <span className="text-muted-foreground">of {ppos.paragraphs}</span>
                </>
              ) : (
                '—'
              )}
            </span>
          ) : (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="shrink-0 text-foreground/75 tabular">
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
          )}
        </div>
        <ProgressScrubber
          value={shown}
          toc={toc}
          onScrub={setScrub}
          onCommit={(f) => {
            setScrub(null)
            if (parallel) parallelRef.current?.goToFraction(f)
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
            <SheetTitle className="font-book text-lg font-normal">{reader.title || title}</SheetTitle>
            <SheetDescription>{toc.length} chapters</SheetDescription>
          </SheetHeader>
          <nav className="flex-1 overflow-y-auto p-2" aria-label="Contents">
            {toc.map((t, i) => {
              const current = parallel ? ppos?.chapter === i : pos?.chapter === t.label
              return (
                <button
                  key={t.href}
                  type="button"
                  onClick={() => {
                    if (parallel) parallelRef.current?.goToChapter(i)
                    else reader.goTo(t.href)
                    setTocOpen(false)
                  }}
                  className={cn(
                    'flex w-full items-baseline justify-between gap-3 rounded-md px-3 py-2 text-left text-[0.92rem] transition-colors hover:bg-foreground/[0.05]',
                    current && 'bg-tint text-foreground',
                  )}
                  style={{ paddingLeft: `${0.75 + t.depth}rem` }}
                >
                  <span className="font-book">{t.label}</span>
                  <span className="text-xs text-faint tabular">{Math.round(t.fraction * 100)}%</span>
                </button>
              )
            })}
          </nav>
        </SheetContent>
      </Sheet>
    </div>
  )
}

/**
 * Two sheets of paper behind a two-page spread, so a chapter that ends on the left page reads as a
 * blank right page rather than as text pushed to one side. The geometry follows foliate's
 * paginator: a centred box of `min(2 × measure, width − gap)` split in two.
 */
function PageSpread({ stage, look }: { stage: RefObject<HTMLDivElement | null>; look: ReaderLook }) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  useLayoutEffect(() => {
    const el = stage.current
    if (!el) return
    const observer = new ResizeObserver(([entry]) => setSize({ width: entry.contentRect.width, height: entry.contentRect.height }))
    observer.observe(el)
    return () => observer.disconnect()
  }, [stage])
  if (!size) return null
  const gap = 0.06 * size.width
  const box = Math.min(2 * measure(look.fontSize), size.width - gap)
  // The paginator falls back to one page when two would not fit, or in a portrait window.
  if (box < measure(look.fontSize) * 1.5 || size.height > size.width) return null
  const margin = { narrow: 24, normal: 44, wide: 72 }[look.margin]
  const inset = Math.max(14, margin * 0.55)
  const dark = look.colors.bg === READER_COLORS.dark.bg
  const paper = dark ? 'color-mix(in oklch, ' + look.colors.bg + ', white 3.5%)' : 'color-mix(in oklch, ' + look.colors.bg + ', #fffdf8 70%)'
  const edge = dark ? 'rgb(0 0 0 / 0.35)' : 'rgb(60 50 30 / 0.12)'
  const gutter = dark ? 'rgb(0 0 0 / 0.22)' : 'rgb(60 50 30 / 0.08)'
  return (
    <motion.div
      aria-hidden
      initial={{ opacity: 0, scale: 0.985 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.985 }}
      transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
      className="pointer-events-none absolute flex"
      style={{ left: '50%', marginLeft: -box / 2 - 12, width: box + 24, top: margin - inset, bottom: margin - inset }}
    >
      {[0, 1].map((side) => (
        <div
          key={side}
          className="flex-1"
          style={{
            // A soft shadow along the fold.
            background: `linear-gradient(to ${side === 0 ? 'left' : 'right'}, ${gutter}, transparent 28px), ${paper}`,
            borderRadius: side === 0 ? '6px 2px 2px 6px' : '2px 6px 6px 2px',
            boxShadow: `0 1px 2px ${edge}, 0 14px 40px -18px ${edge}`,
          }}
        />
      ))}
    </motion.div>
  )
}

function PageZone({ side, onClick }: { side: 'left' | 'right'; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={side === 'left' ? 'Previous page' : 'Next page'}
      className={cn(
        'group absolute inset-y-0 z-10 flex w-[9%] items-center outline-none',
        side === 'left' ? 'left-0 justify-start pl-3' : 'right-0 justify-end pr-3',
      )}
    >
      <span className="grid size-9 place-items-center rounded-full text-muted-foreground opacity-0 transition-opacity duration-300 group-hover:bg-foreground/5 group-hover:opacity-100 group-focus-visible:opacity-100">
        {side === 'left' ? <ChevronLeft className="size-5" /> : <ChevronRight className="size-5" />}
      </span>
    </button>
  )
}

function ProgressScrubber({ value, toc, onScrub, onCommit }: { value: number; toc: TocEntry[]; onScrub: (f: number) => void; onCommit: (f: number) => void }) {
  return (
    <div className="relative">
      <Slider
        aria-label="Position in the book"
        min={0}
        max={1000}
        step={1}
        value={[Math.round(value * 1000)]}
        onValueChange={([v]) => onScrub(v / 1000)}
        onValueCommit={([v]) => onCommit(v / 1000)}
        className="[&_[data-slot=slider-track]]:h-[3px]"
      />
      {/* Chapter marks on the track. */}
      <div className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2" aria-hidden>
        {toc
          .filter((t) => t.depth === 0 && t.fraction > 0.001)
          .map((t) => (
            <span key={t.href} className="absolute top-1/2 h-2 w-px -translate-y-1/2 bg-foreground/25" style={{ left: `${t.fraction * 100}%` }} />
          ))}
      </div>
    </div>
  )
}

interface LookProps {
  fontSize: number
  setFontSize: (n: number) => void
  typeface: ReaderLook['typeface']
  setTypeface: (t: ReaderLook['typeface']) => void
  lineHeight: number
  setLineHeight: (n: number) => void
  margin: ReaderLook['margin']
  setMargin: (m: ReaderLook['margin']) => void
}

function LookPopover(p: LookProps) {
  return (
    <Popover>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label="Text and layout">
              <Type />
            </Button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent>Text and layout</TooltipContent>
      </Tooltip>
      <PopoverContent align="end" className="w-72 space-y-4">
        <div className="space-y-2">
          <div className="flex items-baseline justify-between text-sm">
            <span>Text size</span>
            <span className="text-muted-foreground tabular">{p.fontSize}%</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="font-book text-xs">A</span>
            <Slider min={70} max={180} step={5} value={[p.fontSize]} onValueChange={([v]) => p.setFontSize(v)} />
            <span className="font-book text-lg">A</span>
          </div>
        </div>
        <div className="space-y-2">
          <span className="text-sm">Typeface</span>
          <Segmented
            fill
            aria-label="Typeface"
            value={p.typeface}
            onValueChange={p.setTypeface}
            items={[
              { value: 'publisher', label: 'Book’s own' },
              { value: 'serif', label: <span className="font-book">Literata</span> },
              { value: 'sans', label: 'Sans' },
            ]}
          />
        </div>
        <div className="space-y-2">
          <div className="flex items-baseline justify-between text-sm">
            <span>Line spacing</span>
            <span className="text-muted-foreground tabular">{p.lineHeight.toFixed(1)}</span>
          </div>
          <Slider min={1.2} max={2.2} step={0.1} value={[p.lineHeight]} onValueChange={([v]) => p.setLineHeight(v)} />
        </div>
        <div className="space-y-2">
          <span className="text-sm">Margins</span>
          <Segmented
            fill
            aria-label="Margins"
            value={p.margin}
            onValueChange={p.setMargin}
            items={[
              { value: 'narrow', label: 'Narrow' },
              { value: 'normal', label: 'Normal' },
              { value: 'wide', label: 'Wide' },
            ]}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
