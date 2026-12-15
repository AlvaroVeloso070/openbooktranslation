import { act, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { credential, settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { useAppearance } from '@/stores/appearance'
import { useUi } from '@/stores/ui'

const saved = () => JSON.parse(localStorage.getItem('obt.appearance') ?? '{}').state

async function openSettings() {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  await app.user.keyboard('{Control>},{/Control}')
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  // The panels load with the window's first opening.
  await waitFor(() => expect(within(dialog).queryByLabelText('Loading the settings')).toBeNull())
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

  it('links the website, the source code and support from About', async () => {
    const { dialog, user } = await openSettings()
    await user.click(within(dialog).getByRole('button', { name: 'About' }))
    expect(await within(dialog).findByRole('link', { name: 'Website' })).toHaveAttribute('href', 'https://openbooktranslation.app')
    expect(within(dialog).getByRole('link', { name: 'Source code and documentation' })).toHaveAttribute(
      'href',
      'https://github.com/AlvaroVeloso070/openbooktranslation',
    )
    expect(within(dialog).getByRole('link', { name: 'Buy me a coffee' })).toHaveAttribute('href', 'https://buymeacoffee.com/veloso.dev')
  })

  it('lists every panel, and each one loads the settings from the server', async () => {
    mockApi({
      'GET /api/projects': [],
      'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: 'fake' },
      'GET /api/engines/anthropic-api/credential': credential(),
      ...settingsRoutes({ settings: settingsOut() }),
    })
    const { dialog, user } = await openSettings()
    const nav = within(dialog).getByRole('navigation', { name: 'Settings sections' })
    expect(
      within(nav)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Appearance', 'Translation', 'Models', 'Engines', 'Quality checks', 'E-readers', 'Advanced', 'About'])
    const loaded: Record<string, string> = {
      Translation: 'Parallel requests',
      Models: 'Review',
      Engines: 'Anthropic API',
      'Quality checks': 'Read the book first',
      'E-readers': 'Add page numbers',
      Advanced: 'Library folder',
    }
    for (const [name, text] of Object.entries(loaded)) {
      await user.click(within(nav).getByRole('button', { name }))
      expect(await within(dialog).findByRole('heading', { level: 2, name })).toBeInTheDocument()
      expect(await within(dialog).findByText(text)).toBeInTheDocument()
    }
    // A slider labelled by its row's label carries the name on its thumb (the role="slider" element).
    await user.click(within(nav).getByRole('button', { name: 'Translation' }))
    expect(await within(dialog).findByRole('slider', { name: 'Parallel requests' })).toBeInTheDocument()
    // With the fake-engine override, the fake engine is listed too.
    await user.click(within(nav).getByRole('button', { name: 'Engines' }))
    expect(await within(dialog).findByTestId('engine-card-fake')).toBeInTheDocument()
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
