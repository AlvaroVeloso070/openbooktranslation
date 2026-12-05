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
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useBook } from '@/features/book/useBook'
import { api, ApiError, reportError } from '@/lib/api/client'
import type { BlockOut, DocumentOut, FindingOut, PlaceholderProblem, ProjectOut } from '@/lib/api/types'
import { langName } from '@/lib/format'
import { CHECK_LABELS } from '@/lib/quality'
import { chapterIssues, chapterMayMatch, matchesFilter, matchesQuery, nextIssue, step, type ReviewFilter } from '@/lib/reviewFilter'
import { BlockRow, type RetranslateRequest, type RowActions } from './BlockRow'
import { ChapterRail } from './ChapterRail'
import { Kbd } from './Kbd'
import { keys } from './keys'
import { reviewApi } from './reviewApi'
import { isComplete, useReviewStore, type ChapterBlocks } from './reviewStore'
import { useEngineModels } from './useEngineModels'

/** The search box, for the `/` shortcut (the toolbar and the list are siblings). */
const searchBox: { current: HTMLInputElement | null } = { current: null }

/** About how tall a paragraph is, to keep room for the ones not loaded yet. */
const ROW_REM = 5.5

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
            <span className="font-normal">{book.title}</span>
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
  return (
    <div className="grid flex-1 place-items-center p-10 text-center">
      <div className="max-w-md">
        <p className="font-book text-xl text-foreground/90">Nothing to review yet</p>
        <p className="mt-2 text-muted-foreground">Paragraphs show up here as soon as they are translated.</p>
        <Button className="mt-5" asChild>
          <Link to={bookPath(book.slug)}>Translate this book</Link>
        </Button>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ toolbar

function ReviewTools({ book, reload }: { book: ProjectOut; reload: () => Promise<ProjectOut | null> }) {
  const { filter, query, issues } = useReviewStore(useShallow((s) => ({ filter: s.filter, query: s.query, issues: s.issues })))
  const [checking, setChecking] = useState(false)
  const { setFilter, setQuery } = useReviewStore.getState()
  const attention = issues ? book.documents.reduce((n, d) => n + chapterIssues(d, issues), 0) : book.progress.failed + book.findings.blocks
  const { edited, failed } = book.progress

  const runChecks = async () => {
    setChecking(true)
    try {
      const result = await api.runQa(book.slug)
      toast.success(
        result.findings === 0
          ? `Checked ${result.checked} paragraphs. Nothing to fix.`
          : `Checked ${result.checked} paragraphs: ${result.findings} ${result.findings === 1 ? 'finding' : 'findings'} in ${result.flagged}.`,
      )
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
    { value: 'all', label: 'All' },
    {
      value: 'attention',
      label: <>Needs attention {attention > 0 && <span className="rounded-full bg-warn/20 px-1.5 text-[0.75rem] text-foreground tabular">{attention}</span>}</>,
    },
    { value: 'corrected', label: 'Corrected' },
    { value: 'edited', label: <>Edited {count(edited)}</> },
  ]
  if (failed > 0 || filter === 'failed') items.push({ value: 'failed', label: <>Failed {count(failed)}</> })

  return (
    <>
      <Segmented aria-label="Show" value={filter} onValueChange={setFilter} items={items} />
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
          placeholder="Search"
          aria-label="Search the text"
          className="h-7 w-44 rounded-md bg-foreground/[0.05] pl-7 pr-6 text-[0.88rem] outline-none transition-[width,background-color] placeholder:text-faint focus:w-56 focus:bg-foreground/[0.07] focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-search-cancel-button]:hidden"
        />
        {query && (
          <button type="button" aria-label="Clear the search" onClick={() => setQuery('')} className="absolute right-1.5 text-faint hover:text-foreground">
            <X className="size-3.5" />
          </button>
        )}
      </label>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="ghost" size="sm" onClick={() => void runChecks()} disabled={checking}>
            {checking ? <Loader2 className="animate-spin" /> : <ShieldCheck />} {checking ? 'Checking…' : 'Run checks'}
          </Button>
        </TooltipTrigger>
        <TooltipContent>Check formatting, length, untranslated text, the glossary and stray markup again</TooltipContent>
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
  const { filter, query, chapters, issues, busy, generation } = useReviewStore(
    useShallow((s) => ({ filter: s.filter, query: s.query, chapters: s.chapters, issues: s.issues, busy: s.busy, generation: s.generation })),
  )
  const running = book.latest_job?.status === 'running'
  const engine = useEngineModels(book.engine.id)
  const reduce = useReducedMotion()

  const [selected, setSelected] = useState<string | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [diffFor, setDiffFor] = useState<string | null>(null)
  const [askFor, setAskFor] = useState<string | null>(null)
  const [activeChapter, setActiveChapter] = useState(() => book.documents.find((d) => d.blocks > 0)?.idx ?? 0)
  const scroller = useRef<HTMLDivElement>(null)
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
        return { doc, title: doc.title ?? `Chapter ${doc.idx + 1}`, chapter, blocks: (chapter?.items ?? []).filter(keep), complete: isComplete(chapter) }
      })
      .filter((g) => !g.complete || g.blocks.length > 0)
  }, [book.documents, chapters, filter, query, issues, selected])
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
        toast('Put the earlier translation back.')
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
        toast.success('Edit saved', before != null ? { action: { label: 'Undo', onClick: () => void restore(b.id, before) } } : undefined)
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
        toast.error('Pause the translation to retranslate single paragraphs.')
        return
      }
      const store = useReviewStore.getState()
      store.setBusy(b.id, true)
      try {
        // A paragraph edited by hand only gets here once the reviewer said to replace the edit.
        const { block } = await reviewApi.retranslate(slug, b.id, { force: b.status === 'edited', note: request.note, model: request.model })
        changed(block)
        const before = b.translation
        if (block.translation === before && b.status !== 'failed') toast('The engine gave the same translation again.')
        else toast.success('Translated again', before != null ? { action: { label: 'Undo', onClick: () => void restore(b.id, before) } } : undefined)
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
        toast(`Marked “${CHECK_LABELS[f.check]}” as fine`, { action: { label: 'Undo', onClick: () => void undismiss(b, f) } })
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
      diff: (id) => setDiffFor((current) => (current === id ? null : id)),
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

  // Which chapter the list is in, for the chapter rail.
  const spy = useRef(0)
  const onScroll = useCallback(() => {
    cancelAnimationFrame(spy.current)
    spy.current = requestAnimationFrame(() => {
      if (!scroller.current) return
      const top = scroller.current.getBoundingClientRect().top + 72
      const shown = [...sections.current.keys()].sort((a, b) => a - b)
      let active = shown[0]
      if (active == null) return
      for (const idx of shown) if (sections.current.get(idx)!.getBoundingClientRect().top <= top) active = idx
      setActiveChapter(active)
    })
  }, [])
  // A filter can leave the list too short to scroll: follow it anyway.
  useLayoutEffect(onScroll, [groups, onScroll])

  const goToChapter = (idx: number) => {
    setActiveChapter(idx)
    sections.current.get(idx)?.scrollIntoView({ block: 'start', behavior: reduce ? 'auto' : 'smooth' })
  }

  const total = book.progress.total
  const attention = issues ? book.documents.reduce((n, d) => n + chapterIssues(d, issues), 0) : book.progress.failed + book.findings.blocks
  const allLoaded = groups.every((g) => g.complete)
  const status =
    filter === 'all' && !searching
      ? `${total} paragraphs`
      : allLoaded
        ? `Showing ${visible.length} of ${total} paragraphs`
        : searching
          ? `Searching… ${visible.length} found so far`
          : `Showing ${visible.length} of ${total} paragraphs so far`

  return (
    <>
      <div className="flex min-h-0 flex-1">
        <ChapterRail book={book} issues={issues} active={activeChapter} onPick={goToChapter} />
        <div
          ref={scroller}
          onScroll={onScroll}
          className="min-w-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          onClick={(e) => e.target === e.currentTarget && select(null)}
          // Focusable, so the list scrolls with the keyboard before a paragraph is selected.
          tabIndex={0}
          role="region"
          aria-label="Paragraphs"
          data-testid="review-list"
        >
          <div className="mx-auto max-w-[74rem] px-10 pb-24">
            <div className="sticky top-0 z-20 -mx-10 grid grid-cols-2 gap-x-12 border-b border-border/70 bg-background px-10 py-2.5 text-[0.8rem] text-faint">
              <span>Original · {langName(book.source_language ?? book.book_language)}</span>
              <span>Translation · {langName(book.target_language)}</span>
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
                    diff={diffFor === b.id}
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
          {attention > 0 && ` · ${attention} need attention`}
        </span>
        <span className="ml-auto flex items-center gap-3">
          <Hint keys={['J', 'K']}>move</Hint>
          <Hint keys={['N']}>next issue</Hint>
          <Hint keys={['↵']}>edit</Hint>
          <Hint keys={[keys.retranslate]}>retranslate</Hint>
          <Hint keys={['/']}>search</Hint>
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
  return (
    <div ref={observe} data-chapter={idx} style={remaining != null ? { height: `${Math.max(remaining, 1) * ROW_REM}rem` } : undefined}>
      <div className="sticky top-12 flex items-center gap-2 py-4 text-[0.85rem] text-faint">
        {chapter?.error ? (
          <>
            These paragraphs could not be loaded.
            <Button variant="ghost" size="xs" onClick={load}>
              Try again
            </Button>
          </>
        ) : chapter?.loading || !chapter ? (
          <>
            <Loader2 className="size-3.5 animate-spin" /> Loading paragraphs…
          </>
        ) : (
          <Button variant="ghost" size="xs" onClick={load}>
            Show more{remaining != null && ` (${remaining} left)`}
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
  const text = query.trim()
    ? { title: `No paragraph contains “${query.trim()}”`, body: 'The search looks in the original and the translation.' }
    : filter === 'attention'
      ? { title: 'Nothing needs attention', body: 'Every paragraph is translated and passes the checks.' }
      : filter === 'edited'
        ? { title: 'No edits yet', body: 'Paragraphs you change show up here.' }
        : filter === 'failed'
          ? { title: 'Nothing failed', body: 'The engine translated every paragraph it was given.' }
          : filter === 'corrected'
            ? { title: 'No corrections', body: 'The review pass did not change any paragraph.' }
            : { title: 'Nothing to show', body: 'This book has no paragraphs to review.' }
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
