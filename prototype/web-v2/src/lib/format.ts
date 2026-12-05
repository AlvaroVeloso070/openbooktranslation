/** Display helpers shared by the screens (several carried over from `web/src/lib/format.ts`). */
import type { BookFormat, OutputFormat } from '@/api/types'
import { languageName } from './languages'

export function formatNumber(value: number): string {
  return new Intl.NumberFormat('en').format(Math.round(value))
}

export function formatCompact(value: number): string {
  return new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export function formatClock(ms: number): string {
  return new Date(ms).toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit' })
}

export function formatDate(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en', { dateStyle: 'medium' })
}

export function formatRelative(iso: string, now = Date.now()): string {
  const d = Date.parse(iso)
  if (Number.isNaN(d)) return iso
  const minutes = Math.round((now - d) / 60_000)
  if (minutes < 1) return 'Just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  const days = Math.round(hours / 24)
  if (days < 7) return days === 1 ? 'Yesterday' : `${days} days ago`
  return formatDate(iso)
}

/** `75` → `1:15`, `3725` → `1:02:05` (from `web/src/lib/run.ts`). */
export function formatCountdown(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m)
  return `${h > 0 ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`
}

/** Short code for the library card: "en", "pt-BR" → "EN", "PT-BR". */
export function langCode(tag: string | null): string {
  if (!tag || tag === 'auto') return 'Auto'
  return tag.toUpperCase()
}

export function langName(tag: string | null): string {
  if (!tag || tag === 'auto') return 'Detected language'
  return languageName(tag)
}

export const BOOK_FORMAT_LABEL: Record<BookFormat, string> = {
  epub: 'EPUB',
  pdf: 'PDF',
  docx: 'Word',
  md: 'Markdown',
  txt: 'Plain text',
}

export const OUTPUT_FORMAT_LABEL: Record<OutputFormat, string> = {
  epub: 'EPUB',
  'bilingual-epub': 'Bilingual EPUB',
  docx: 'Word document',
  md: 'Markdown',
  txt: 'Plain text',
}

/** The output formats a source format can be written as (backend: `valid_output_formats`). */
export function validOutputFormats(source: BookFormat): OutputFormat[] {
  switch (source) {
    case 'epub':
    case 'pdf':
      return ['epub', 'bilingual-epub']
    case 'docx':
      return ['docx', 'epub']
    case 'md':
      return ['md']
    case 'txt':
      return ['txt']
  }
}

export function formatUsd(value: number | null): string {
  if (value === null) return 'Included in your plan'
  return new Intl.NumberFormat('en', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(value)
}
