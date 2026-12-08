// The inline script of index.html applies the saved appearance before the first paint. The
// server's CSP allows inline scripts only by hash (server/security.py), so it must be the only
// inline script, and it must read what src/stores/appearance.ts writes.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { useAppearance } from '@/stores/appearance'

// Vitest runs from web/.
const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf-8')
// The same pattern as `_INLINE_SCRIPT` in server/security.py.
const inline = [...html.matchAll(/<script(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script\s*>/gi)].map((m) => m[1])

function runBootScript() {
  new Function(inline[0])()
}

describe('index.html', () => {
  afterEach(() => {
    const root = document.documentElement
    root.className = 'dark'
    root.removeAttribute('style')
    root.dataset.accent = 'violet'
    delete root.dataset.scale
  })

  it('tells browsers not to offer translating the page', () => {
    expect(html).toMatch(/<html[^>]*\btranslate="no"/)
    expect(html).toContain('<meta name="google" content="notranslate" />')
  })

  it('has exactly one inline script, without build-time placeholders', () => {
    expect(inline).toHaveLength(1)
    expect(inline[0]).not.toMatch(/%\w+%|import\.meta/)
  })

  it('keeps the Graphite default when nothing is saved', () => {
    runBootScript()
    expect(document.documentElement.classList.contains('dark')).toBe(true)
  })

  it('applies the theme, accent and size the appearance store saved', () => {
    useAppearance.getState().set({ theme: 'light', accent: 'teal', scale: 'large' })
    expect(localStorage.getItem('obt.appearance')).toContain('"theme":"light"')
    runBootScript()
    const root = document.documentElement
    expect(root.classList.contains('dark')).toBe(false)
    expect(root.style.colorScheme).toBe('light')
    expect(root.dataset.accent).toBe('teal')
    expect(root.dataset.scale).toBe('large')
    useAppearance.getState().reset()
  })

  it('survives broken saved data', () => {
    localStorage.setItem('obt.appearance', '{not json')
    expect(runBootScript).not.toThrow()
    expect(document.documentElement.classList.contains('dark')).toBe(true)
  })
})
