/**
 * Review: the original and the translation side by side, paragraph by paragraph.
 *
 * Problems come first: each paragraph shows what the checks found, whether it failed, and what
 * the review pass or a person changed. Select a paragraph to see the details, edit the
 * translation (formatting shows as chips), translate it again with a note for the engine, or mark
 * a finding as fine. The keyboard covers all of it.
 *
 * Blocks load chapter by chapter, a page at a time, as the list scrolls (./reviewStore.ts);
 * rows off screen skip layout (`content-visibility: auto`), so large books stay fast.
 */
import { Check, ChevronLeft, Loader2, Search, ShieldCheck, X } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { useShallow } from 'zustand/react/shallow'
import { bookPath } from '@/app/routes'
import { Segmented } from '@/components/Segmented'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useBook } from '@/features/book/useBook'
import { getT, useT } from '@/i18n'
import { api, ApiError, reportError } from '@/lib/api/client'
import type { BlockOut, DocumentOut, FindingOut, PlaceholderProblem, ProjectOut } from '@/lib/api/types'
import { shownTitle } from '@/lib/bookTitle'
import { langName } from '@/lib/format'
import { CHECK_LABELS } from '@/lib/quality'
import { chapterIssues, chapterMayMatch, matchesFilter, matchesQuery, nextIssue, showsChanges, step, type ReviewFilter } from '@/lib/reviewFilter'
import { BlockRow, type RetranslateRequest, type RowActions } from './BlockRow'
import { ChapterRail } from './ChapterRail'
import { Kbd } from './Kbd'
import { keys } from './keys'
import { reviewApi } from './reviewApi'
import { isComplete, useReviewStore, type ChapterBlocks } from './reviewStore'
import { useEngineModels } from './useEngineModels'

/** The search box, for the `/` shortcut (the toolbar and the list are siblings). */
const searchBox: { current: HTMLInputElement | null } = { current: null }

/** About how tall a paragraph is, to keep room for the ones not loaded yet (as tall as a row off screen). */
const ROW_REM = 6
/** How long a chapter picked in the rail stays at the top after the last change of layout above it. */
const PIN_MS = 1500
/** The longest it stays there, whatever keeps changing. */
const PIN_MAX_MS = 8000
/** Keys that do not move the list, so they do not let go of a picked chapter. */
const STILL_KEYS = new Set(['Tab', 'Shift', 'Control', 'Alt', 'Meta'])

/** A chapter picked in the rail, held at the top of the list until `until` (never past `deadline`). */
interface Pin {
  idx: number
  until: number
  deadline: number
}

/** The pin, while it holds. */
function held(pin: { current: Pin | null }): Pin | null {
  if (pin.current && performance.now() > pin.current.until) pin.current = null
  return pin.current
}

export function ReviewPage() {
  const { book, reload } = useBook()
  const ready = useReviewStore((s) => s.slug === book.slug)
  useEffect(() => useReviewStore.getState().open(book.slug), [book.slug])
  const started = book.progress.done + book.progress.edited + book.progress.failed > 0
  return (
    <>
      <Toolbar
        title={
          <Link to={bookPath(book.slug)} className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground">
            <ChevronLeft className="size-4" />
            <span className="font-normal">{shownTitle(book)}</span>
          </Link>
        }
      >
        {started && ready && <ReviewTools book={book} reload={reload} />}
      </Toolbar>
      {!started ? <NothingToReview book={book} /> : ready ? <Review book={book} reload={reload} /> : null}
    </>
  )
}

function NothingToReview({ book }: { book: ProjectOut }) {
  const t = useT().review
  return (
    <div className="grid flex-1 place-items-center p-10 text-center">
      <div className="max-w-md">
        <p className="font-book text-xl text-foreground/90">{t.nothingYet}</p>
        <p className="mt-2 text-muted-foreground">{t.nothingYetBody}</p>
        <Button className="mt-5" asChild>
          <Link to={bookPath(book.slug)}>{t.translateThisBook}</Link>
        </Button>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ toolbar

function ReviewTools({ book, reload }: { book: ProjectOut; reload: () => Promise<ProjectOut | null> }) {
  const { filter, query, issues, showChanges } = useReviewStore(
    useShallow((s) => ({ filter: s.filter, query: s.query, issues: s.issues, showChanges: s.showChanges })),
  )
  const [checking, setChecking] = useState(false)
  const t = useT().review
  const { setFilter, setQuery, setShowChanges } = useReviewStore.getState()
  const attention = issues ? book.documents.reduce((n, d) => n + chapterIssues(d, issues), 0) : book.progress.failed + book.findings.blocks
  const { edited, failed } = book.progress

  const runChecks = async () => {
    setChecking(true)
    try {
      const result = await api.runQa(book.slug)
      toast.success(getT().review.checked(result.checked, result.findings, result.flagged))
      useReviewStore.getState().reset()
      void reload()
    } catch {
      // The client showed the server's message (a job is running, ...).
    } finally {
      setChecking(false)
    }
  }

  const count = (n: number) => <span className="text-[0.78rem] text-faint tabular">{n}</span>
  const items: { value: ReviewFilter; label: ReactNode }[] = [
    { value: 'all', label: t.filters.all },
    {
      value: 'attention',
      label: (
        <>
          {t.filters.attention} {attention > 0 && <span className="rounded-full bg-warn/20 px-1.5 text-[0.75rem] text-foreground tabular">{attention}</span>}
        </>
      ),
    },
    { value: 'corrected', label: t.filters.corrected },
    {
      value: 'edited',
      label: (
        <>
          {t.filters.edited} {count(edited)}
        </>
      ),
    },
  ]
  if (failed > 0 || filter === 'failed')
    items.push({
      value: 'failed',
      label: (
        <>
          {t.filters.failed} {count(failed)}
        </>
      ),
    })

  return (
    <>
      <Segmented aria-label={t.show} value={filter} onValueChange={setFilter} items={items} />
      {showsChanges(filter) && (
        <Tooltip>
          <TooltipTrigger asChild>
            <label className="ml-1.5 flex cursor-pointer items-center gap-1.5 text-[0.85rem] text-muted-foreground">
              <Switch size="sm" checked={showChanges} onCheckedChange={setShowChanges} />
              {t.showChanges}
            </label>
          </TooltipTrigger>
          <TooltipContent>{t.showChangesHint}</TooltipContent>
        </Tooltip>
      )}
      <label className="relative ml-1.5 flex items-center">
        <Search className="pointer-events-none absolute left-2 size-3.5 text-faint" />
        <input
          ref={(el) => {
            searchBox.current = el
          }}
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setQuery('')
              e.currentTarget.blur()
            }
          }}
          placeholder={t.search}
          aria-label={t.searchLabel}
          className="h-7 w-44 rounded-md bg-foreground/[0.05] pl-7 pr-6 text-[0.88rem] outline-none transition-[width,background-color] placeholder:text-faint focus:w-56 focus:bg-foreground/[0.07] focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-search-cancel-button]:hidden"
        />
        {query && (
          <button type="button" aria-label={t.clearSearch} onClick={() => setQuery('')} className="absolute right-1.5 text-faint hover:text-foreground">
            <X className="size-3.5" />
          </button>
        )}
      </label>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="ghost" size="sm" onClick={() => void runChecks()} disabled={checking}>
            {checking ? <Loader2 className="animate-spin" /> : <ShieldCheck />} {checking ? t.checking : t.runChecks}
          </Button>
        </TooltipTrigger>
        <TooltipContent>{t.runChecksHint}</TooltipContent>
      </Tooltip>
    </>
  )
}

// ------------------------------------------------------------------ the list

interface Group {
  doc: DocumentOut
  title: string
  chapter: ChapterBlocks | undefined
  blocks: BlockOut[]
  complete: boolean
}

function Review({ book, reload }: { book: ProjectOut; reload: () => Promise<ProjectOut | null> }) {
  const slug = book.slug
  const { filter, query, chapters, issues, busy, generation, showChanges } = useReviewStore(
    useShallow((s) => ({
      filter: s.filter,
      query: s.query,
      chapters: s.chapters,
      issues: s.issues,
      busy: s.busy,
      generation: s.generation,
      showChanges: s.showChanges,
    })),
  )
  const running = book.latest_job?.status === 'running'
  const engine = useEngineModels(book.engine.id)
  const reduce = useReducedMotion()
  // Also re-renders the language names in the current language.
  const t = useT().review
  const chapterFallback = t.chapter

  const [selected, setSelected] = useState<string | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  // Corrected paragraphs show their changes when the switch is on (in the filters that have it);
  // a paragraph's own "Show/Hide changes" overrides that, until the switch or the filter changes.
  const allChanges = showChanges && showsChanges(filter)
  const [diffs, setDiffs] = useState<{ all: boolean; shown: Record<string, boolean> }>({ all: allChanges, shown: {} })
  if (diffs.all !== allChanges) setDiffs({ all: allChanges, shown: {} })
  const diffFor = (id: string) => diffs.shown[id] ?? allChanges
  const [askFor, setAskFor] = useState<string | null>(null)
  const [activeChapter, setActiveChapter] = useState(() => book.documents.find((d) => d.blocks > 0)?.idx ?? 0)
  const scroller = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const sections = useRef(new Map<number, HTMLElement>())
  const observer = useRef<IntersectionObserver | null>(null)

  // The selected paragraph stays in the list until the selection moves, even when a fix makes it
  // leave the filter, so it does not vanish under the cursor.
  const groups = useMemo<Group[]>(() => {
    const keep = (b: BlockOut) => (matchesFilter(b, filter) && matchesQuery(b, query)) || b.id === selected
    return book.documents
      .filter((d) => chapterMayMatch(d, filter, issues) || chapters[d.idx]?.items.some((b) => b.id === selected))
      .map((doc) => {
        const chapter = chapters[doc.idx]
        return { doc, title: doc.title ?? chapterFallback(doc.idx + 1), chapter, blocks: (chapter?.items ?? []).filter(keep), complete: isComplete(chapter) }
      })
      .filter((g) => !g.complete || g.blocks.length > 0)
  }, [book.documents, chapters, filter, query, issues, selected, chapterFallback])
  const visible = useMemo(() => groups.flatMap((g) => g.blocks), [groups])
  const ids = useMemo(() => visible.map((b) => b.id), [visible])

  // A search looks through every chapter: load the rest of them, one page after another.
  const searching = query.trim() !== ''
  const pendingChapters = groups.filter((g) => !g.complete).map((g) => g.doc.idx)
  const pendingKey = pendingChapters.join(',')
  useEffect(() => {
    if (!searching || !pendingKey) return
    const timer = setTimeout(() => void useReviewStore.getState().loadAll(pendingKey.split(',').map(Number)), 250)
    return () => clearTimeout(timer)
  }, [searching, pendingKey])

  // Load a chapter's next page when its placeholder comes near the screen.
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) if (entry.isIntersecting) void useReviewStore.getState().loadMore(Number((entry.target as HTMLElement).dataset.chapter))
      },
      { root: scroller.current, rootMargin: '1200px 0px' },
    )
    observer.current = io
    scroller.current?.querySelectorAll('[data-chapter]').forEach((el) => io.observe(el))
    return () => {
      io.disconnect()
      observer.current = null
    }
  }, [])
  const observe = useCallback((el: HTMLElement | null) => {
    if (!el) return
    if (observer.current) observer.current.observe(el)
    // Without IntersectionObserver, load as the placeholders appear.
    else if (typeof IntersectionObserver === 'undefined') void useReviewStore.getState().loadMore(Number(el.dataset.chapter))
    return () => observer.current?.unobserve(el)
  }, [])

  const select = useCallback(
    (id: string | null) => {
      setSelected(id)
      setAskFor(null)
      setEditing((current) => (current === id ? current : null))
      if (!id) return
      // Moving near the end of what is loaded brings the next page.
      const group = groups.find((g) => g.blocks.some((b) => b.id === id))
      if (group && !group.complete && group.blocks.findIndex((b) => b.id === id) >= group.blocks.length - 3)
        void useReviewStore.getState().loadMore(group.doc.idx)
    },
    [groups],
  )

  useEffect(() => {
    if (!selected) return
    document.getElementById(`block-${selected}`)?.scrollIntoView({ block: 'nearest', behavior: reduce ? 'auto' : 'smooth' })
  }, [selected, reduce])

  // ------------------------------------------------------------------ actions

  const changed = useCallback(
    (block: BlockOut) => {
      useReviewStore.getState().put(block)
      void reload()
    },
    [reload],
  )

  const restore = useCallback(
    async (id: string, text: string) => {
      try {
        changed(await api.editBlock(slug, id, text))
        toast(getT().review.restored)
      } catch {
        // The client showed the server's message.
      }
    },
    [slug, changed],
  )

  const save = useCallback(
    async (b: BlockOut, text: string): Promise<PlaceholderProblem[] | null> => {
      const before = b.translation
      try {
        changed(await api.editBlock(slug, b.id, text, { toast: false }))
        setEditing(null)
        const r = getT().review
        toast.success(r.editSaved, before != null ? { action: { label: r.undo, onClick: () => void restore(b.id, before) } } : undefined)
        return null
      } catch (error) {
        if (error instanceof ApiError && error.problems.length > 0) return error.problems
        reportError(error)
        return []
      }
    },
    [slug, changed, restore],
  )

  const retranslate = useCallback(
    async (b: BlockOut, request: RetranslateRequest) => {
      setAskFor(null)
      if (running) {
        toast.error(getT().review.pauseToRetranslate)
        return
      }
      const store = useReviewStore.getState()
      store.setBusy(b.id, true)
      try {
        // A paragraph edited by hand only gets here once the reviewer said to replace the edit.
        const { block } = await reviewApi.retranslate(slug, b.id, { force: b.status === 'edited', note: request.note, model: request.model })
        changed(block)
        const before = b.translation
        const r = getT().review
        if (block.translation === before && b.status !== 'failed') toast(r.sameAgain)
        else toast.success(r.translatedAgain, before != null ? { action: { label: r.undo, onClick: () => void restore(b.id, before) } } : undefined)
      } catch {
        // The client showed the server's message (rate limit, sign-in, timeout, ...).
      } finally {
        useReviewStore.getState().setBusy(b.id, false)
      }
    },
    [slug, running, changed, restore],
  )

  const undismiss = useCallback(
    async (b: BlockOut, f: FindingOut) => {
      try {
        changed(await reviewApi.undismiss(slug, b.id, f.check))
      } catch {
        // The client showed the server's message.
      }
    },
    [slug, changed],
  )

  const dismiss = useCallback(
    async (b: BlockOut, f: FindingOut) => {
      try {
        changed(await reviewApi.dismiss(slug, b.id, f.check))
        const r = getT().review
        toast(r.markedFine(CHECK_LABELS[f.check]), { action: { label: r.undo, onClick: () => void undismiss(b, f) } })
      } catch {
        // The client showed the server's message.
      }
    },
    [slug, changed, undismiss],
  )

  const actions = useMemo<RowActions>(
    () => ({
      select: (id) => select(id),
      edit: (id) => setEditing(id),
      cancel: () => setEditing(null),
      save,
      retranslate: (b, request) => void retranslate(b, request),
      ask: (id, open) => setAskFor(open ? id : null),
      diff: (id, show) => setDiffs((d) => ({ ...d, shown: { ...d.shown, [id]: show } })),
      dismiss: (b, f) => void dismiss(b, f),
      undismiss: (b, f) => void undismiss(b, f),
    }),
    [select, save, retranslate, dismiss, undismiss],
  )

  // Keyboard: J/K or arrows move, Enter edits, ⌥R retranslates, N jumps to the next issue, / searches.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement
      if (e.defaultPrevented || editing || e.metaKey || e.ctrlKey) return
      if (target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="menu"], [role="listbox"]')) return
      const current = visible.find((b) => b.id === selected)
      const key = e.key.toLowerCase()
      if (e.altKey && e.code === 'KeyR') {
        e.preventDefault()
        if (!current || busy[current.id]) return
        if (current.status === 'edited') setAskFor(current.id)
        else void retranslate(current, {})
        return
      }
      if (e.altKey) return
      if (key === 'j' || e.key === 'ArrowDown') select(step(ids, selected, 1))
      else if (key === 'k' || e.key === 'ArrowUp') select(step(ids, selected, -1))
      else if (key === 'n') select(nextIssue(visible, selected, e.shiftKey ? -1 : 1))
      else if ((e.key === 'Enter' || key === 'e') && current && !busy[current.id]) {
        // Enter on a button or a link is theirs.
        if (e.key === 'Enter' && target.closest('button, a')) return
        setEditing(current.id)
      } else if (e.key === 'Escape' && selected) select(null)
      else if (e.key === '/') searchBox.current?.focus()
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [editing, visible, ids, selected, busy, select, retranslate])

  // A chapter picked in the rail stays at the top while what is above it settles: pages that
  // load, rows that take their real height. Until the person moves the list, or the layout has
  // been still for a moment.
  const pinned = useRef<Pin | null>(null)
  const anchor = useCallback(() => {
    const pin = held(pinned)
    if (!pin) return
    // Instantly, every time: the layout above changed, the chapter goes back to the top.
    sections.current.get(pin.idx)?.scrollIntoView({ block: 'start', behavior: 'auto' })
    pin.until = Math.min(performance.now() + PIN_MS, pin.deadline)
  }, [])
  const unpin = useCallback(() => {
    pinned.current = null
  }, [])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => !STILL_KEYS.has(e.key) && unpin()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [unpin])
  useEffect(() => {
    const el = content.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => anchor())
    ro.observe(el)
    return () => ro.disconnect()
  }, [anchor])

  // Which chapter the list is in, for the chapter rail.
  const spy = useRef(0)
  const onScroll = useCallback(() => {
    cancelAnimationFrame(spy.current)
    spy.current = requestAnimationFrame(() => {
      if (!scroller.current) return
      const pin = held(pinned)
      if (pin) {
        setActiveChapter(pin.idx)
        return
      }
      const top = scroller.current.getBoundingClientRect().top + 72
      const shown = [...sections.current.keys()].sort((a, b) => a - b)
      let active = shown[0]
      if (active == null) return
      for (const idx of shown) if (sections.current.get(idx)!.getBoundingClientRect().top <= top) active = idx
      setActiveChapter(active)
    })
  }, [])
  // A filter can leave the list too short to scroll: follow it anyway. A page that loaded above
  // a picked chapter puts it back at the top first.
  useLayoutEffect(() => {
    anchor()
    onScroll()
  }, [groups, anchor, onScroll])

  const shown = useMemo(() => new Set(groups.map((g) => g.doc.idx)), [groups])
  const goToChapter = (idx: number) => {
    const section = sections.current.get(idx)
    if (!section) return
    const now = performance.now()
    pinned.current = { idx, until: now + PIN_MS, deadline: now + PIN_MAX_MS }
    setActiveChapter(idx)
    // Its first page, so the chapter opens on paragraphs rather than on a placeholder.
    if (!chapters[idx]?.items.length) void useReviewStore.getState().loadMore(idx)
    // Instantly: a smooth scroll would pass the placeholders of the chapters on the way, and each
    // would load a page and move the target down.
    section.scrollIntoView({ block: 'start', behavior: 'auto' })
  }

  const total = book.progress.total
  const attention = issues ? book.documents.reduce((n, d) => n + chapterIssues(d, issues), 0) : book.progress.failed + book.findings.blocks
  const allLoaded = groups.every((g) => g.complete)
  const status =
    filter === 'all' && !searching
      ? t.count(total)
      : allLoaded
        ? t.showing(visible.length, total)
        : searching
          ? t.searchingFound(visible.length)
          : t.showingSoFar(visible.length, total)

  return (
    <>
      <div className="flex min-h-0 flex-1">
        <ChapterRail book={book} issues={issues} active={activeChapter} shown={shown} onPick={goToChapter} />
        <div
          ref={scroller}
          onScroll={onScroll}
          // The person moves the list: a chapter picked in the rail lets go.
          onWheel={unpin}
          onTouchMove={unpin}
          onPointerDown={unpin}
          className="min-w-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          onClick={(e) => e.target === e.currentTarget && select(null)}
          // Focusable, so the list scrolls with the keyboard before a paragraph is selected.
          tabIndex={0}
          role="region"
          aria-label={t.paragraphsRegion}
          data-testid="review-list"
        >
          <div ref={content} className="mx-auto max-w-[74rem] px-10 pb-24">
            <div className="sticky top-0 z-20 -mx-10 grid grid-cols-2 gap-x-12 border-b border-border/70 bg-background px-10 py-2.5 text-[0.8rem] text-faint">
              <span>
                {t.original} · {langName(book.source_language ?? book.book_language)}
              </span>
              <span>
                {t.translation} · {langName(book.target_language)}
              </span>
            </div>
            {groups.map((g) => (
              <section
                key={g.doc.idx}
                ref={(el) => {
                  if (el) sections.current.set(g.doc.idx, el)
                  else sections.current.delete(g.doc.idx)
                }}
                className="scroll-mt-12 pt-8"
                aria-label={g.title}
              >
                <h2 className="mb-1 flex items-center gap-3 text-[0.8rem] font-medium text-faint">
                  {g.title}
                  <span className="h-px flex-1 bg-border/70" />
                </h2>
                {g.blocks.map((b) => (
                  <BlockRow
                    key={b.id}
                    book={book}
                    b={b}
                    selected={selected === b.id}
                    editing={editing === b.id}
                    busy={busy[b.id] ?? false}
                    diff={b.revision != null && diffFor(b.id)}
                    asking={askFor === b.id}
                    running={running}
                    engine={engine}
                    actions={actions}
                  />
                ))}
                {!g.complete && (
                  <MoreBlocks
                    // A new element per page, so the observer looks at it afresh.
                    key={`${generation}-${g.doc.idx}-${g.chapter?.items.length ?? 0}`}
                    idx={g.doc.idx}
                    chapter={g.chapter}
                    remaining={filter === 'all' && !searching ? (g.chapter?.total ?? g.doc.blocks) - (g.chapter?.items.length ?? 0) : null}
                    observe={observe}
                  />
                )}
              </section>
            ))}
            {groups.length === 0 && <EmptyList filter={filter} query={query} />}
          </div>
        </div>
      </div>
      <footer className="flex h-8 shrink-0 items-center gap-4 border-t border-border/70 px-5 text-[0.8rem] text-faint">
        <span className="tabular" role="status">
          {status}
          {attention > 0 && t.needAttention(attention)}
        </span>
        <span className="ml-auto flex items-center gap-3">
          <Hint keys={['J', 'K']}>{t.hints.move}</Hint>
          <Hint keys={['N']}>{t.hints.nextIssue}</Hint>
          <Hint keys={['↵']}>{t.hints.edit}</Hint>
          <Hint keys={[keys.retranslate]}>{t.hints.retranslate}</Hint>
          <Hint keys={['/']}>{t.hints.search}</Hint>
        </span>
      </footer>
    </>
  )
}

/**
 * The paragraphs of a chapter not loaded yet: room for them (so the scroll bar is about right),
 * watched by the list's observer, with a button for the keyboard and a retry after a failure.
 */
function MoreBlocks({
  idx,
  chapter,
  remaining,
  observe,
}: {
  idx: number
  chapter: ChapterBlocks | undefined
  /** Paragraphs left in the chapter, when known (no filter); null keeps a small placeholder. */
  remaining: number | null
  observe: (el: HTMLElement | null) => (() => void) | undefined
}) {
  const load = () => void useReviewStore.getState().loadMore(idx)
  const t = useT()
  return (
    <div ref={observe} data-chapter={idx} style={remaining != null ? { height: `${Math.max(remaining, 1) * ROW_REM}rem` } : undefined}>
      <div className="sticky top-12 flex items-center gap-2 py-4 text-[0.85rem] text-faint">
        {chapter?.error ? (
          <>
            {t.review.couldNotLoad}
            <Button variant="ghost" size="xs" onClick={load}>
              {t.common.retry}
            </Button>
          </>
        ) : chapter?.loading || !chapter ? (
          <>
            <Loader2 className="size-3.5 animate-spin" /> {t.review.loadingParagraphs}
          </>
        ) : (
          <Button variant="ghost" size="xs" onClick={load}>
            {t.review.showMore}
            {remaining != null && t.review.left(remaining)}
          </Button>
        )}
      </div>
    </div>
  )
}

function Hint({ keys, children }: { keys: string[]; children: ReactNode }) {
  return (
    <span className="flex items-center gap-1">
      {keys.map((k) => (
        <Kbd key={k}>{k}</Kbd>
      ))}
      <span>{children}</span>
    </span>
  )
}

function EmptyList({ filter, query }: { filter: ReviewFilter; query: string }) {
  const e = useT().review.empty
  const text = query.trim()
    ? { title: e.search(query.trim()), body: e.searchBody }
    : filter === 'attention'
      ? { title: e.attention, body: e.attentionBody }
      : filter === 'edited'
        ? { title: e.edited, body: e.editedBody }
        : filter === 'failed'
          ? { title: e.failed, body: e.failedBody }
          : filter === 'corrected'
            ? { title: e.corrected, body: e.correctedBody }
            : { title: e.all, body: e.allBody }
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="py-24 text-center">
      {filter === 'attention' && !query.trim() && (
        <span className="mx-auto mb-3 grid size-10 place-items-center rounded-full bg-ok/15 text-ok">
          <Check className="size-5" />
        </span>
      )}
      <p className="font-book text-lg text-foreground/85">{text.title}</p>
      <p className="mt-1 text-muted-foreground">{text.body}</p>
    </motion.div>
  )
}
