import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { defineMessages } from './define'
import { MESSAGES as MESSAGES_FOR_TEST } from './messages'
import { detectLocale, getT, intlLocale, isLocale, localized, LOCALE_KEY, LOCALES, messagesFor, useLocale, useT } from './index'

afterEach(() => {
  act(() => useLocale.setState({ locale: 'en', chosen: false }))
})

/** Every key path of a message tree, with the kind of value at it ("string", "function:1"). */
function shape(value: unknown, path = ''): string[] {
  if (typeof value === 'string') return [`${path}: string`]
  if (typeof value === 'function') return [`${path}: function:${value.length}`]
  if (typeof value === 'object' && value !== null)
    return Object.keys(value)
      .sort()
      .flatMap((k) => shape((value as Record<string, unknown>)[k], path ? `${path}.${k}` : k))
  return [`${path}: ${typeof value}`]
}

/** Every string of a message tree by its key path (functions are left out). */
function strings(value: unknown, path = ''): [string, string][] {
  if (typeof value === 'string') return [[path, value]]
  if (typeof value === 'object' && value !== null) return Object.entries(value).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k))
  return []
}

describe('messages', () => {
  it('has the same keys, with the same kinds of value, in every language', () => {
    const english = shape(MESSAGES_FOR_TEST.en)
    expect(english.length).toBeGreaterThan(10)
    for (const locale of LOCALES) expect(shape(MESSAGES_FOR_TEST[locale])).toEqual(english)
  })

  it('has no empty text', () => {
    for (const locale of LOCALES) expect(strings(MESSAGES_FOR_TEST[locale]).filter(([, s]) => !s.trim())).toEqual([])
  })

  it('is translated: Portuguese and Spanish do not just repeat the English', () => {
    const english = new Map(strings(MESSAGES_FOR_TEST.en))
    for (const locale of ['pt', 'es'] as const) {
      const own = strings(MESSAGES_FOR_TEST[locale])
      const same = own.filter(([path, s]) => s === english.get(path)).length
      // Names, formats and words like "Original" are the same; most text is not.
      expect(same / own.length).toBeLessThan(0.25)
    }
  })

  it('rejects a language that lacks a key, at compile time', () => {
    // @ts-expect-error: `pt` lacks `b`
    const messages = defineMessages({ en: { a: 'A', b: 'B' }, pt: { a: 'A' }, es: { a: 'A', b: 'B' } })
    expect(messages.en.b).toBe('B')
  })
})

describe('detectLocale', () => {
  it('takes the first browser language the app speaks', () => {
    expect(detectLocale(['pt-BR', 'en'])).toBe('pt')
    expect(detectLocale(['pt-PT'])).toBe('pt')
    expect(detectLocale(['es-MX', 'pt'])).toBe('es')
    expect(detectLocale(['fr-FR', 'es'])).toBe('es')
    expect(detectLocale(['EN-us'])).toBe('en')
  })

  it('falls back to English', () => {
    expect(detectLocale(['fr', 'de'])).toBe('en')
    expect(detectLocale([])).toBe('en')
  })

  it('knows its locales', () => {
    expect(isLocale('pt')).toBe(true)
    expect(isLocale('pt-BR')).toBe(false)
    expect(isLocale(null)).toBe(false)
  })
})

describe('the locale store', () => {
  it('saves the choice in localStorage and marks it chosen', () => {
    useLocale.getState().setLocale('es')
    expect(useLocale.getState()).toMatchObject({ locale: 'es', chosen: true })
    expect(JSON.parse(localStorage.getItem(LOCALE_KEY) ?? '{}').state).toEqual({ locale: 'es', chosen: true })
  })

  it('ignores a stored language it does not know', async () => {
    localStorage.setItem(LOCALE_KEY, JSON.stringify({ state: { locale: 'fr', chosen: true }, version: 1 }))
    await useLocale.persist.rehydrate()
    expect(useLocale.getState()).toMatchObject({ locale: 'en', chosen: false })
    localStorage.setItem(LOCALE_KEY, JSON.stringify({ state: { locale: 'pt', chosen: true }, version: 1 }))
    await useLocale.persist.rehydrate()
    expect(useLocale.getState()).toMatchObject({ locale: 'pt', chosen: true })
  })

  it('reset goes back to the browser language', () => {
    useLocale.getState().setLocale('pt')
    useLocale.getState().reset()
    expect(useLocale.getState()).toMatchObject({ locale: 'en', chosen: false })
  })
})

describe('reading the text', () => {
  it('getT and intlLocale follow the current language', () => {
    expect(getT()).toBe(messagesFor('en'))
    expect(intlLocale()).toBe('en')
    useLocale.getState().setLocale('pt')
    expect(getT().common.cancel).toBe('Cancelar')
    expect(intlLocale()).toBe('pt-BR')
  })

  it('useT re-renders with the new language', () => {
    function Label() {
      return <span>{useT().common.save}</span>
    }
    render(<Label />)
    expect(screen.getByText('Save')).toBeInTheDocument()
    act(() => useLocale.getState().setLocale('es'))
    expect(screen.getByText('Guardar')).toBeInTheDocument()
  })

  it('localized tables read the current language on each access', () => {
    const table = localized((t) => ({ cancel: t.common.cancel }))
    expect(table.cancel).toBe('Cancel')
    expect(Object.keys(table)).toEqual(['cancel'])
    expect('cancel' in table).toBe(true)
    expect({ ...table }).toEqual({ cancel: 'Cancel' })
    useLocale.getState().setLocale('pt')
    expect(table.cancel).toBe('Cancelar')
  })

  it('keeps <html lang> in step', async () => {
    const { useApplyLocale } = await import('./index')
    function Probe() {
      useApplyLocale()
      return null
    }
    render(<Probe />)
    expect(document.documentElement.lang).toBe('en')
    act(() => useLocale.getState().setLocale('pt'))
    expect(document.documentElement.lang).toBe('pt-BR')
  })
})
