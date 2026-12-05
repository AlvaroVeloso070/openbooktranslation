/**
 * Turns foliate-js's `relocate` event (from `<foliate-view>`) into what the reader's footer shows.
 *
 * Page numbers come from the book's page list when it has one (the e-reader export adds a
 * synthetic one, as print books carry real ones). Without a page list, foliate's "locations"
 * (about 1,500 bytes of text each) stand in for pages, as Kindle does.
 */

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
  if (min < 1) return where === 'chapter' ? 'Last page of the chapter' : 'Almost done'
  if (min < 60) return `${min} min left in ${where === 'chapter' ? 'chapter' : 'book'}`
  const h = Math.floor(min / 60)
  const m = min % 60
  return `${h} h ${m ? `${m} min ` : ''}left in ${where === 'chapter' ? 'chapter' : 'book'}`
}
