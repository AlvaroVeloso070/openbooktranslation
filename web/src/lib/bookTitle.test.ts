import { describe, expect, it } from 'vitest'
import { summary } from '@/lib/testing/fixtures'
import { originalAuthors, originalTitle, shownAuthors, shownTitle, titleHaystack } from './bookTitle'

const russian = summary({
  title: 'Преступление и наказание',
  authors: ['Фёдор Достоевский'],
  translated_title: 'Crime e Castigo',
  translated_authors: ['Fiódor Dostoiévski'],
})

describe('book titles', () => {
  it('shows the translated title and authors, with the originals', () => {
    expect(shownTitle(russian)).toBe('Crime e Castigo')
    expect(shownAuthors(russian)).toEqual(['Fiódor Dostoiévski'])
    expect(originalTitle(russian)).toBe('Преступление и наказание')
    expect(originalAuthors(russian)).toEqual(['Фёдор Достоевский'])
  })

  it('shows the original title while there is no translation', () => {
    const book = summary({ title: 'Three Fables', authors: ['Aesop'] })
    expect(shownTitle(book)).toBe('Three Fables')
    expect(shownAuthors(book)).toEqual(['Aesop'])
    expect(originalTitle(book)).toBeNull()
    expect(originalAuthors(book)).toBeNull()
  })

  it('does not repeat an original that reads the same', () => {
    const book = summary({ title: 'Dracula', authors: ['Bram Stoker'], translated_title: '  dracula ', translated_authors: ['Bram  Stoker'] })
    expect(shownTitle(book)).toBe('  dracula ')
    expect(originalTitle(book)).toBeNull()
    expect(originalAuthors(book)).toBeNull()
  })

  it('keeps the original authors when only the title is translated', () => {
    const book = summary({ title: 'Three Fables', authors: ['Aesop'], translated_title: 'Três Fábulas', translated_authors: null })
    expect(shownAuthors(book)).toEqual(['Aesop'])
    expect(originalTitle(book)).toBe('Three Fables')
    expect(originalAuthors(book)).toBeNull()
  })

  it('has no original authors for a book without authors', () => {
    const book = summary({ title: 'Notes', authors: [], translated_title: 'Notas', translated_authors: [] })
    expect(shownAuthors(book)).toEqual([])
    expect(originalAuthors(book)).toBeNull()
  })

  it('searches both titles and both spellings of the authors', () => {
    const haystack = titleHaystack(russian)
    for (const word of ['Crime', 'Преступление', 'Dostoiévski', 'Достоевский']) expect(haystack).toContain(word)
  })
})
