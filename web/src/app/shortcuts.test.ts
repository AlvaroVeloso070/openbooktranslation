import { describe, expect, it } from 'vitest'
import { isBookFile, matchShortcut, modKey } from './shortcuts'

const key = (k: string, mods: Partial<Record<'metaKey' | 'ctrlKey' | 'altKey' | 'shiftKey', boolean>> = {}) => ({
  key: k,
  metaKey: false,
  ctrlKey: false,
  altKey: false,
  shiftKey: false,
  ...mods,
})

describe('shortcuts', () => {
  it('opens settings with ⌘, or Ctrl+, and the palette with ⌘K or Ctrl+K', () => {
    expect(matchShortcut(key(',', { metaKey: true }))).toBe('settings')
    expect(matchShortcut(key(',', { ctrlKey: true }))).toBe('settings')
    expect(matchShortcut(key('k', { metaKey: true }))).toBe('palette')
    expect(matchShortcut(key('K', { ctrlKey: true }))).toBe('palette')
  })

  it('ignores keys without the modifier or with others', () => {
    expect(matchShortcut(key('k'))).toBeNull()
    expect(matchShortcut(key('k', { metaKey: true, shiftKey: true }))).toBeNull()
    expect(matchShortcut(key(',', { ctrlKey: true, altKey: true }))).toBeNull()
    expect(matchShortcut(key('j', { metaKey: true }))).toBeNull()
  })

  it('shows the modifier of the platform', () => {
    expect(modKey('MacIntel')).toBe('⌘')
    expect(modKey('Linux x86_64')).toBe('Ctrl+')
  })

  it('recognises book files by extension', () => {
    expect(isBookFile('Moby Dick.EPUB')).toBe(true)
    expect(isBookFile('notes.markdown')).toBe(true)
    expect(isBookFile('cover.jpg')).toBe(false)
  })
})
