/** Display helpers shared by the screens (from the MVP's `format.ts` and the v2 prototype). */
import { getT, intlLocale, localized } from '@/i18n'
import type { BookFormat, OutputFormat, PdfPageSize } from '@/lib/api/types'
import { languageName } from './languages'

export { formatCountdown } from './run'

/** How a source format is named in the current language. */
export const BOOK_FORMAT_LABEL: Record<BookFormat, string> = localized((t) => t.lib.formats.book)

export const OUTPUT_FORMAT_LABEL: Record<OutputFormat, string> = localized((t) => t.lib.formats.output)

/** The page sizes of the PDF output (E16), in the order the UI offers them. */
export const PDF_PAGE_SIZE_LABEL: Record<PdfPageSize, string> = localized((t) => t.lib.formats.pdfPageSize)

/** How an output format is named in the UI. */
export function formatLabel(format: string): string {
  return OUTPUT_FORMAT_LABEL[format as OutputFormat] ?? format.toUpperCase()
}

/** The output formats a source format can be written as (backend: `valid_output_formats`). */
export function validOutputFormats(source: BookFormat): OutputFormat[] {
  switch (source) {
    case 'epub':
    case 'pdf':
      return ['epub', 'bilingual-epub', 'pdf']
    case 'docx':
      return ['docx', 'epub', 'pdf']
    case 'md':
      return ['md', 'pdf']
    case 'txt':
      return ['txt', 'pdf']
  }
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat(intlLocale()).format(Math.round(value))
}

export function formatCompact(value: number): string {
  return new Intl.NumberFormat(intlLocale(), { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const oneDecimal = new Intl.NumberFormat(intlLocale(), { minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false })
  if (bytes < 1024 * 1024) return `${oneDecimal.format(bytes / 1024)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${oneDecimal.format(bytes / 1024 / 1024)} MB`
  return `${oneDecimal.format(bytes / 1024 / 1024 / 1024)} GB`
}

export function formatUsd(value: number | null): string {
  if (value === null) return getT().lib.includedInPlan
  return new Intl.NumberFormat(intlLocale(), { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(value)
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatDate(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString(intlLocale(), { dateStyle: 'medium' })
}

export function formatTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleTimeString(intlLocale(), { hour: '2-digit', minute: '2-digit' })
}

/** A wall-clock time (ms since the epoch), e.g. the expected finish. */
export function formatClock(ms: number): string {
  return new Date(ms).toLocaleTimeString(intlLocale(), { hour: '2-digit', minute: '2-digit' })
}

/** "Just now", "12 min ago", "3 h ago", "Yesterday", "4 days ago", then the date. */
export function formatRelative(iso: string, now = Date.now()): string {
  const date = Date.parse(iso)
  if (Number.isNaN(date)) return iso
  const t = getT().lib.relative
  const minutes = Math.round((now - date) / 60_000)
  if (minutes < 1) return t.justNow
  if (minutes < 60) return t.minutesAgo(minutes)
  const hours = Math.round(minutes / 60)
  if (hours < 24) return t.hoursAgo(hours)
  const days = Math.round(hours / 24)
  if (days < 7) return days === 1 ? t.yesterday : t.daysAgo(days)
  return formatDate(iso)
}

/** Short code for cards: "en", "pt-BR" → "EN", "PT-BR"; "Auto" for an unknown source. */
export function langCode(tag: string | null): string {
  if (!tag || tag === 'auto') return 'Auto'
  return tag.toUpperCase()
}

export function langName(tag: string | null): string {
  if (!tag || tag === 'auto') return getT().lib.detectedLanguage
  return languageName(tag)
}

/** A stable hue (0–359) for a string. */
export function hue(text: string): number {
  let hash = 0
  for (const char of text) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return hash % 360
}

/** Document index of a block id (`0003-00012` → 3). */
export function blockDocument(blockId: string): number {
  return Number.parseInt(blockId.split('-')[0] ?? '', 10)
}
