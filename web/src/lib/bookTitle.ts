/**
 * The title and authors a book is shown with: the ones in the target language (suggested by the
 * engine when the book was added, or edited on the Export screen), else the original ones.
 */
import type { LibraryBook } from '@/lib/api/types'

type Titled = Pick<LibraryBook, 'title' | 'authors' | 'translated_title' | 'translated_authors'>

/** The title to show: the translated one, else the original. */
export function shownTitle(book: Titled): string {
  return book.translated_title || book.title
}

/** The authors to show: the translated (or transliterated) names, else the original ones. */
export function shownAuthors(book: Titled): string[] {
  return book.translated_title && book.translated_authors ? book.translated_authors : book.authors
}

const plain = (text: string) => text.normalize('NFC').trim().replace(/\s+/g, ' ').toLocaleLowerCase()

/** The original title when the book is shown with a different (translated) one, else `null`. */
export function originalTitle(book: Titled): string | null {
  return plain(shownTitle(book)) === plain(book.title) ? null : book.title
}

/** The original authors when the book is shown with different (translated) names, else `null`. */
export function originalAuthors(book: Titled): string[] | null {
  if (!book.authors.length) return null
  return plain(shownAuthors(book).join(', ')) === plain(book.authors.join(', ')) ? null : book.authors
}

/** The text a search looks through: the shown and the original title and authors. */
export function titleHaystack(book: Titled): string {
  return [shownTitle(book), book.title, ...shownAuthors(book), ...book.authors].join(' ')
}
