import { afterEach, describe, expect, it, vi } from 'vitest'
import { defaultTargetLanguage, isLanguageTag, LANGUAGE_OPTIONS, languageName } from './languages'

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

  it('offers sorted options', () => {
    const names = LANGUAGE_OPTIONS.map((o) => o.name)
    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)))
  })

  it('defaults the target to the browser language', () => {
    vi.stubGlobal('navigator', { language: 'fr-CA' })
    expect(defaultTargetLanguage()).toBe('fr-CA')
    vi.stubGlobal('navigator', { language: '' })
    expect(defaultTargetLanguage()).toBe('en')
  })
})
