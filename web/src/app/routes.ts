/**
 * The book screens and their paths (`/books/:slug`, `/books/:slug/review`, ...). Their names are
 * in the `shell.sections` messages.
 */
export type BookSection = 'translate' | 'review' | 'preview' | 'export'

export const BOOK_SECTIONS: readonly { id: BookSection; path: string }[] = [
  { id: 'translate', path: '' },
  { id: 'review', path: 'review' },
  { id: 'preview', path: 'preview' },
  { id: 'export', path: 'export' },
]

/** The path of a book's screen. */
export function bookPath(slug: string, section: BookSection = 'translate'): string {
  const base = `/books/${encodeURIComponent(slug)}`
  const path = BOOK_SECTIONS.find((s) => s.id === section)?.path
  return path ? `${base}/${path}` : base
}
