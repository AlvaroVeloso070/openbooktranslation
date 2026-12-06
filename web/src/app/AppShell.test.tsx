import { act, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { counts, job, project, summary } from '@/lib/testing/fixtures'
import { useUi } from '@/stores/ui'

const books = [
  summary({ slug: 'three-fables', title: 'Three Fables', progress: counts({ done: 3, pending: 7 }), latest_job: job({ status: 'running' }) }),
  summary({ slug: 'moby', title: 'Moby Dick', authors: ['Herman Melville'], latest_job: job({ status: 'paused' }) }),
]

beforeEach(() => {
  resetStores()
  mockApi({
    'GET /api/projects': books,
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    'GET /api/projects/three-fables': project(),
    'GET /api/projects/moby': project({ slug: 'moby', title: 'Moby Dick' }),
  })
})
afterEach(() => vi.unstubAllGlobals())

describe('Shell', () => {
  it('has a sidebar with the library, books in progress and the server status', async () => {
    renderApp('/')
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: /Library/ })).toHaveAttribute('aria-current', 'page')
    await waitFor(() => expect(within(nav).getByRole('link', { name: /Library/ })).toHaveTextContent('2'))
    expect(within(nav).getByRole('link', { name: /Three Fables.*30%/ })).toHaveAttribute('href', '/books/three-fables')
    expect(within(nav).getByRole('link', { name: /Moby Dick.*Paused/ })).toBeInTheDocument()
    expect(await screen.findByText('Local · 1.4.0')).toBeInTheDocument()
  })

  it("shows the open book's screens in the sidebar", async () => {
    const { user, router } = renderApp('/books/three-fables')
    const group = await screen.findByRole('group', { name: 'This book' })
    expect(within(group).getByRole('link', { name: 'Translate' })).toHaveAttribute('aria-current', 'page')
    await user.click(within(group).getByRole('link', { name: 'Review' }))
    expect(router.state.location.pathname).toBe('/books/three-fables/review')
    expect(within(group).getByRole('link', { name: 'Review' })).toHaveAttribute('aria-current', 'page')
  })

  it('opens the command palette with Ctrl+K and jumps to a book', async () => {
    const { user, router } = renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    await user.keyboard('{Control>}k{/Control}')
    const palette = await screen.findByRole('dialog', { name: 'Search' })
    await user.type(within(palette).getByRole('combobox'), 'moby')
    await user.click(within(palette).getByRole('option', { name: /Moby Dick/ }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/books/moby'))
    expect(useUi.getState().paletteOpen).toBe(false)
  })

  it('runs actions from the palette: settings and theme', async () => {
    const { user } = renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    await user.keyboard('{Meta>}k{/Meta}')
    await user.click(await screen.findByRole('option', { name: /Switch to the Paper theme/ }))
    expect(document.documentElement).not.toHaveClass('dark')
    await user.keyboard('{Control>}k{/Control}')
    await user.click(await screen.findByRole('option', { name: /Open settings/ }))
    expect(await screen.findByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
  })

  it('opens settings from the gear button', async () => {
    const { user } = renderApp('/')
    await user.click(screen.getByRole('button', { name: 'Settings' }))
    expect(await screen.findByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
  })

  it('shows a page for unknown addresses', async () => {
    renderApp('/nowhere')
    expect(await screen.findByRole('heading', { name: 'There is nothing at this address' })).toBeInTheDocument()
  })

  it('speaks the interface language, and follows a change at once', async () => {
    useLocale.setState({ locale: 'pt' })
    const { user } = renderApp('/books/three-fables')
    const nav = screen.getByRole('navigation', { name: 'Principal' })
    expect(within(nav).getByRole('link', { name: /Biblioteca/ })).toBeInTheDocument()
    const group = await screen.findByRole('group', { name: 'Este livro' })
    expect(within(group).getByRole('link', { name: 'Revisão' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: /Moby Dick.*Pausado/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Configurações' })).toBeInTheDocument()

    await user.keyboard('{Control>}k{/Control}')
    const palette = await screen.findByRole('dialog', { name: 'Buscar' })
    expect(within(palette).getByRole('option', { name: /Adicionar um livro/ })).toBeInTheDocument()
    expect(within(palette).getByRole('option', { name: /Pré-visualização/ })).toBeInTheDocument()

    act(() => useLocale.setState({ locale: 'es' }))
    expect(within(palette).getByRole('option', { name: /Añadir un libro/ })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const libro = screen.getByRole('group', { name: 'Este libro' })
    expect(within(libro).getByRole('link', { name: 'Vista previa' })).toBeInTheDocument()
  })
})
