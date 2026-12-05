import { ChevronLeft, ChevronRight, Expand, List, Minimize, Type } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useMemo, useRef, useState } from 'react'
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
import { useReader, type ReaderLook, type TocEntry } from './useReader'

type Version = 'translation' | 'original'

export function ReaderPage() {
  const { slug } = useParams()
  const p = useProject(slug)!
  const sample = sampleFor(p.slug)
  if (!sample) return <NoExport slug={p.slug} title={p.title} />
  return <Reader slug={p.slug} title={p.title} from={p.source_language} to={p.target_language} files={sample} />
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
}: {
  slug: string
  title: string
  from: string | null
  to: string
  files: { original: string; translation: string }
}) {
  const theme = useResolvedTheme()
  const [version, setVersion] = useState<Version>('translation')
  const [fontSize, setFontSize] = useState(100)
  const [typeface, setTypeface] = useState<ReaderLook['typeface']>('serif')
  const [lineHeight, setLineHeight] = useState(1.6)
  const [margin, setMargin] = useState<ReaderLook['margin']>('normal')
  const [spread, setSpread] = useState<ReaderLook['spread']>('double')
  const [tocOpen, setTocOpen] = useState(false)
  const [startAt, setStartAt] = useState<number | null>(null)
  const [scrub, setScrub] = useState<number | null>(null)
  const [chromeVisible, setChromeVisible] = useState(true)
  const [fullscreen, setFullscreen] = useState(false)
  const overChrome = useRef(false)

  const colors = READER_COLORS[theme]
  const look = useMemo<ReaderLook>(() => ({ fontSize, typeface, lineHeight, margin, spread, colors }), [fontSize, typeface, lineHeight, margin, spread, colors])
  const reader = useReader(version === 'translation' ? files.translation : files.original, look, startAt)
  const pos = reader.position

  // Keep the place when switching between the original and the translation.
  const switchVersion = (v: Version) => {
    if (v === version) return
    setStartAt(reader.fraction())
    setVersion(v)
  }

  // Keyboard: arrows and Page Up/Down turn pages, T opens the contents, F hides the chrome.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.metaKey || e.ctrlKey) return
      if (e.key === 'ArrowLeft' || e.key === 'PageUp') reader.goLeft()
      else if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') reader.goRight()
      else if (e.key.toLowerCase() === 't') setTocOpen((o) => !o)
      else if (e.key.toLowerCase() === 'f') setChromeVisible((v) => !v)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [reader])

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

  const chapterAt = (f: number) => [...reader.toc].reverse().find((t) => t.fraction <= f + 1e-6)?.label ?? ''
  const shown = scrub ?? (pos ? pos.percent / 100 : 0)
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
          ]}
        />
        <div className="flex items-center justify-end gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-sm" onClick={() => setTocOpen(true)} aria-label="Contents">
                <List />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Contents (T)</TooltipContent>
          </Tooltip>
          <LookPopover
            fontSize={fontSize}
            setFontSize={setFontSize}
            typeface={typeface}
            setTypeface={setTypeface}
            lineHeight={lineHeight}
            setLineHeight={setLineHeight}
            margin={margin}
            setMargin={setMargin}
            spread={spread}
            setSpread={setSpread}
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

      <div className="relative min-h-0 flex-1">
        <motion.div
          key={version}
          ref={reader.hostRef}
          className="absolute inset-0"
          initial={{ opacity: 0 }}
          animate={{ opacity: reader.state === 'ready' ? 1 : 0 }}
          transition={{ duration: 0.35, ease: 'easeOut' }}
        />
        <AnimatePresence>
          {reader.state === 'loading' && (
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
        {reader.state === 'error' && <p className="absolute inset-0 grid place-items-center text-destructive">This book could not be opened: {reader.error}</p>}
        <PageZone side="left" onClick={() => reader.goLeft()} />
        <PageZone side="right" onClick={() => reader.goRight()} />
      </div>

      <motion.footer
        {...chromeMotion}
        onMouseEnter={() => (overChrome.current = true)}
        onMouseLeave={() => (overChrome.current = false)}
        className="relative z-20 shrink-0 px-8 pb-4 pt-2"
        style={{ pointerEvents: chromeVisible ? 'auto' : 'none' }}
      >
        <div className="mb-2 flex items-baseline justify-between gap-6 text-[0.85rem]">
          <span className="truncate font-book text-foreground/75">{scrub !== null ? chapterAt(scrub) : (pos?.chapter ?? '')}</span>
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
        </div>
        <ProgressScrubber
          value={shown}
          toc={reader.toc}
          onScrub={setScrub}
          onCommit={(f) => {
            setScrub(null)
            reader.goToFraction(f)
          }}
        />
        <div className="mt-2 flex justify-between text-[0.8rem] text-muted-foreground">
          <span>{formatMinutes(pos?.minutesLeftInChapter ?? null, 'chapter') ?? ''}</span>
          <span className="tabular">{scrub !== null ? `${Math.round(scrub * 100)}%` : pos ? `${Math.round(pos.percent)}% read` : ''}</span>
        </div>
      </motion.footer>

      <Sheet open={tocOpen} onOpenChange={setTocOpen}>
        <SheetContent side="left" className="w-80 gap-0">
          <SheetHeader className="border-b border-border">
            <SheetTitle className="font-book text-lg font-normal">{reader.title || title}</SheetTitle>
            <SheetDescription>{reader.toc.length} chapters</SheetDescription>
          </SheetHeader>
          <nav className="flex-1 overflow-y-auto p-2" aria-label="Contents">
            {reader.toc.map((t) => {
              const current = pos?.chapter === t.label
              return (
                <button
                  key={t.href}
                  type="button"
                  onClick={() => {
                    reader.goTo(t.href)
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
  spread: ReaderLook['spread']
  setSpread: (s: ReaderLook['spread']) => void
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
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-2">
            <span className="text-sm">Margins</span>
            <Segmented
              fill
              aria-label="Margins"
              value={p.margin}
              onValueChange={p.setMargin}
              items={[
                { value: 'narrow', label: 'S', ariaLabel: 'Narrow' },
                { value: 'normal', label: 'M', ariaLabel: 'Normal' },
                { value: 'wide', label: 'L', ariaLabel: 'Wide' },
              ]}
            />
          </div>
          <div className="space-y-2">
            <span className="text-sm">Pages</span>
            <Segmented
              fill
              aria-label="Pages"
              value={p.spread}
              onValueChange={p.setSpread}
              items={[
                { value: 'single', label: 'One' },
                { value: 'double', label: 'Two' },
              ]}
            />
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}
