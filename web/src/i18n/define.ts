import type { Locale } from './locale'

/**
 * One namespace of interface text, in every language. English is the reference: the other
 * languages must have the same keys with the same types, so a missing or misspelt translation is
 * a type error. Values are strings, or functions for text with numbers or names in it:
 *
 *     export default defineMessages({
 *       en: { title: 'Library', books: (n: number) => (n === 1 ? '1 book' : `${n} books`) },
 *       pt: { title: 'Biblioteca', books: (n) => (n === 1 ? '1 livro' : `${n} livros`) },
 *       es: { title: 'Biblioteca', books: (n) => (n === 1 ? '1 libro' : `${n} libros`) },
 *     })
 */
export function defineMessages<T extends object>(messages: { en: T } & Record<Exclude<Locale, 'en'>, NoInfer<T>>): Record<Locale, T> {
  return messages
}
