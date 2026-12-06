/**
 * Where the reader is, and how to keep the place when the layout changes.
 *
 * `readerPosition` turns foliate's reading position (`BookReader` in `foliate.ts`, after
 * `<foliate-view>`'s `relocate`) into what the reader's footer shows. Page numbers come from the
 * book's page list when it has one (the e-reader export adds a synthetic one, as print books carry
 * real ones). Without a page list, foliate's "locations" (about 1,500 bytes of text each) stand in
 * for pages, as Kindle does.
 *
 * A {@link ReaderPlace} is what the views hand to each other when the layout changes: the chapter
 * file and how far into it, which both the EPUB views (a section's path) and the side-by-side view
 * (a document's `href`, the same path) understand, with the fraction of the book as the fallback.
 */
import { getT } from '@/i18n'

export interface RelocateDetail {
  fraction?: number
  location?: { current: number; next?: number; total: number }
  time?: { section: number; total: number }
  tocItem?: { label?: string; href?: string } | null
  pageItem?: { label?: string } | null
}

export interface ReaderPosition {
  /** The page shown, e.g. "12" (or a roman numeral from a print page list), or null. */
  page: string | null
  pageTotal: number | null
  /** Where the numbers come from, for the tooltip. */
  pageSource: 'page-list' | 'location' | null
  /** 0–100. */
  percent: number
  chapter: string | null
  /** Rounded minutes, or null when unknown. */
  minutesLeftInChapter: number | null
  minutesLeftInBook: number | null
}

export function readerPosition(detail: RelocateDetail, pageListLength: number): ReaderPosition {
  const fraction = clamp(detail.fraction ?? 0, 0, 1)
  let page: string | null = null
  let pageTotal: number | null = null
  let pageSource: ReaderPosition['pageSource'] = null
  const label = detail.pageItem?.label?.trim()
  if (pageListLength > 0 && label) {
    page = label
    pageTotal = pageListLength
    pageSource = 'page-list'
  } else if (detail.location && detail.location.total > 0) {
    page = String(detail.location.current + 1)
    pageTotal = detail.location.total
    pageSource = 'location'
  }
  return {
    page,
    pageTotal,
    pageSource,
    percent: Math.round(fraction * 1000) / 10,
    chapter: detail.tocItem?.label?.trim() || null,
    minutesLeftInChapter: minutes(detail.time?.section),
    minutesLeftInBook: minutes(detail.time?.total),
  }
}

function minutes(value: number | undefined): number | null {
  if (value === undefined || !Number.isFinite(value)) return null
  return Math.max(0, Math.round(value))
}

function clamp(n: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, n))
}

export function formatMinutes(min: number | null, where: 'chapter' | 'book'): string | null {
  if (min === null) return null
  const t = getT().lib.reading
  if (min < 1) return where === 'chapter' ? t.lastPageOfChapter : t.almostDone
  const h = Math.floor(min / 60)
  const m = min % 60
  const duration = min < 60 ? `${min} min` : m ? `${h} h ${m} min` : `${h} h`
  return where === 'chapter' ? t.leftInChapter(duration) : t.leftInBook(duration)
}

/** A place in the book that every layout understands. */
export interface ReaderPlace {
  /** The chapter file: an EPUB section's path, which is also the document's `href`. Null when unknown. */
  href: string | null
  /** 0–1 into that chapter, where the view starts. */
  within: number
  /** 0–1 through the book: the fallback when the other view has no such chapter. */
  fraction: number
}

/** The same file? Paths are compared without `./`, a leading `/` and URL escapes. */
export function samePath(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false
  const norm = (p: string) => {
    let s = p.split('#')[0]
    try {
      s = decodeURI(s)
    } catch {
      // keep the raw path
    }
    return s.replace(/^(\.\/|\/)+/, '')
  }
  const x = norm(a)
  const y = norm(b)
  return x === y || x.endsWith(`/${y}`) || y.endsWith(`/${x}`)
}

/** Where each of `sizes` starts as a fraction of their sum (`[0, …]`, one per item). */
export function startFractions(sizes: readonly number[]): number[] {
  const total = sizes.reduce((a, b) => a + Math.max(0, b), 0)
  const out: number[] = []
  let sum = 0
  for (const size of sizes) {
    out.push(total > 0 ? sum / total : 0)
    sum += Math.max(0, size)
  }
  return out
}

/** The item (index into `starts`, as from {@link startFractions}) at `fraction`, and how far into it. */
export function itemAtFraction(starts: readonly number[], fraction: number): { index: number; within: number } {
  if (!starts.length) return { index: 0, within: 0 }
  const f = clamp(fraction, 0, 1)
  let index = 0
  for (let i = 0; i < starts.length; i++) if (starts[i] <= f + 1e-9) index = i
  // Empty items share a start with the next one: take the last of them, which has the text.
  const end = starts[index + 1] ?? 1
  const within = end > starts[index] ? (f - starts[index]) / (end - starts[index]) : 0
  return { index, within: clamp(within, 0, 1) }
}

/**
 * Which chapter of the side-by-side view shows `place`, and how far into it: the chapter with the
 * same file when there is one, else the one at the place's fraction of the book (`starts`).
 */
export function chapterForPlace(chapters: readonly { href: string }[], starts: readonly number[], place: ReaderPlace): { chapter: number; within: number } {
  const same = chapters.findIndex((c) => samePath(c.href, place.href))
  if (same >= 0) return { chapter: same, within: clamp(place.within, 0, 1) }
  const { index, within } = itemAtFraction(starts, place.fraction)
  return { chapter: Math.min(index, Math.max(0, chapters.length - 1)), within }
}

/** The label of the last table-of-contents entry that starts at or before `fraction`. */
export function chapterAt(toc: readonly { label: string; fraction: number }[], fraction: number): string {
  let label = ''
  for (const t of toc) if (t.fraction <= fraction + 1e-6) label = t.label
  return label
}
