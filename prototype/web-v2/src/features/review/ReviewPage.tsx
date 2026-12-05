/**
 * Review: the original and the translation side by side, paragraph by paragraph.
 *
 * Problems come first: each paragraph shows what the checks found, whether it failed, and what
 * the review pass or a person changed. Select a paragraph to see the details, edit the
 * translation (formatting shows as chips), translate it again with a note for the engine, or mark
 * a finding as fine. The keyboard covers all of it.
 */
import { AlertTriangle, Check, ChevronLeft, CircleSlash, Loader2, PenLine, RotateCcw, Search, ShieldCheck, Sparkles, X } from 'lucide-react'
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'motion/react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import type { BlockOut, EngineId, FindingOut, ProjectOut } from '@/api/types'
import { Segmented } from '@/components/Segmented'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Textarea } from '@/components/ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { CHECK_LABELS, worstSeverity } from '@/lib/checks'
import { diffWords } from '@/lib/diff'
import { formatRelative, langName } from '@/lib/format'
import { chipLabel, describeProblem, missingPlaceholders, placeholder, stripPlaceholders, validate } from '@/lib/placeholders'
import { filterCounts, matchesFilter, matchesQuery, needsAttention, nextIssue, openFindings, step, type Dismissed, type ReviewFilter } from '@/lib/reviewFilter'
import { cn } from '@/lib/utils'
import { engineById, modelLabel } from '@/mocks/engines'
import { useLibrary, useProject } from '@/stores/library'
import { useReview } from '@/stores/review'
import { ChipEditor, type ChipEditorHandle } from './ChipEditor'
import { RichText } from './RichText'

const NO_DISMISSED: Dismissed = {}

export function ReviewPage() {
  const { slug } = useParams()
  const p = useProject(slug)!
  const blocks = useReview((s) => s.books[p.slug])
  return (
    <>
      <Toolbar
        title={
          <Link to={`/books/${p.slug}`} className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground">
            <ChevronLeft className="size-4" />
            <span className="font-normal">{p.title}</span>
          </Link>
        }
      >
        {blocks && <ReviewTools p={p} blocks={blocks} />}
      </Toolbar>
      {blocks ? <Review p={p} blocks={blocks} /> : <NothingToReview p={p} />}
    </>
  )
}

function NothingToReview({ p }: { p: ProjectOut }) {
  const started = p.progress.done + p.progress.edited + p.progress.failed > 0
  return (
    <div className="grid flex-1 place-items-center p-10 text-center">
      <div className="max-w-md">
        <p className="font-book text-xl text-foreground/90">{started ? `“${p.title}” has no text in this prototype` : 'Nothing to review yet'}</p>
        <p className="mt-2 text-muted-foreground">
          {started
            ? 'Review shows the original and the translation side by side. In this prototype only “Fables Retold” has real text.'
            : 'Paragraphs show up here as soon as they are translated.'}
        </p>
        <div className="mt-5 flex justify-center gap-2">
          <Button variant="outline" asChild>
            <Link to={`/books/${p.slug}`}>{started ? 'Back to the translation' : 'Translate this book'}</Link>
          </Button>
          <Button asChild>
            <Link to="/books/fables-retold/review">Review Fables Retold</Link>
          </Button>
        </div>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ toolbar

/** The toolbar and the list are siblings; they share the filter and the search. */
const useView = create<{ filter: ReviewFilter; query: string }>()(() => ({ filter: 'all', query: '' }))
const setView = (patch: Partial<{ filter: ReviewFilter; query: string }>) => useView.setState(patch)

let searchInput: HTMLInputElement | null = null

function ReviewTools({ p, blocks }: { p: ProjectOut; blocks: BlockOut[] }) {
  const { filter, query } = useView()
  const dismissed = useReview((s) => s.dismissed)
  const checking = useReview((s) => s.checking[p.slug] ?? false)
  const counts = filterCounts(blocks, dismissed)

  const runChecks = async () => {
    const result = await useReview.getState().runChecks(p.slug)
    toast.success(
      result.findings === 0
        ? `Checked ${result.checked} paragraphs. Nothing to fix.`
        : `Checked ${result.checked} paragraphs: ${result.findings} ${result.findings === 1 ? 'finding' : 'findings'} in ${result.flagged}.`,
    )
  }

  const count = (n: number) => <span className="text-[0.78rem] text-faint tabular">{n}</span>
  return (
    <>
      <Segmented
        aria-label="Show"
        value={filter}
        onValueChange={(v) => setView({ filter: v })}
        items={[
          { value: 'all', label: 'All' },
          {
            value: 'attention',
            label: (
              <>
                Needs attention{' '}
                {counts.attention > 0 && <span className="rounded-full bg-warn/20 px-1.5 text-[0.75rem] text-warn tabular">{counts.attention}</span>}
              </>
            ),
          },
          { value: 'corrected', label: <>Corrected {count(counts.corrected)}</> },
          { value: 'edited', label: <>Edited {count(counts.edited)}</> },
        ]}
      />
      <label className="relative ml-1.5 flex items-center">
        <Search className="pointer-events-none absolute left-2 size-3.5 text-faint" />
        <input
          ref={(el) => {
            searchInput = el
          }}
          value={query}
          onChange={(e) => setView({ query: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setView({ query: '' })
              e.currentTarget.blur()
            }
          }}
          placeholder="Search"
          aria-label="Search the text"
          className="h-7 w-44 rounded-md bg-foreground/[0.05] pl-7 pr-6 text-[0.88rem] outline-none transition-[width,background-color] placeholder:text-faint focus:w-56 focus:bg-foreground/[0.07] focus-visible:ring-2 focus-visible:ring-ring"
        />
        {query && (
          <button
            type="button"
            aria-label="Clear the search"
            onClick={() => setView({ query: '' })}
            className="absolute right-1.5 text-faint hover:text-foreground"
          >
            <X className="size-3.5" />
          </button>
        )}
      </label>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="ghost" size="sm" onClick={runChecks} disabled={checking}>
            {checking ? <Loader2 className="animate-spin" /> : <ShieldCheck />} {checking ? 'Checking…' : 'Run checks'}
          </Button>
        </TooltipTrigger>
        <TooltipContent>Check formatting, length, untranslated text, the glossary and stray markup again</TooltipContent>
      </Tooltip>
    </>
  )
}

// ------------------------------------------------------------------ the list

function Review({ p, blocks }: { p: ProjectOut; blocks: BlockOut[] }) {
  const { filter, query } = useView()
  const dismissed = useReview((s) => s.dismissed) ?? NO_DISMISSED
  const busy = useReview((s) => s.busy)
  const running = useLibrary((s) => s.runs[p.slug]?.status === 'running')
  const reduce = useReducedMotion()

  const [selected, setSelected] = useState<string | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [diffFor, setDiffFor] = useState<string | null>(null)
  const [askFor, setAskFor] = useState<string | null>(null)
  const [activeChapter, setActiveChapter] = useState(0)
  const scroller = useRef<HTMLDivElement>(null)
  const sections = useRef(new Map<number, HTMLElement>())

  // The selected paragraph stays in the list until the selection moves, even when a fix makes it
  // leave the filter, so it does not vanish under the cursor.
  const visible = useMemo(
    () => blocks.filter((b) => (matchesFilter(b, filter, dismissed) && matchesQuery(b, query)) || b.id === selected),
    [blocks, filter, query, dismissed, selected],
  )
  const ids = useMemo(() => visible.map((b) => b.id), [visible])
  const chapters = useMemo(() => {
    const groups = p.documents.map((d) => ({ idx: d.idx, title: d.title ?? `Chapter ${d.idx + 1}`, blocks: [] as BlockOut[] }))
    for (const b of visible) groups[b.document_idx]?.blocks.push(b)
    return groups
  }, [p.documents, visible])

  const select = (id: string | null) => {
    setSelected(id)
    setAskFor(null)
    if (id !== editing) setEditing(null)
  }

  useEffect(() => {
    if (!selected) return
    document.getElementById(`block-${selected}`)?.scrollIntoView({ block: 'nearest', behavior: reduce ? 'auto' : 'smooth' })
  }, [selected, reduce])

  const retranslate = async (b: BlockOut, note?: string) => {
    setAskFor(null)
    if (running) {
      toast.error('Pause the translation to retranslate single paragraphs.')
      return
    }
    const before = b
    const beforeDismissed = dismissed[b.id]
    const result = await useReview.getState().retranslate(p.slug, b.id, { engine: p.engine.id, model: p.engine.model, note })
    if (result === 'same') toast('The engine gave the same translation again.')
    else toast.success('Translated again', { action: { label: 'Undo', onClick: () => useReview.getState().restore(p.slug, before, beforeDismissed) } })
  }

  const save = (b: BlockOut, text: string) => {
    const before = b
    const beforeDismissed = dismissed[b.id]
    useReview.getState().save(p.slug, b.id, text)
    setEditing(null)
    toast.success('Edit saved', { action: { label: 'Undo', onClick: () => useReview.getState().restore(p.slug, before, beforeDismissed) } })
  }

  const dismiss = (b: BlockOut, f: FindingOut) => {
    useReview.getState().dismiss(b.id, f.check)
    toast(`Marked “${CHECK_LABELS[f.check]}” as fine`, {
      action: {
        label: 'Undo',
        onClick: () => useReview.getState().restore(p.slug, b, dismissed[b.id] ?? []),
      },
    })
  }

  // Keyboard: J/K or arrows move, Enter edits, ⌥R retranslates, N jumps to the next issue.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement
      if (editing || e.metaKey || e.ctrlKey) return
      if (target.closest('input, textarea, [contenteditable="true"], [role="dialog"], [role="menu"], [role="listbox"]')) return
      const current = blocks.find((b) => b.id === selected)
      const key = e.key.toLowerCase()
      if (e.altKey && e.code === 'KeyR') {
        e.preventDefault()
        if (!current || busy[current.id]) return
        if (current.status === 'edited') setAskFor(current.id)
        else void retranslate(current)
        return
      }
      if (e.altKey) return
      if (key === 'j' || e.key === 'ArrowDown') select(step(ids, selected, 1))
      else if (key === 'k' || e.key === 'ArrowUp') select(step(ids, selected, -1))
      else if (key === 'n') select(nextIssue(visible, selected, e.shiftKey ? -1 : 1, dismissed))
      else if ((e.key === 'Enter' || key === 'e') && current && !busy[current.id]) setEditing(current.id)
      else if (e.key === 'Escape') select(null)
      else if (e.key === '/') searchInput?.focus()
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // Which chapter the list is in, for the chapter rail.
  const onScroll = () => {
    if (!scroller.current) return
    const top = scroller.current.getBoundingClientRect().top + 72
    const shownIdx = [...sections.current.keys()].sort((a, b) => a - b)
    let active = shownIdx[0] ?? 0
    for (const idx of shownIdx) if (sections.current.get(idx)!.getBoundingClientRect().top <= top) active = idx
    setActiveChapter(active)
  }
  // A filter can leave the list too short to scroll: follow it anyway.
  useLayoutEffect(onScroll, [visible])

  const goToChapter = (idx: number) => {
    setActiveChapter(idx)
    sections.current.get(idx)?.scrollIntoView({ block: 'start', behavior: reduce ? 'auto' : 'smooth' })
  }

  const counts = filterCounts(blocks, dismissed)
  const shown = chapters.filter((c) => c.blocks.length > 0)

  return (
    <>
      <div className="flex min-h-0 flex-1">
        <ChapterRail p={p} blocks={blocks} dismissed={dismissed} active={activeChapter} onPick={goToChapter} />
        <div ref={scroller} onScroll={onScroll} className="min-w-0 flex-1 overflow-y-auto" onClick={(e) => e.target === e.currentTarget && select(null)}>
          <div className="mx-auto max-w-[74rem] px-10 pb-24">
            <div className="sticky top-0 z-20 -mx-10 grid grid-cols-2 gap-x-12 border-b border-border/70 bg-background px-10 py-2.5 text-[0.8rem] text-faint">
              <span>Original · {langName(p.source_language)}</span>
              <span>Translation · {langName(p.target_language)}</span>
            </div>
            <LayoutGroup>
              <AnimatePresence initial={false} mode="popLayout">
                {shown.map((c) => (
                  <motion.section
                    key={c.idx}
                    layout="position"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.18 }}
                    ref={(el: HTMLElement | null) => {
                      if (el) sections.current.set(c.idx, el)
                      else sections.current.delete(c.idx)
                    }}
                    className="scroll-mt-12 pt-8"
                    aria-label={c.title}
                  >
                    <h2 className="mb-1 flex items-center gap-3 text-[0.8rem] font-medium text-faint">
                      {c.title}
                      <span className="h-px flex-1 bg-border/70" />
                    </h2>
                    <AnimatePresence initial={false} mode="popLayout">
                      {c.blocks.map((b) => (
                        <BlockRow
                          key={b.id}
                          p={p}
                          b={b}
                          dismissed={dismissed[b.id]}
                          selected={selected === b.id}
                          editing={editing === b.id}
                          busy={busy[b.id] ?? false}
                          diff={diffFor === b.id}
                          asking={askFor === b.id}
                          running={running}
                          onSelect={() => select(b.id)}
                          onEdit={() => setEditing(b.id)}
                          onCancel={() => setEditing(null)}
                          onSave={(text) => save(b, text)}
                          onRetranslate={(note) => retranslate(b, note)}
                          onAsk={(open) => setAskFor(open ? b.id : null)}
                          onDiff={() => setDiffFor(diffFor === b.id ? null : b.id)}
                          onDismiss={(f) => dismiss(b, f)}
                        />
                      ))}
                    </AnimatePresence>
                  </motion.section>
                ))}
              </AnimatePresence>
            </LayoutGroup>
            {shown.length === 0 && <EmptyList filter={filter} query={query} />}
          </div>
        </div>
      </div>
      <footer className="flex h-8 shrink-0 items-center gap-4 border-t border-border/70 px-5 text-[0.8rem] text-faint">
        <span className="tabular">
          {visible.length === blocks.length ? `${blocks.length} paragraphs` : `Showing ${visible.length} of ${blocks.length} paragraphs`}
          {counts.attention > 0 && ` · ${counts.attention} need attention`}
        </span>
        <span className="ml-auto flex items-center gap-3">
          <Hint keys={['J', 'K']}>move</Hint>
          <Hint keys={['N']}>next issue</Hint>
          <Hint keys={['↵']}>edit</Hint>
          <Hint keys={['⌥R']}>retranslate</Hint>
        </span>
      </footer>
    </>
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

function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        'inline-flex h-[1.15rem] min-w-[1.15rem] items-center justify-center rounded-[4px] bg-foreground/[0.07] px-1 font-sans text-[0.72rem] text-muted-foreground',
        className,
      )}
    >
      {children}
    </kbd>
  )
}

function EmptyList({ filter, query }: { filter: ReviewFilter; query: string }) {
  const text = query.trim()
    ? { title: `No paragraph contains “${query.trim()}”`, body: 'The search looks in the original and the translation.' }
    : filter === 'attention'
      ? { title: 'Nothing needs attention', body: 'Every paragraph is translated and passes the checks.' }
      : filter === 'edited'
        ? { title: 'No edits yet', body: 'Paragraphs you change show up here.' }
        : { title: 'No corrections', body: 'The review pass did not change any paragraph.' }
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

// ------------------------------------------------------------------ chapter rail

function ChapterRail({
  p,
  blocks,
  dismissed,
  active,
  onPick,
}: {
  p: ProjectOut
  blocks: BlockOut[]
  dismissed: Dismissed
  active: number
  onPick: (idx: number) => void
}) {
  const translated = blocks.filter((b) => b.status === 'done' || b.status === 'edited').length
  return (
    <nav aria-label="Chapters" className="flex w-60 shrink-0 flex-col border-r border-border/70">
      <div className="px-4 pb-3 pt-4">
        <p className="text-[0.8rem] text-faint">
          <span className="text-muted-foreground tabular">{translated}</span> of <span className="tabular">{blocks.length}</span> paragraphs translated
        </p>
        <div className="mt-2 h-[3px] overflow-hidden rounded-full bg-foreground/[0.07]">
          <motion.div className="h-full rounded-full bg-primary/70" initial={false} animate={{ width: `${(translated / blocks.length) * 100}%` }} />
        </div>
      </div>
      <div className="flex-1 space-y-px overflow-y-auto px-2 pb-4">
        {p.documents.map((d) => {
          const own = blocks.filter((b) => b.document_idx === d.idx)
          const issues = own.filter((b) => needsAttention(b, dismissed)).length
          const [num, ...rest] = (d.title ?? '').split('. ')
          const title = rest.length ? rest.join('. ') : d.title
          return (
            <button
              key={d.idx}
              type="button"
              onClick={() => onPick(d.idx)}
              aria-current={active === d.idx ? 'location' : undefined}
              className={cn(
                'relative flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left text-[0.88rem] transition-colors',
                active === d.idx ? 'text-foreground' : 'text-foreground/70 hover:text-foreground',
              )}
            >
              {active === d.idx && (
                <motion.span
                  layoutId="review-chapter"
                  className="absolute inset-0 rounded-md bg-foreground/[0.06]"
                  transition={{ type: 'spring', stiffness: 500, damping: 40 }}
                />
              )}
              {rest.length > 0 && <span className="relative w-7 shrink-0 font-book text-faint">{num}</span>}
              <span className="relative min-w-0 flex-1 leading-snug">{title}</span>
              <span className="relative mt-px shrink-0">
                {issues > 0 ? (
                  <span className="inline-flex items-center gap-1 text-[0.78rem] text-warn tabular">
                    <span className="size-1.5 rounded-full bg-warn" />
                    {issues}
                  </span>
                ) : (
                  <Check className="size-3.5 text-faint/70" aria-label="Nothing to fix" />
                )}
              </span>
            </button>
          )
        })}
      </div>
    </nav>
  )
}

// ------------------------------------------------------------------ one paragraph

interface RowProps {
  p: ProjectOut
  b: BlockOut
  dismissed: readonly string[] | undefined
  selected: boolean
  editing: boolean
  busy: boolean
  diff: boolean
  asking: boolean
  running: boolean
  onSelect: () => void
  onEdit: () => void
  onCancel: () => void
  onSave: (text: string) => void
  onRetranslate: (note?: string) => void
  onAsk: (open: boolean) => void
  onDiff: () => void
  onDismiss: (f: FindingOut) => void
}

function BlockRow(props: RowProps) {
  const { b, selected, editing, busy, diff } = props
  const findings = openFindings(b, props.dismissed ? { [b.id]: props.dismissed as FindingOut['check'][] } : {})
  const severity = b.status === 'failed' ? 'error' : worstSeverity(findings)
  const heading = b.kind === 'heading'
  const text = cn('font-book leading-[1.7]', heading ? 'text-[1.08rem] font-medium' : 'text-[1.01rem]')

  return (
    <motion.article
      layout="position"
      id={`block-${b.id}`}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, transition: { duration: 0.12 } }}
      transition={{ type: 'spring', stiffness: 500, damping: 42 }}
      onClick={() => !selected && props.onSelect()}
      aria-current={selected || undefined}
      className={cn(
        'relative -mx-4 grid scroll-mt-14 scroll-mb-12 grid-cols-2 gap-x-12 rounded-[10px] px-4 py-3 transition-[background-color,box-shadow] duration-200',
        selected ? 'bg-card shadow-soft ring-1 ring-border' : 'cursor-default hover:bg-foreground/[0.025]',
      )}
    >
      {(severity || b.status === 'edited') && (
        <span
          aria-hidden
          className={cn(
            'absolute bottom-3.5 left-1 top-3.5 w-[2.5px] rounded-full',
            severity === 'error' ? 'bg-destructive' : severity === 'warning' ? 'bg-warn' : severity === 'info' ? 'bg-faint' : 'bg-primary/60',
          )}
        />
      )}
      <div className={cn(text, 'text-muted-foreground')}>
        <RichText text={b.source} spans={b.spans} />
      </div>
      <div className="min-w-0">
        {editing ? (
          <EditPane b={b} onCancel={props.onCancel} onSave={props.onSave} className={text} />
        ) : busy ? (
          <div className={cn(text, 'animate-breathe text-foreground/80')}>
            {b.translation ? <RichText text={b.translation} spans={b.spans} /> : <span className="text-faint">Translating…</span>}
          </div>
        ) : b.translation == null ? (
          <p className={cn(text, 'italic text-faint')}>Not translated</p>
        ) : diff && b.revision ? (
          <Diff before={b.revision.old_text} after={b.translation} className={text} />
        ) : (
          <div className={cn(text, 'text-foreground')}>
            <RichText text={b.translation} spans={b.spans} />
          </div>
        )}
        {!selected && <Tags b={b} findings={findings} />}
        <AnimatePresence initial={false}>
          {selected && !editing && (
            <motion.div
              key="details"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="overflow-hidden"
            >
              <Details {...props} findings={findings} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.article>
  )
}

function Tags({ b, findings }: { b: BlockOut; findings: FindingOut[] }) {
  const tags: ReactNode[] = []
  if (b.status === 'failed')
    tags.push(
      <span key="failed" className="text-destructive">
        <CircleSlash /> Failed
      </span>,
    )
  for (const f of findings.filter((f, i) => findings.findIndex((g) => g.check === f.check) === i))
    tags.push(
      <span key={f.id} className={f.severity === 'error' ? 'text-destructive' : 'text-warn'}>
        <AlertTriangle /> {CHECK_LABELS[f.check]}
      </span>,
    )
  if (b.revision)
    tags.push(
      <span key="rev" className="text-muted-foreground">
        <Sparkles /> Corrected
      </span>,
    )
  if (b.status === 'edited')
    tags.push(
      <span key="edit" className="text-primary">
        <PenLine /> Edited
      </span>,
    )
  if (tags.length === 0) return null
  return (
    <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[0.8rem] [&>span]:inline-flex [&>span]:items-center [&>span]:gap-1 [&_svg]:size-3">{tags}</div>
  )
}

function Details(props: RowProps & { findings: FindingOut[] }) {
  const { p, b, findings, busy, diff, running } = props
  const engine = (b.engine ?? p.engine.id) as EngineId
  return (
    <div className="mt-3 space-y-2 border-t border-border/70 pt-3 text-[0.88rem]">
      {b.status === 'failed' && (
        <Note icon={<CircleSlash className="text-destructive" />} label="Not translated">
          {b.error}
        </Note>
      )}
      {findings.map((f) => (
        <Note
          key={f.id}
          icon={<AlertTriangle className={f.severity === 'error' ? 'text-destructive' : 'text-warn'} />}
          label={CHECK_LABELS[f.check]}
          action={
            <Button variant="ghost" size="xs" onClick={() => props.onDismiss(f)}>
              Mark as fine
            </Button>
          }
        >
          {f.message}
        </Note>
      ))}
      {b.revision && (
        <Note
          icon={<Sparkles className="text-muted-foreground" />}
          label="Corrected by the review"
          action={
            <Button variant="ghost" size="xs" onClick={props.onDiff} aria-pressed={diff}>
              {diff ? 'Hide changes' : 'Show changes'}
            </Button>
          }
        >
          {formatRelative(b.revision.created_at)}
        </Note>
      )}
      {b.status === 'edited' && (
        <Note icon={<PenLine className="text-primary" />} label="Edited by you">
          {b.updated_at ? formatRelative(b.updated_at) : null}
        </Note>
      )}

      <div className="flex items-center gap-1.5 pt-1.5">
        <Button size="sm" variant={b.status === 'failed' ? 'outline' : 'secondary'} onClick={props.onEdit} disabled={busy}>
          <PenLine /> Edit <Kbd className="ml-1 bg-transparent">↵</Kbd>
        </Button>
        <RetranslateButton {...props} />
        <span className="ml-auto truncate text-[0.8rem] text-faint">
          {busy
            ? 'Translating…'
            : running
              ? 'Pause the translation to retranslate'
              : `${engineById(engine).display_name} ${modelLabel(engine, b.model ?? p.engine.model)}`}
        </span>
      </div>
    </div>
  )
}

function Note({ icon, label, action, children }: { icon: ReactNode; label: string; action?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex items-start gap-2.5">
      <span className="mt-[3px] [&_svg]:size-3.5">{icon}</span>
      <p className="min-w-0 flex-1 leading-snug">
        <span className="font-medium text-foreground/90">{label}</span>
        {children && <span className="text-muted-foreground"> · {children}</span>}
      </p>
      {action && <span className="-my-0.5 shrink-0">{action}</span>}
    </div>
  )
}

function RetranslateButton({ b, busy, asking, running, onAsk, onRetranslate }: RowProps) {
  const [note, setNote] = useState('')
  const failed = b.status === 'failed'
  return (
    <Popover open={asking} onOpenChange={onAsk}>
      <PopoverTrigger asChild>
        <Button size="sm" variant={failed ? 'default' : 'ghost'} disabled={busy || running}>
          {busy ? <Loader2 className="animate-spin" /> : <RotateCcw />} {failed ? 'Translate again' : 'Retranslate'}
          <Kbd className={cn('ml-1', failed ? 'bg-primary-foreground/15 text-primary-foreground' : 'bg-transparent')}>⌥R</Kbd>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 p-3">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            onRetranslate(note.trim() || undefined)
            setNote('')
          }}
        >
          <label htmlFor={`note-${b.id}`} className="text-[0.88rem] font-medium">
            Note for the engine
          </label>
          <Textarea
            id={`note-${b.id}`}
            autoFocus
            value={note}
            onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit()
            }}
            placeholder="Optional. For example: keep the dialogue informal."
            className="mt-1.5 min-h-16 text-[0.88rem]"
          />
          {b.status === 'edited' && <p className="mt-2 text-[0.82rem] text-warn">This replaces your edit.</p>}
          <div className="mt-3 flex justify-end gap-1.5">
            <Button type="button" variant="ghost" size="sm" onClick={() => onAsk(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm">
              {b.status === 'edited' ? 'Replace my edit' : 'Retranslate'}
            </Button>
          </div>
        </form>
      </PopoverContent>
    </Popover>
  )
}

function EditPane({ b, onCancel, onSave, className }: { b: BlockOut; onCancel: () => void; onSave: (text: string) => void; className: string }) {
  const initial = b.translation ?? b.source
  const [draft, setDraft] = useState(initial)
  const editor = useRef<ChipEditorHandle>(null)
  const problems = validate(draft, b.spans)
  const missing = missingPlaceholders(draft, b.spans)
  // Missing markers get their own row with buttons; other problems are listed once each.
  const others = [...new Set(problems.filter((pr) => pr.kind !== 'missing').map((pr) => describeProblem(pr, b.spans)))]
  const unchanged = draft === b.translation
  const save = () => {
    if (problems.length === 0 && !unchanged && draft.trim()) onSave(draft)
  }
  useEffect(() => editor.current?.focus(), [])
  return (
    <div>
      <div
        className={cn('-mx-2.5 -my-1.5 rounded-lg bg-background px-2.5 py-1.5 ring-1 ring-ring/70 ring-offset-0', problems.length > 0 && 'ring-destructive/70')}
      >
        <ChipEditor
          ref={editor}
          value={initial}
          spans={b.spans}
          label="Translation"
          describedBy={problems.length ? `problems-${b.id}` : undefined}
          invalid={problems.length > 0}
          onChange={setDraft}
          onSubmit={save}
          onCancel={onCancel}
          className={className}
        />
      </div>
      {b.translation == null && <p className="mt-3 text-[0.82rem] text-faint">Starting from the original text.</p>}
      <AnimatePresence initial={false}>
        {missing.length > 0 && (
          <motion.div
            key="missing"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            className="overflow-hidden"
          >
            <p id={`problems-${b.id}`} className="flex flex-wrap items-center gap-x-1 gap-y-1.5 pt-3 text-[0.85rem] text-destructive">
              <span className="mr-1">Missing formatting. Click to put it back at the cursor:</span>
              <span className="inline-flex gap-1 text-[1.2rem]">
                {missing.map((m) => {
                  const label = chipLabel(m.kind, m.n, b.spans)
                  return (
                    <button
                      key={`${m.kind}${m.n}`}
                      type="button"
                      title={label.title}
                      aria-label={`Insert ${label.description}`}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => editor.current?.insert(placeholder(m.kind, m.n))}
                      className={cn('chip', `chip-${m.kind}`)}
                    >
                      {label.text}
                    </button>
                  )
                })}
              </span>
            </p>
          </motion.div>
        )}
        {others.length > 0 && (
          <motion.ul
            key="others"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            className="overflow-hidden text-[0.85rem] text-destructive"
          >
            {others.map((text) => (
              <li key={text} className="pt-2">
                {text}
              </li>
            ))}
          </motion.ul>
        )}
      </AnimatePresence>
      <div className="mt-3 flex items-center gap-1.5">
        <span className="mr-auto text-[0.8rem] text-faint">
          {b.spans.length > 0 ? 'Formatting shows as chips. Drag one to move it.' : 'Plain text: no formatting in this paragraph.'}
        </span>
        <Button variant="ghost" size="sm" onClick={onCancel}>
          Cancel <Kbd className="ml-1 bg-transparent">esc</Kbd>
        </Button>
        <Button size="sm" onClick={save} disabled={problems.length > 0 || unchanged || !draft.trim()}>
          Save <Kbd className="ml-1 bg-primary-foreground/15 text-primary-foreground">⌘↵</Kbd>
        </Button>
      </div>
    </div>
  )
}

function Diff({ before, after, className }: { before: string; after: string; className: string }) {
  const parts = diffWords(stripPlaceholders(before), stripPlaceholders(after))
  return (
    <p className={cn(className, 'text-foreground')}>
      {parts.map((part, i) =>
        part.kind === 'same' ? (
          <span key={i}>{part.text}</span>
        ) : part.kind === 'removed' ? (
          <del key={i} className="mx-px rounded-[3px] bg-destructive/12 box-decoration-clone px-[2px] text-destructive/90 decoration-destructive/40">
            {part.text}
          </del>
        ) : (
          <ins key={i} className="mx-px rounded-[3px] bg-ok/15 box-decoration-clone px-[2px] text-ok no-underline">
            {part.text}
          </ins>
        ),
      )}
    </p>
  )
}
