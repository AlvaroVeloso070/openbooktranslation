/** Display helpers shared by the screens (from the MVP's `format.ts` and the v2 prototype). */
import type { BookFormat, OutputFormat } from '@/lib/api/types'
import { languageName } from './languages'

export { formatCountdown } from './run'

type Tone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger' | 'edited'

const STATUS: Record<string, [string, Tone]> = {
  // blocks
  pending: ['Pending', 'neutral'],
  in_progress: ['In progress', 'accent'],
  done: ['Translated', 'ok'],
  failed: ['Failed', 'danger'],
  edited: ['Edited', 'edited'],
  // jobs
  running: ['Running', 'accent'],
  paused: ['Paused', 'warn'],
  completed: ['Completed', 'ok'],
  cancelled: ['Cancelled', 'neutral'],
  interrupted: ['Interrupted', 'warn'],
}

export function statusText(status: string): string {
  return STATUS[status]?.[0] ?? status
}

export function statusTone(status: string): Tone {
  return STATUS[status]?.[1] ?? 'neutral'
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

/** How an output format is named in the UI. */
export function formatLabel(format: string): string {
  return OUTPUT_FORMAT_LABEL[format as OutputFormat] ?? format.toUpperCase()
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

export function formatUsd(value: number | null): string {
  if (value === null) return 'Included in your plan'
  return new Intl.NumberFormat('en', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(value)
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('en', { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatDate(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString('en', { dateStyle: 'medium' })
}

export function formatTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit' })
}

/** A wall-clock time (ms since the epoch), e.g. the expected finish. */
export function formatClock(ms: number): string {
  return new Date(ms).toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit' })
}

/** "Just now", "12 min ago", "3 h ago", "Yesterday", "4 days ago", then the date. */
export function formatRelative(iso: string, now = Date.now()): string {
  const date = Date.parse(iso)
  if (Number.isNaN(date)) return iso
  const minutes = Math.round((now - date) / 60_000)
  if (minutes < 1) return 'Just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  const days = Math.round(hours / 24)
  if (days < 7) return days === 1 ? 'Yesterday' : `${days} days ago`
  return formatDate(iso)
}

/** "English → Portuguese (Brazil)"; "Detected language → …" for an unknown source. */
export function languagePair(source: string | null | undefined, target: string): string {
  return `${langName(source ?? null)} → ${languageName(target)}`
}

/** Short code for cards: "en", "pt-BR" → "EN", "PT-BR"; "Auto" for an unknown source. */
export function langCode(tag: string | null): string {
  if (!tag || tag === 'auto') return 'Auto'
  return tag.toUpperCase()
}

export function langName(tag: string | null): string {
  if (!tag || tag === 'auto') return 'Detected language'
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

export function blockNumber(blockId: string): number {
  return Number.parseInt(blockId.split('-')[1] ?? '', 10)
}
