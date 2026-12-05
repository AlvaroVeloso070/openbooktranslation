/** Opens an EPUB in a `<foliate-view>` inside `host`, and reports where the reader is. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createView, openEpub, tocWithFractions, type FoliateView } from '@/lib/foliate'
import { readerPosition, type ReaderPosition, type RelocateDetail } from '@/lib/readerLocation'
import type { ReaderPrefs } from '@/stores/settings'
// The book's pages live in sandboxed frames that cannot load the app's fonts by URL, so the
// reader typeface goes in as data.
import literataNormal from '@fontsource-variable/literata/files/literata-latin-opsz-normal.woff2?inline'
import literataItalic from '@fontsource-variable/literata/files/literata-latin-opsz-italic.woff2?inline'

export interface ReaderLook extends ReaderPrefs {
  colors: { bg: string; fg: string; muted: string; link: string }
}

export type TocEntry = { label: string; href: string; fraction: number; depth: number }

/** A comfortable line length, kept as the text grows. */
export function measure(fontSize: number): number {
  return Math.round(660 * Math.max(1, fontSize / 100))
}

export const FONTS = {
  publisher: null,
  serif: '"Literata Variable", Literata, Georgia, serif',
  sans: '-apple-system, BlinkMacSystemFont, "Inter Variable", system-ui, sans-serif',
}

/** The page's own background stays transparent: the reader draws the paper behind it. */
function css(look: ReaderLook): string {
  const font = FONTS[look.typeface]
  return `
    @font-face { font-family: "Literata Variable"; font-style: normal; font-weight: 200 900; src: url(${literataNormal}) format("woff2"); }
    @font-face { font-family: "Literata Variable"; font-style: italic; font-weight: 200 900; src: url(${literataItalic}) format("woff2"); }
    html { color-scheme: light dark; }
    html, body { background: transparent !important; color: ${look.colors.fg} !important; }
    html { font-size: ${look.fontSize}% !important; }
    body * { color: inherit !important; }
    ${font ? `body, body p, body h1, body h2, body h3, body li { font-family: ${font} !important; }` : ''}
    p, li, blockquote { line-height: ${look.lineHeight} !important; }
    a, a * { color: ${look.colors.link} !important; }
    ::selection { background: ${look.colors.link}40; }
  `
}

/**
 * Pointer and key events inside the book's frames never reach our window. Re-send the ones the
 * page listens to (idle detection, page-turn keys).
 */
function forwardEvents(doc: Document) {
  doc.addEventListener('mousemove', () => window.dispatchEvent(new MouseEvent('mousemove')))
  doc.addEventListener('keydown', (e) => {
    const copy = new KeyboardEvent('keydown', { key: e.key, metaKey: e.metaKey, ctrlKey: e.ctrlKey, cancelable: true })
    window.dispatchEvent(copy)
    if (copy.defaultPrevented) e.preventDefault()
  })
}

export function useReader(url: string | null, look: ReaderLook, startAt: number | null) {
  const hostRef = useRef<HTMLDivElement>(null)
  const viewRef = useRef<FoliateView | null>(null)
  const lookRef = useRef(look)
  useLayoutEffect(() => {
    lookRef.current = look
  }, [look])
  const [position, setPosition] = useState<ReaderPosition | null>(null)
  const [toc, setToc] = useState<TocEntry[]>([])
  const [pageCount, setPageCount] = useState(0)
  // Which file finished opening (or failed), so "loading" is simply "not this file yet".
  const [opened, setOpened] = useState<{ url: string; error: string | null } | null>(null)
  const state: 'loading' | 'ready' | 'error' = opened?.url !== url ? 'loading' : opened.error ? 'error' : 'ready'
  const error = opened?.url === url ? opened.error : null
  const [title, setTitle] = useState<string>('')

  const apply = useCallback(() => {
    const view = viewRef.current
    if (!view?.renderer) return
    const l = lookRef.current
    const margin = { narrow: '24px', normal: '44px', wide: '72px' }[l.margin]
    view.renderer.setAttribute('margin', margin)
    view.renderer.setAttribute('gap', l.margin === 'wide' ? '9%' : '6%')
    view.renderer.setAttribute('max-column-count', l.spread === 'double' ? '2' : '1')
    view.renderer.setAttribute('max-inline-size', `${measure(l.fontSize)}px`)
    view.renderer.setStyles(css(l))
  }, [])

  useEffect(() => {
    if (!url) return
    let cancelled = false
    const host = hostRef.current
    ;(async () => {
      try {
        const blob = await (await fetch(url)).blob()
        const book = await openEpub(blob)
        const view = await createView()
        if (cancelled || !host) return
        view.style.cssText = 'display:block;width:100%;height:100%'
        view.addEventListener('relocate', (e) => {
          const detail = (e as CustomEvent<RelocateDetail>).detail
          setPosition(readerPosition(detail, view.book.pageList?.length ?? 0))
        })
        view.addEventListener('load', (e) => {
          forwardEvents((e as CustomEvent<{ doc: Document }>).detail.doc)
          apply()
        })
        host.replaceChildren(view)
        viewRef.current = view
        await view.open(book)
        view.renderer.setAttribute('animated', '')
        view.renderer.setAttribute('flow', 'paginated')
        apply()
        setToc(tocWithFractions(view))
        setPageCount(book.pageList?.length ?? 0)
        const meta = book.metadata?.title
        setTitle(typeof meta === 'string' ? meta : '')
        if (startAt !== null && startAt > 0) await view.goToFraction(startAt)
        else await view.init({ showTextStart: true })
        if (!cancelled) setOpened({ url, error: null })
      } catch (cause) {
        if (!cancelled) setOpened({ url, error: cause instanceof Error ? cause.message : String(cause) })
      }
    })()
    return () => {
      cancelled = true
      const view = viewRef.current
      viewRef.current = null
      try {
        view?.close()
      } catch {
        // a view that never opened has nothing to close
      }
      view?.remove()
    }
    // `startAt` is read once per opened file, on purpose.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, apply])

  useEffect(() => apply(), [look, apply])

  return {
    hostRef,
    position,
    toc,
    pageCount,
    state,
    error,
    title,
    next: () => viewRef.current?.next(),
    prev: () => viewRef.current?.prev(),
    goLeft: () => viewRef.current?.goLeft(),
    goRight: () => viewRef.current?.goRight(),
    goTo: (href: string) => viewRef.current?.goTo(href),
    goToFraction: (f: number) => viewRef.current?.goToFraction(f),
    fraction: () => (viewRef.current?.lastLocation?.fraction ?? 0) as number,
  }
}
