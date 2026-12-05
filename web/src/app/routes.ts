/** The book screens and their paths (`/books/:slug`, `/books/:slug/review`, ...). */
export type BookSection = 'translate' | 'review' | 'preview' | 'export'

export const BOOK_SECTIONS: readonly { id: BookSection; label: string; path: string }[] = [
  { id: 'translate', label: 'Translate', path: '' },
  { id: 'review', label: 'Review', path: 'review' },
  { id: 'preview', label: 'Preview', path: 'preview' },
  { id: 'export', label: 'Export', path: 'export' },
]

/** The path of a book's screen. */
export function bookPath(slug: string, section: BookSection = 'translate'): string {
  const base = `/books/${encodeURIComponent(slug)}`
  const path = BOOK_SECTIONS.find((s) => s.id === section)?.path
  return path ? `${base}/${path}` : base
}
