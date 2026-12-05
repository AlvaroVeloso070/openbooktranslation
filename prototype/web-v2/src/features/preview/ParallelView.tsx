/**
 * The original and the translation side by side, paragraph by paragraph.
 *
 * Built from the book's blocks rather than from the two EPUBs: pages of two languages never line
 * up, paragraphs do. It shows the current translation, edits from Review included. It scrolls
 * instead of turning pages; the footer still shows the chapter, the paragraph and the progress.
 */
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, type Ref } from 'react'
import type { BlockOut, DocumentOut } from '@/api/types'
import { langName } from '@/lib/format'
import { stripPlaceholders } from '@/lib/placeholders'
import { cn } from '@/lib/utils'
import { RichText } from '@/features/review/RichText'
import { FONTS, type ReaderLook, type TocEntry } from './useReader'

export interface ParallelPosition {
  /** 0–1 through the book. */
  fraction: number
  chapter: number
  /** 0–1 through the current chapter. */
  withinChapter: number
  /** 1-based paragraph at the top of the view. */
  paragraph: number
  paragraphs: number
  minutesLeftInChapter: number | null
}

export interface ParallelHandle {
  goToFraction: (f: number) => void
  goToChapter: (chapter: number, within?: number) => void
  page: (direction: 1 | -1) => void
}

interface Props {
  blocks: readonly BlockOut[]
  documents: readonly DocumentOut[]
  from: string | null
  to: string
  look: ReaderLook
  /** Where to open: a chapter and how far into it. */
  start: { chapter: number; within: number } | null
  onPosition: (p: ParallelPosition) => void
  onToc: (toc: TocEntry[]) => void
  ref?: Ref<ParallelHandle>
}

const WORDS_PER_MINUTE = 230
const words = (text: string | null) => (text ? stripPlaceholders(text).split(/\s+/).filter(Boolean).length : 0)

export function ParallelView({ blocks, documents, from, to, look, start, onPosition, onToc, ref }: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const sections = useRef<(HTMLElement | null)[]>([])

  const chapters = documents.map((d) => {
    const [num, ...rest] = (d.title ?? '').split('. ')
    return {
      idx: d.idx,
      numeral: rest.length ? num : null,
      title: rest.length ? rest.join('. ') : (d.title ?? `Chapter ${d.idx + 1}`),
      label: d.title ?? `Chapter ${d.idx + 1}`,
      blocks: blocks.filter((b) => b.document_idx === d.idx),
    }
  })

  const maxScroll = () => {
    const el = scroller.current
    return el ? Math.max(1, el.scrollHeight - el.clientHeight) : 1
  }
  const sectionTop = (i: number) => sections.current[i]?.offsetTop ?? 0

  const report = useCallback(() => {
    const el = scroller.current
    if (!el) return
    const top = el.scrollTop + 96
    let chapter = 0
    sections.current.forEach((s, i) => {
      if (s && s.offsetTop <= top) chapter = i
    })
    const start = sectionTop(chapter)
    const end = chapter + 1 < sections.current.length ? sectionTop(chapter + 1) : el.scrollHeight
    const rows = [...el.querySelectorAll<HTMLElement>('[data-block]')]
    const at = Math.max(
      0,
      rows.findIndex((r) => r.offsetTop + r.offsetHeight > top),
    )
    const remaining = rows.slice(at).filter((r) => r.dataset.chapter === String(chapter))
    const left = remaining.reduce((n, r) => n + Number(r.dataset.words ?? 0), 0)
    onPosition({
      fraction: el.scrollTop / maxScroll(),
      chapter,
      withinChapter: Math.min(1, Math.max(0, (el.scrollTop - start) / Math.max(1, end - start))),
      paragraph: at + 1,
      paragraphs: rows.length,
      minutesLeftInChapter: Math.round(left / WORDS_PER_MINUTE),
    })
  }, [onPosition])

  const tocNow = useCallback(() => {
    onToc(chapters.map((c, i) => ({ label: c.label, href: `#chapter-${c.idx}`, depth: 0, fraction: Math.min(1, sectionTop(i) / maxScroll()) })))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blocks.length, onToc])

  const goToChapter = (chapter: number, within = 0) => {
    const el = scroller.current
    if (!el) return
    const startY = sectionTop(chapter)
    const end = chapter + 1 < sections.current.length ? sectionTop(chapter + 1) : el.scrollHeight
    el.scrollTo({ top: startY + within * (end - startY) })
  }

  useImperativeHandle(ref, () => ({
    goToFraction: (f) => scroller.current?.scrollTo({ top: f * maxScroll() }),
    goToChapter,
    page: (direction) => scroller.current?.scrollBy({ top: direction * scroller.current.clientHeight * 0.85, behavior: 'smooth' }),
  }))

  // Open where the other view was, then report the position and the chapter marks.
  useLayoutEffect(() => {
    if (start) goToChapter(start.chapter, start.within)
    tocNow()
    report()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Text size and spacing move everything: measure again.
  useEffect(() => {
    tocNow()
    report()
  }, [look.fontSize, look.lineHeight, look.typeface, look.margin, tocNow, report])

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const observer = new ResizeObserver(() => {
      tocNow()
      report()
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [tocNow, report])

  const font = FONTS[look.typeface] ?? FONTS.serif
  const pad = { narrow: '2rem', normal: '4rem', wide: '7rem' }[look.margin]
  const textStyle = { fontFamily: font, fontSize: `${(1.06 * look.fontSize) / 100}rem`, lineHeight: look.lineHeight }

  return (
    <div
      ref={scroller}
      onScroll={report}
      className="absolute inset-0 animate-in overflow-y-auto fade-in duration-300"
      style={{ background: look.colors.bg, color: look.colors.fg }}
    >
      <div className="mx-auto w-full max-w-[96rem]" style={{ paddingInline: pad }}>
        <div className="sticky top-0 z-10 grid grid-cols-2 gap-x-[6%] py-2 text-[0.8rem]" style={{ background: look.colors.bg, color: look.colors.muted }}>
          <span>{langName(from)} · original</span>
          <span>{langName(to)} · translation</span>
        </div>
        {chapters.map((c, i) => (
          <section
            key={c.idx}
            id={`chapter-${c.idx}`}
            ref={(el) => {
              sections.current[i] = el
            }}
            className="pb-16 pt-10"
            aria-label={c.label}
          >
            {c.numeral && (
              <p className="mb-1 tracking-[0.12em]" style={{ fontFamily: font, color: look.colors.muted, fontSize: `${(1.1 * look.fontSize) / 100}rem` }}>
                {c.numeral}
              </p>
            )}
            {c.blocks.map((b) => {
              const heading = b.kind === 'heading'
              return (
                <div
                  key={b.id}
                  data-block={b.id}
                  data-chapter={i}
                  data-words={words(b.translation ?? b.source)}
                  className={cn(
                    'group -mx-4 grid grid-cols-2 gap-x-[6%] rounded-lg px-4 transition-colors duration-150 hover:bg-[color-mix(in_oklch,currentColor_4%,transparent)]',
                    heading ? 'mb-5 py-1' : 'py-[0.45em]',
                  )}
                  style={textStyle}
                >
                  {heading ? (
                    <>
                      <h2 className="text-[1.6em] leading-tight font-normal opacity-70">
                        <RichText text={b.source} spans={b.spans} />
                      </h2>
                      <h2 className="text-[1.6em] leading-tight font-normal">{b.translation ? <RichText text={b.translation} spans={b.spans} /> : null}</h2>
                    </>
                  ) : (
                    <>
                      <p className="hyphens-auto text-pretty opacity-70" lang={from ?? undefined}>
                        <RichText text={b.source} spans={b.spans} />
                      </p>
                      {b.translation ? (
                        <p className="hyphens-auto text-pretty" lang={to}>
                          <RichText text={b.translation} spans={b.spans} />
                        </p>
                      ) : (
                        <p className="italic" style={{ color: look.colors.muted }}>
                          Not translated yet.
                        </p>
                      )}
                    </>
                  )}
                </div>
              )
            })}
          </section>
        ))}
      </div>
    </div>
  )
}
