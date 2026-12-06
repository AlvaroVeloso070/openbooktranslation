/**
 * A text or Markdown file (the original, or an export), shown as plain text in the reader's
 * colours and text settings. It scrolls; the footer shows how far through it the view is.
 */
import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react'
import { useT } from '@/i18n'
import { PADDING, measure, textStyle, type ReaderLook } from './look'

export interface TextHandle {
  goToFraction: (f: number) => void
  page: (direction: 1 | -1) => void
  fraction: () => number
}

interface Props {
  url: string
  label: string
  look: ReaderLook
  /** 0–1: where to open. */
  start: number
  onFraction: (f: number) => void
  ref?: Ref<TextHandle>
}

type Loaded = { url: string; text: string | null; error: string | null }

export function TextView({ url, label, look, start, onFraction, ref }: Props) {
  const t = useT()
  const scroller = useRef<HTMLDivElement>(null)
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const current = loaded?.url === url ? loaded : null

  useEffect(() => {
    let cancelled = false
    fetch(url)
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        return response.text()
      })
      .then(
        (text) => !cancelled && setLoaded({ url, text, error: null }),
        (cause: unknown) => !cancelled && setLoaded({ url, text: null, error: cause instanceof Error ? cause.message : String(cause) }),
      )
    return () => {
      cancelled = true
    }
  }, [url])

  const fraction = () => {
    const el = scroller.current
    if (!el) return 0
    const max = el.scrollHeight - el.clientHeight
    return max > 0 ? el.scrollTop / max : 0
  }
  const goToFraction = (f: number) => {
    const el = scroller.current
    if (el) el.scrollTo({ top: f * Math.max(0, el.scrollHeight - el.clientHeight) })
  }

  useImperativeHandle(ref, () => ({
    goToFraction,
    page: (direction) => scroller.current?.scrollBy({ top: direction * scroller.current.clientHeight * 0.85, behavior: 'smooth' }),
    fraction,
  }))

  // Open where the previous view was, once the text is in.
  const hasText = current?.text != null
  const startRef = useRef(start)
  useEffect(() => {
    if (!hasText) return
    goToFraction(startRef.current)
    onFraction(fraction())
    // Once per file.
  }, [hasText]) // eslint-disable-line react-hooks/exhaustive-deps

  if (current?.error) return <p className="absolute inset-0 grid place-items-center text-destructive">{t.preview.text.couldNotOpen(current.error)}</p>

  return (
    <div
      ref={scroller}
      onScroll={() => onFraction(fraction())}
      tabIndex={0}
      role="region"
      aria-label={label}
      aria-busy={!current}
      className="absolute inset-0 overflow-y-auto outline-none"
      style={{ background: look.colors.bg, color: look.colors.fg }}
    >
      <div
        className="mx-auto py-10 break-words whitespace-pre-wrap"
        style={{ ...textStyle(look), maxWidth: measure(look.fontSize), paddingInline: PADDING[look.margin], boxSizing: 'content-box' }}
      >
        {current?.text ?? ''}
      </div>
    </div>
  )
}
