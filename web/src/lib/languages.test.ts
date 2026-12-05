import { afterEach, describe, expect, it, vi } from 'vitest'
import { defaultTargetLanguage, isLanguageTag, LANGUAGE_OPTIONS, languageName, searchLanguages } from './languages'

describe('languages', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('checks tags the way the server does', () => {
    expect(isLanguageTag('pt-BR')).toBe(true)
    expect(isLanguageTag('zh-Hant')).toBe(true)
    expect(isLanguageTag('auto')).toBe(false)
    expect(isLanguageTag('p')).toBe(false)
    expect(isLanguageTag('en_US')).toBe(false)
  })

  it('names languages, falling back to the tag', () => {
    expect(languageName('de')).toBe('German')
    expect(languageName('not a tag!')).toBe('not a tag!')
  })

  it('offers sorted options and searches tags and names', () => {
    const names = LANGUAGE_OPTIONS.map((o) => o.name)
    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)))
    expect(searchLanguages('')).toBe(LANGUAGE_OPTIONS)
    expect(searchLanguages('germ').map((o) => o.tag)).toContain('de')
    expect(searchLanguages('PT-br').map((o) => o.tag)).toEqual(['pt-BR'])
  })

  it('defaults the target to the browser language', () => {
    vi.stubGlobal('navigator', { language: 'fr-CA' })
    expect(defaultTargetLanguage()).toBe('fr-CA')
    vi.stubGlobal('navigator', { language: '' })
    expect(defaultTargetLanguage()).toBe('en')
  })
})
