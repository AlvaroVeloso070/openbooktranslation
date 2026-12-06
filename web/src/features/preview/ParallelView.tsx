/**
 * The original and the translation side by side, paragraph by paragraph.
 *
 * Built from the book's blocks rather than from the two EPUBs: pages of two languages never line
 * up, paragraphs do. It shows the current translation, edits from Review included, and scrolls
 * instead of turning pages; the footer still shows the chapter, the paragraph and the progress.
 *
 * Chapters load one at a time (`GET .../documents/{idx}/blocks`) as they come near the view, so
 * a long book opens at once. Until a chapter has loaded it holds a space of about its size, and the
 * book's fractions come from the chapters' token counts, so the progress bar does not move as
 * chapters arrive.
 */
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type Ref } from 'react'
import { useT } from '@/i18n'
import { api } from '@/lib/api/client'
import type { BlockOut, DocumentOut } from '@/lib/api/types'
import type { TocEntry } from '@/lib/foliate'
import { langName } from '@/lib/format'
import { stripPlaceholders } from '@/lib/placeholders'
import { chapterForPlace, itemAtFraction, startFractions, type ReaderPlace } from '@/lib/readerLocation'
import { cn } from '@/lib/utils'
import { parallelChapters } from './files'
import { PADDING, textStyle, type ReaderLook } from './look'
import { RichText } from '@/features/review/RichText'

export interface ParallelPosition {
  /** 0–1 through the book. */
  fraction: number
  /** Index into the view's chapters. */
  chapter: number
  /** 0–1 through the current chapter. */
  withinChapter: number
  /** 1-based paragraph at the top of the view, in the whole book. */
  paragraph: number
  paragraphs: number
  minutesLeftInChapter: number | null
}

export interface ParallelHandle {
  goToFraction: (f: number) => void
  goToChapter: (chapter: number, within?: number) => void
  page: (direction: 1 | -1) => void
  /** The place shown now, for the next layout. */
  place: () => ReaderPlace | null
}

interface Props {
  slug: string
  documents: readonly DocumentOut[]
  from: string | null
  to: string
  look: ReaderLook
  /** Where to open: the place the previous layout showed. */
  start: ReaderPlace | null
  onPosition: (p: ParallelPosition) => void
  onToc: (toc: TocEntry[]) => void
  ref?: Ref<ParallelHandle>
}

const WORDS_PER_MINUTE = 230
/** The blocks route returns at most this many blocks per call. */
const PAGE = 500
/** How far below the top the "current" line is, under the sticky language header. */
const READING_LINE = 96

const words = (text: string | null) => (text ? stripPlaceholders(text).split(/\s+/).filter(Boolean).length : 0)

type Loaded = BlockOut[] | 'loading' | 'error'

async function loadChapter(slug: string, idx: number): Promise<BlockOut[]> {
  const items: BlockOut[] = []
  for (let offset = 0; ; offset += PAGE) {
    const page = await api.blocks(slug, idx, { offset, limit: PAGE }, { toast: false })
    items.push(...page.items)
    if (!page.items.length || items.length >= page.total) return items
  }
}

export function ParallelView({ slug, documents, from, to, look, start, onPosition, onToc, ref }: Props) {
  const t = useT()
  const p = t.preview.parallel
  const chapterName = p.chapter
  const scroller = useRef<HTMLDivElement>(null)
  const sections = useRef<(HTMLElement | null)[]>([])
  const [loaded, setLoaded] = useState<Record<number, Loaded>>({})
  const loadedRef = useRef(loaded)
  // Where to go once that chapter has loaded (then it has its real height).
  const pending = useRef<{ chapter: number; within: number } | null>(null)

  const chapters = useMemo(
    () =>
      parallelChapters(documents).map((d) => {
        const [num, ...rest] = (d.title ?? '').split('. ')
        return {
          idx: d.idx,
          href: d.href,
          numeral: rest.length ? num : null,
          title: rest.length ? rest.join('. ') : (d.title ?? chapterName(d.idx + 1)),
          label: d.title ?? chapterName(d.idx + 1),
          blocks: d.blocks,
          size: d.tokens > 0 ? d.tokens : d.blocks,
        }
      }),
    [documents, chapterName],
  )
  const starts = useMemo(() => startFractions(chapters.map((c) => c.size)), [chapters])
  const blocksBefore = useMemo(() => chapters.map((_, i) => chapters.slice(0, i).reduce((n, c) => n + c.blocks, 0)), [chapters])
  const totalBlocks = chapters.reduce((n, c) => n + c.blocks, 0)

  // A chapter that arrives changes its height, and moves every chapter below it. The view keeps
  // its place by hand: the chapter at the reading line, and how far its top is from the view's.
  const anchor = useRef<{ chapter: number; offset: number } | null>(null)
  const holdPlace = useCallback(() => {
    const el = scroller.current
    if (!el || anchor.current || pending.current) return
    const line = el.scrollTop + READING_LINE
    let chapter = 0
    sections.current.forEach((s, i) => {
      if (s && i < chapters.length && s.offsetTop <= line) chapter = i
    })
    anchor.current = { chapter, offset: (sections.current[chapter]?.offsetTop ?? 0) - el.scrollTop }
  }, [chapters])

  /** Load a chapter's blocks (again, after an error, with `retry`). */
  const load = useCallback(
    (chapter: number, retry = false) => {
      const c = chapters[chapter]
      const state = c ? loadedRef.current[c.idx] : undefined
      if (!c || state === 'loading' || Array.isArray(state) || (state === 'error' && !retry)) return
      const mark = (value: Loaded) => {
        if (value !== 'loading') holdPlace()
        loadedRef.current = { ...loadedRef.current, [c.idx]: value }
        setLoaded(loadedRef.current)
      }
      mark('loading')
      loadChapter(slug, c.idx).then(
        (items) => mark(items),
        () => mark('error'),
      )
    },
    [chapters, slug, holdPlace],
  )

  const sectionTop = (i: number) => sections.current[i]?.offsetTop ?? 0
  const sectionEnd = (i: number) => {
    const el = scroller.current
    return i + 1 < chapters.length ? sectionTop(i + 1) : (el?.scrollHeight ?? 0)
  }

  /** Where the view is: the chapter at the reading line, and how far into it. */
  const where = useCallback(() => {
    const el = scroller.current
    if (!el || !chapters.length) return null
    const line = el.scrollTop + READING_LINE
    let chapter = 0
    sections.current.forEach((s, i) => {
      if (s && i < chapters.length && s.offsetTop <= line) chapter = i
    })
    const begin = sectionTop(chapter)
    const end = sectionEnd(chapter)
    const within = Math.min(1, Math.max(0, (el.scrollTop - begin) / Math.max(1, end - begin)))
    return { el, line, chapter, within }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chapters])

  const report = useCallback(() => {
    const at = where()
    if (!at) return
    const { line, chapter, within } = at
    const c = chapters[chapter]
    const rows = [...(sections.current[chapter]?.querySelectorAll<HTMLElement>('[data-block]') ?? [])]
    // Rows and sections are measured from the top of the scrolled content (the scroller is their
    // offset parent).
    const below = rows.findIndex((r) => r.offsetTop + r.offsetHeight > line)
    // Past the last row (the space after a chapter): still that row.
    const row = below < 0 ? Math.max(0, rows.length - 1) : below
    const left = rows.length ? rows.slice(row).reduce((n, r) => n + Number(r.dataset.words ?? 0), 0) : null
    const end = starts[chapter + 1] ?? 1
    onPosition({
      fraction: starts[chapter] + within * (end - starts[chapter]),
      chapter,
      withinChapter: within,
      paragraph: blocksBefore[chapter] + (rows.length ? row : 0) + 1,
      paragraphs: totalBlocks,
      minutesLeftInChapter: left === null || !c ? null : Math.round(left / WORDS_PER_MINUTE),
    })
  }, [where, chapters, starts, blocksBefore, totalBlocks, onPosition])

  const scrollToChapter = useCallback(
    (chapter: number, within: number) => {
      const el = scroller.current
      if (!el) return
      const begin = sectionTop(chapter)
      const end = sectionEnd(chapter)
      // Never past the point where the next chapter would take the reading line: the last page of
      // a chapter opens on that chapter, not on the next one.
      const y = Math.min(begin + within * (end - begin), Math.max(begin, end - el.clientHeight * 0.6))
      el.scrollTo({ top: y })
      report()
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [report],
  )

  const goToChapter = useCallback(
    (chapter: number, within = 0) => {
      const c = chapters[chapter]
      if (!c) return
      if (Array.isArray(loadedRef.current[c.idx])) {
        pending.current = null
        scrollToChapter(chapter, within)
      } else {
        pending.current = { chapter, within }
        // Show the chapter's place now; its text follows.
        scrollToChapter(chapter, 0)
        load(chapter)
      }
    },
    [chapters, load, scrollToChapter],
  )

  useImperativeHandle(ref, () => ({
    goToFraction: (f) => {
      const { index, within } = itemAtFraction(starts, f)
      goToChapter(index, within)
    },
    goToChapter,
    page: (direction) => scroller.current?.scrollBy({ top: direction * scroller.current.clientHeight * 0.85, behavior: 'smooth' }),
    place: () => {
      const at = where()
      if (!at) return null
      const end = starts[at.chapter + 1] ?? 1
      return { href: chapters[at.chapter]?.href ?? null, within: at.within, fraction: starts[at.chapter] + at.within * (end - starts[at.chapter]) }
    },
  }))

  // Open where the previous layout was.
  useLayoutEffect(() => {
    const target = start ? chapterForPlace(chapters, starts, start) : { chapter: 0, within: 0 }
    goToChapter(target.chapter, target.within)
    // Once, on purpose: later moves come from the reader.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The chapter marks come from the token counts, so they are known before anything loads.
  useEffect(() => {
    onToc(chapters.map((c, i) => ({ label: c.label, href: `#chapter-${c.idx}`, depth: 0, fraction: starts[i] })))
  }, [chapters, starts, onToc])

  // The chapters near the view (one screen ahead and behind), as the observer below says.
  const near = useRef(new Set<number>())
  // Load them, unless a jump is on its way (then the chapters it passes are not needed).
  const loadNear = useCallback(() => {
    if (pending.current) return
    for (const i of near.current) load(i)
  }, [load])

  // A chapter arrived: go to the place that waited for it, then say where the view is.
  useLayoutEffect(() => {
    const target = pending.current
    const held = anchor.current
    anchor.current = null
    if (target && Array.isArray(loaded[chapters[target.chapter]?.idx])) {
      pending.current = null
      scrollToChapter(target.chapter, target.within)
      loadNear()
    } else {
      const el = scroller.current
      const top = held && sections.current[held.chapter]?.offsetTop
      if (el && held && top != null) el.scrollTop = top - held.offset
      report()
    }
  }, [loaded, chapters, scrollToChapter, report, loadNear])

  useEffect(() => {
    const root = scroller.current
    if (!root || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const i = Number((entry.target as HTMLElement).dataset.chapterIndex)
          if (entry.isIntersecting) near.current.add(i)
          else near.current.delete(i)
        }
        loadNear()
      },
      { root, rootMargin: '100% 0px 100% 0px' },
    )
    sections.current.slice(0, chapters.length).forEach((s) => s && observer.observe(s))
    return () => observer.disconnect()
  }, [chapters, loadNear])

  // Text size and spacing move everything: measure again.
  useEffect(() => {
    report()
  }, [look.fontSize, look.lineHeight, look.typeface, look.margin, report])

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const observer = new ResizeObserver(() => report())
    observer.observe(el)
    return () => observer.disconnect()
  }, [report])

  const frame = useRef(0)
  const onScroll = () => {
    cancelAnimationFrame(frame.current)
    frame.current = requestAnimationFrame(report)
  }

  const style = textStyle(look)

  return (
    <div
      ref={scroller}
      onScroll={onScroll}
      tabIndex={0}
      role="region"
      aria-label={p.region}
      className="absolute inset-0 animate-in overflow-y-auto fade-in outline-none duration-300"
      // The view keeps its place itself when chapters arrive (see `holdPlace`).
      style={{ background: look.colors.bg, color: look.colors.fg, overflowAnchor: 'none' }}
    >
      <div className="mx-auto w-full max-w-[96rem]" style={{ paddingInline: PADDING[look.margin] }}>
        <div className="sticky top-0 z-10 grid grid-cols-2 gap-x-[6%] py-2 text-[0.8rem]" style={{ background: look.colors.bg, color: look.colors.muted }}>
          <span>{p.originalHeader(langName(from))}</span>
          <span>{p.translationHeader(langName(to))}</span>
        </div>
        {chapters.map((c, i) => {
          const state = loaded[c.idx]
          const blocks = Array.isArray(state) ? state : null
          return (
            <section
              key={c.idx}
              id={`chapter-${c.idx}`}
              data-chapter-index={i}
              ref={(el) => {
                sections.current[i] = el
              }}
              className="pt-10 pb-16"
              aria-label={c.label}
              aria-busy={!blocks}
              // Until it loads, a chapter holds about its own height.
              style={blocks ? undefined : { ...style, minHeight: `${Math.max(4, c.blocks * 4.5)}em` }}
            >
              {c.numeral && (
                <p
                  className="mb-1 tracking-[0.12em]"
                  style={{ fontFamily: style.fontFamily, color: look.colors.muted, fontSize: `${(1.1 * look.fontSize) / 100}rem` }}
                >
                  {c.numeral}
                </p>
              )}
              {state === 'error' ? (
                <p className="italic" style={{ ...style, color: look.colors.muted }}>
                  {p.chapterError}{' '}
                  <button type="button" className="underline underline-offset-4" onClick={() => load(i, true)}>
                    {t.common.retry}
                  </button>
                </p>
              ) : !blocks ? (
                <p className="sr-only">{p.loadingChapter(c.label)}</p>
              ) : (
                blocks.map((b) => <Row key={b.id} block={b} chapter={i} from={from} to={to} look={look} />)
              )}
            </section>
          )
        })}
      </div>
    </div>
  )
}

function Row({ block: b, chapter, from, to, look }: { block: BlockOut; chapter: number; from: string | null; to: string; look: ReaderLook }) {
  const p = useT().preview.parallel
  const heading = b.kind === 'heading'
  return (
    <div
      data-block={b.id}
      data-chapter={chapter}
      data-words={words(b.translation ?? b.source)}
      className={cn(
        'group -mx-4 grid grid-cols-2 gap-x-[6%] rounded-lg px-4 transition-colors duration-150 hover:bg-[color-mix(in_oklch,currentColor_4%,transparent)]',
        heading ? 'mb-5 py-1' : 'py-[0.45em]',
      )}
      style={textStyle(look)}
    >
      {heading ? (
        <>
          <h2 className="text-[1.6em] leading-tight font-normal opacity-80" lang={from ?? undefined}>
            <RichText text={b.source} spans={b.spans} />
          </h2>
          <h2 className="text-[1.6em] leading-tight font-normal" lang={to}>
            {b.translation ? <RichText text={b.translation} spans={b.spans} /> : null}
          </h2>
        </>
      ) : (
        <>
          <p className="text-pretty hyphens-auto opacity-80" lang={from ?? undefined}>
            <RichText text={b.source} spans={b.spans} />
          </p>
          {b.translation ? (
            <p className="text-pretty hyphens-auto" lang={to}>
              <RichText text={b.translation} spans={b.spans} />
            </p>
          ) : (
            <p className="italic" style={{ color: look.colors.muted }}>
              {p.notTranslated}
            </p>
          )}
        </>
      )}
    </div>
  )
}
