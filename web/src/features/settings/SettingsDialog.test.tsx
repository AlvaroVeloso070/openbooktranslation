import { act, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { useAppearance } from '@/stores/appearance'
import { useUi } from '@/stores/ui'

const saved = () => JSON.parse(localStorage.getItem('obt.appearance') ?? '{}').state

async function openSettings() {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  await app.user.keyboard('{Control>},{/Control}')
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  return { ...app, dialog }
}

beforeEach(() => {
  resetStores()
  mockApi({ 'GET /api/projects': [], 'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: 'fake' } })
})
afterEach(() => vi.unstubAllGlobals())

describe('Settings window', () => {
  it('switches the theme, applies it to the page and keeps it', async () => {
    const { dialog, user } = await openSettings()
    expect(within(dialog).getByRole('radio', { name: 'Graphite' })).toHaveAttribute('aria-checked', 'true')
    expect(document.documentElement).toHaveClass('dark')

    await user.click(within(dialog).getByRole('radio', { name: 'Paper' }))
    expect(within(dialog).getByRole('radio', { name: 'Paper' })).toHaveAttribute('aria-checked', 'true')
    expect(document.documentElement).not.toHaveClass('dark')
    expect(document.documentElement.style.colorScheme).toBe('light')
    expect(saved().theme).toBe('light')

    await user.click(within(dialog).getByRole('radio', { name: 'Match system' }))
    expect(saved().theme).toBe('system')
    // jsdom's (polyfilled) system preference is light.
    expect(document.documentElement).not.toHaveClass('dark')
  })

  it('sets the accent colour, the interface size and reduced motion', async () => {
    const { dialog, user } = await openSettings()
    await user.click(within(dialog).getByRole('radio', { name: 'Teal' }))
    expect(document.documentElement.dataset.accent).toBe('teal')
    await user.click(within(dialog).getByRole('radio', { name: 'Large' }))
    expect(document.documentElement.dataset.scale).toBe('large')
    const reduce = within(dialog).getByRole('switch', { name: /Reduce motion/ })
    await user.click(reduce)
    expect(saved()).toMatchObject({ accent: 'teal', scale: 'large', reduceMotion: false })
    await user.click(reduce)
    expect(saved().reduceMotion).toBe(true)
  })

  it('restores the saved appearance on the next visit', async () => {
    localStorage.setItem('obt.appearance', JSON.stringify({ state: { theme: 'light', accent: 'rose', scale: 'small', reduceMotion: true }, version: 1 }))
    await act(() => useAppearance.persist.rehydrate())
    renderApp('/')
    await screen.findByText('No books here yet')
    expect(document.documentElement).not.toHaveClass('dark')
    expect(document.documentElement.dataset.accent).toBe('rose')
    expect(document.documentElement.dataset.scale).toBe('small')
  })

  it('shows the version and the engine override in About', async () => {
    const { dialog, user } = await openSettings()
    await user.click(within(dialog).getByRole('button', { name: 'About' }))
    expect(await within(dialog).findByText('Version 1.4.0')).toBeInTheDocument()
    expect(within(dialog).getByText(/runs on the “fake” engine/)).toBeInTheDocument()
  })

  it('lists every panel; those that need the new endpoints show no values yet', async () => {
    const { dialog, user } = await openSettings()
    const nav = within(dialog).getByRole('navigation', { name: 'Settings sections' })
    expect(
      within(nav)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Appearance', 'Engines', 'Translation', 'Quality checks', 'E-readers', 'Advanced', 'About'])
    for (const name of ['Engines', 'Translation', 'Quality checks', 'E-readers', 'Advanced']) {
      await user.click(within(nav).getByRole('button', { name }))
      expect(await within(dialog).findByRole('heading', { level: 2, name })).toBeInTheDocument()
      expect(await within(dialog).findByText('Not available yet')).toBeInTheDocument()
      expect(within(dialog).queryByRole('textbox')).not.toBeInTheDocument()
      expect(within(dialog).queryByRole('switch')).not.toBeInTheDocument()
    }
  })

  it('opens on a given section and closes with Escape', async () => {
    renderApp('/')
    await screen.findByText('No books here yet')
    act(() => useUi.getState().openSettings('about'))
    const dialog = await screen.findByRole('dialog', { name: 'Settings' })
    expect(within(dialog).getByRole('heading', { level: 2, name: 'About' })).toBeInTheDocument()
    act(() => dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    await waitFor(() => expect(useUi.getState().settingsOpen).toBe(false))
  })
})
