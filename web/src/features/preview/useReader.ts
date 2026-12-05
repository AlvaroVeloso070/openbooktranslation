/** Opens an EPUB in foliate's paginator inside `host`, and reports where the reader is. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { BookReader, openEpub, type BookLocation, type TocEntry } from '@/lib/foliate'
import { readerPosition, type ReaderPlace, type ReaderPosition } from '@/lib/readerLocation'
import { bookCss, MARGINS, measure, type ReaderLook } from './look'

/**
 * Pointer and key events inside the book's frames never reach our window. Re-send the ones the
 * reader listens to (idle detection, page-turn keys).
 */
function forwardEvents(doc: Document) {
  doc.addEventListener('mousemove', () => window.dispatchEvent(new MouseEvent('mousemove')))
  doc.addEventListener('keydown', (e) => {
    const copy = new KeyboardEvent('keydown', { key: e.key, metaKey: e.metaKey, ctrlKey: e.ctrlKey, altKey: e.altKey, cancelable: true })
    window.dispatchEvent(copy)
    if (copy.defaultPrevented) e.preventDefault()
  })
}

export function placeOf(location: BookLocation | null): ReaderPlace | null {
  if (!location) return null
  return { href: location.sectionId, within: location.withinSection, fraction: location.fraction ?? 0 }
}

export type ReaderState = 'loading' | 'ready' | 'error'

/**
 * The EPUB at `url` (null: none), set with `look`. `start` is read once per file: where to open it
 * (the place the previous layout showed), else the start of the text.
 */
export function useReader(url: string | null, look: ReaderLook, start: ReaderPlace | null) {
  const hostRef = useRef<HTMLDivElement>(null)
  const readerRef = useRef<BookReader | null>(null)
  const lookRef = useRef(look)
  const startRef = useRef(start)
  useLayoutEffect(() => {
    lookRef.current = look
    startRef.current = start
  }, [look, start])
  const [position, setPosition] = useState<ReaderPosition | null>(null)
  const [toc, setToc] = useState<TocEntry[]>([])
  const [pageCount, setPageCount] = useState(0)
  // Which file finished opening (or failed), so "loading" is simply "not this file yet".
  const [opened, setOpened] = useState<{ url: string; error: string | null; title: string } | null>(null)
  const state: ReaderState = opened?.url !== url ? 'loading' : opened.error ? 'error' : 'ready'
  const error = opened?.url === url ? opened.error : null

  const apply = useCallback(() => {
    const element = readerRef.current?.element
    if (!element) return
    const l = lookRef.current
    element.setAttribute('margin', `${MARGINS[l.margin]}px`)
    element.setAttribute('gap', l.margin === 'wide' ? '9%' : '6%')
    element.setAttribute('max-column-count', l.spread === 'double' ? '2' : '1')
    element.setAttribute('max-inline-size', `${measure(l.fontSize)}px`)
    element.setStyles(bookCss(l))
  }, [])

  useEffect(() => {
    if (!url) return
    let cancelled = false
    const host = hostRef.current
    ;(async () => {
      try {
        const response = await fetch(url)
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        const book = await openEpub(await response.blob())
        const reader = await BookReader.create(book, {
          relocate: (location) => {
            if (!cancelled) setPosition(readerPosition(location, book.pageList?.length ?? 0))
          },
          load: (doc) => {
            forwardEvents(doc)
            apply()
          },
        })
        if (cancelled || !host) {
          reader.destroy()
          return
        }
        reader.element.style.cssText = 'display:block;width:100%;height:100%'
        host.replaceChildren(reader.element)
        readerRef.current = reader
        reader.element.setAttribute('animated', '')
        reader.element.setAttribute('flow', 'paginated')
        apply()
        setToc(reader.toc())
        setPageCount(book.pageList?.length ?? 0)
        const place = startRef.current
        const placed = place?.href ? await reader.goToSection(place.href, place.within) : false
        if (!placed) {
          if (place && place.fraction > 0) await reader.goToFraction(place.fraction)
          else await reader.goToTextStart()
        }
        const meta = book.metadata?.title
        if (!cancelled) setOpened({ url, error: null, title: typeof meta === 'string' ? meta : '' })
      } catch (cause) {
        if (!cancelled) setOpened({ url, error: cause instanceof Error ? cause.message : String(cause), title: '' })
      }
    })()
    return () => {
      cancelled = true
      const reader = readerRef.current
      readerRef.current = null
      reader?.destroy()
      setPosition(null)
    }
  }, [url, apply])

  useEffect(() => apply(), [look, apply])

  return {
    hostRef,
    position,
    toc: url ? toc : [],
    pageCount,
    state,
    error,
    title: opened?.url === url ? opened.title : '',
    /** The place shown now, for the next layout. */
    place: () => placeOf(readerRef.current?.last ?? null),
    goLeft: () => void readerRef.current?.goLeft(),
    goRight: () => void readerRef.current?.goRight(),
    goTo: (href: string) => void readerRef.current?.goTo(href),
    goToFraction: (f: number) => void readerRef.current?.goToFraction(f),
  }
}
