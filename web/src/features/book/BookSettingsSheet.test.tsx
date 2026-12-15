import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import type { GlossaryEntry, PipelineConfig } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { config, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { MockEventSource } from '@/lib/testing/mockEventSource'
import { ENGINES, models, settingsOut } from '@/lib/testing/settings'

const BASE = '/api/projects/three-fables'

const GLOSSARY: GlossaryEntry[] = [
  { term: 'Fox', translation: 'Raposa', note: '', kind: 'name', source: 'analyze' },
  { term: 'grapes', translation: 'uvas', note: 'fruit', kind: null, source: 'user' },
]

const quality = config({
  engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'high', concurrency: 1 },
  stages: {
    ...config().stages,
    analyze: { ...config().stages.analyze, enabled: true },
    review: { ...config().stages.review, enabled: true, llm_pass: true },
  },
})

function api(overrides: Record<string, unknown> = {}) {
  return mockApi({
    'GET /api/projects': [summary()],
    [`GET ${BASE}`]: project({ output_formats: ['epub', 'bilingual-epub'] }),
    [`GET ${BASE}/pipeline`]: config(),
    [`GET ${BASE}/glossary`]: { entries: GLOSSARY },
    'GET /api/presets': [
      { name: 'fast', config: config({ engine: { ...config().engine, effort: 'low' } }) },
      { name: 'quality', config: quality },
    ],
    'GET /api/engines': [],
    ...overrides,
  })
}

/** Open the Translate screen and its settings sheet; resolves when the form has loaded. */
async function openSheet() {
  const view = renderApp('/books/three-fables')
  fireEvent.click(await screen.findByRole('button', { name: 'Book settings' }))
  const sheet = await screen.findByRole('dialog', { name: 'Book settings' })
  await within(sheet).findByLabelText('Chunk size (tokens)')
  return { ...view, sheet }
}

const saveButton = () => screen.getByRole('button', { name: 'Save' })

beforeEach(() => {
  resetStores()
  MockEventSource.reset()
  vi.stubGlobal('EventSource', MockEventSource)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Book settings', () => {
  it('follows the interface language', async () => {
    api()
    const { sheet } = await openSheet()
    act(() => useLocale.setState({ locale: 'pt' }))
    expect(screen.getByRole('dialog', { name: 'Configurações do livro' })).toBe(sheet)
    expect(within(sheet).getByLabelText('Tamanho do trecho (tokens)')).toHaveValue(1500)
    expect(within(sheet).getByRole('switch', { name: 'Analisar o livro antes' })).not.toBeChecked()
    expect(within(sheet).getByText('Todas as alterações salvas')).toBeInTheDocument()

    act(() => useLocale.setState({ locale: 'es' }))
    expect(within(sheet).getByLabelText('Tamaño del fragmento (tokens)')).toBeInTheDocument()
    expect(within(sheet).getByRole('heading', { name: 'Calidad' })).toBeInTheDocument()
    expect(within(sheet).getByText('Todos los cambios guardados')).toBeInTheDocument()
  })

  it('shows the book’s settings, and leaves the style notes and the glossary to their own sheet', async () => {
    const server = api()
    const { sheet } = await openSheet()
    expect(within(sheet).getByLabelText('Chunk size (tokens)')).toHaveValue(1500)
    expect(within(sheet).getByLabelText('Style instructions')).toHaveValue('archaic')
    expect(within(sheet).getByRole('switch', { name: 'Analyze the book first' })).not.toBeChecked()
    expect(within(sheet).getByText(/Edit them under Glossary and style, on the Translate screen\./)).toBeInTheDocument()
    expect(within(sheet).getByRole('switch', { name: 'Let the engine correct its translation' })).toBeDisabled()
    // Bilingual headings only for books that can be written as bilingual EPUB.
    expect(within(sheet).getByLabelText('Bilingual EPUB headings')).toBeInTheDocument()
    expect(within(sheet).getByText(/Custom settings\./)).toBeInTheDocument()
    expect(saveButton()).toBeDisabled()

    expect(within(sheet).queryByLabelText('Style notes')).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('table', { name: 'Glossary' })).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('button', { name: /analy/i })).not.toBeInTheDocument()
    // The sheet itself does not read the glossary (the Translate screen's card does).
    expect(server.calls(`GET ${BASE}/glossary`)).toHaveLength(1)
  })

  it('saves pipeline.yaml', async () => {
    const server = api({
      [`PUT ${BASE}/pipeline`]: async (r: Request) => (await r.json()) as unknown,
    })
    const { sheet } = await openSheet()
    fireEvent.change(within(sheet).getByLabelText('Chunk size (tokens)'), { target: { value: '3000' } })
    fireEvent.change(within(sheet).getByLabelText('Style instructions'), { target: { value: 'Keep it plain.' } })
    fireEvent.click(within(sheet).getByRole('switch', { name: 'Check the translation' }))
    fireEvent.click(within(sheet).getByRole('switch', { name: 'Let the engine correct its translation' }))
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()

    fireEvent.click(saveButton())
    await waitFor(() => expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(1))
    const pipeline = (await server.calls(`PUT ${BASE}/pipeline`)[0].json()) as PipelineConfig
    expect(pipeline.stages.translate.chunk_tokens).toBe(3000)
    expect(pipeline.stages.translate.style_prompt).toBe('Keep it plain.')
    expect(pipeline.stages.review).toMatchObject({ enabled: true, llm_pass: true })
    expect(pipeline.stages.analyze.style_notes).toBe(config().stages.analyze.style_notes)
    expect(await screen.findByText('All changes saved')).toBeInTheDocument()
    expect(server.calls(`PUT ${BASE}/glossary`)).toHaveLength(0)
  })

  it('offers the style instructions new books get when the book’s differ', async () => {
    api({ 'GET /api/settings': settingsOut({ pipeline_defaults: { stages: { translate: { style_prompt: 'Plain modern prose.' } } } }) })
    const { sheet } = await openSheet()
    const style = within(sheet).getByLabelText('Style instructions')
    expect(style).toHaveValue('archaic')
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Use the default' }))
    expect(style).toHaveValue('Plain modern prose.')
    expect(within(sheet).queryByText(/Different from the default for new books/)).not.toBeInTheDocument()
    expect(saveButton()).toBeEnabled()
  })

  it('says nothing about a default when there is none', async () => {
    api()
    const { sheet } = await openSheet()
    expect(within(sheet).queryByRole('button', { name: 'Use the default' })).not.toBeInTheDocument()
    expect(within(sheet).getByText('Optional. Sent with every request.')).toBeInTheDocument()
  })

  it('shows the server’s validation errors next to their fields', async () => {
    api({
      [`PUT ${BASE}/pipeline`]: () =>
        jsonResponse(422, {
          error: {
            code: 'validation_error',
            message: 'invalid pipeline',
            fields: [
              { path: 'stages.translate.chunk_tokens', message: 'Input should be greater than or equal to 1', type: 'greater_than_equal' },
              { path: 'segmentation.skip_selectors', message: 'Not a selector', type: 'value_error' },
            ],
          },
        }),
    })
    const { sheet } = await openSheet()
    fireEvent.change(within(sheet).getByLabelText('Chunk size (tokens)'), { target: { value: '0' } })
    fireEvent.click(saveButton())
    expect(await within(sheet).findByText('Input should be greater than or equal to 1')).toBeInTheDocument()
    expect(within(sheet).getByLabelText('Chunk size (tokens)')).toHaveAttribute('aria-invalid', 'true')
    expect(within(sheet).getByRole('alert')).toHaveTextContent('segmentation.skip_selectors: Not a selector')
    expect(toast.error).toHaveBeenCalledWith('Some settings need fixing before they can be saved.')
  })

  it('applies a preset and keeps the languages and the style instructions', async () => {
    api()
    const { sheet, user } = await openSheet()
    await user.click(within(sheet).getByRole('combobox', { name: 'Preset' }))
    await user.click(await screen.findByRole('option', { name: 'Careful' }))
    fireEvent.click(within(sheet).getByRole('button', { name: 'Apply preset' }))
    expect(within(sheet).getByRole('switch', { name: 'Analyze the book first' })).toBeChecked()
    expect(within(sheet).getByRole('switch', { name: 'Let the engine correct its translation' })).toBeChecked()
    expect(within(sheet).getByText(/These settings match the “Careful” preset\./)).toBeInTheDocument()
    expect(within(sheet).getByLabelText('Style instructions')).toHaveValue('archaic')
    expect(saveButton()).toBeEnabled()
  })

  it('leaves the output format, the PDF page size and the e-reader options to the Export page', async () => {
    const saved = config()
    saved.output = { ...saved.output, format: 'pdf', pdf: { page_size: '6x9in', toc: false } }
    const server = api({
      [`GET ${BASE}`]: project({ output_formats: ['epub', 'bilingual-epub', 'pdf'] }),
      [`GET ${BASE}/pipeline`]: saved,
      [`PUT ${BASE}/pipeline`]: async (r: Request) => (await r.json()) as unknown,
    })
    const { sheet } = await openSheet()
    expect(within(sheet).queryByRole('combobox', { name: 'Output format' })).not.toBeInTheDocument()
    expect(within(sheet).queryByLabelText('PDF page size')).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('heading', { name: 'E-readers' })).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('switch', { name: 'Optimize EPUB exports for Kindle and Kobo' })).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('switch', { name: 'Add page numbers' })).not.toBeInTheDocument()
    // Saving keeps them as they are.
    fireEvent.change(within(sheet).getByLabelText('Style instructions'), { target: { value: 'plain' } })
    fireEvent.click(saveButton())
    await waitFor(() => expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(1))
    const pipeline = (await server.calls(`PUT ${BASE}/pipeline`)[0].json()) as PipelineConfig
    expect(pipeline.output).toEqual(saved.output)
  })

  it('shows no bilingual headings for books that cannot be written as bilingual EPUB', async () => {
    api({
      [`GET ${BASE}`]: project({ source_format: 'txt', output_formats: ['txt'] }),
      [`GET ${BASE}/pipeline`]: config({ output: { ...config().output, format: 'txt' } }),
    })
    const { sheet } = await openSheet()
    expect(within(sheet).queryByLabelText('Bilingual EPUB headings')).not.toBeInTheDocument()
  })

  it('shows the preset the book was added with, whatever engine and defaults it got', async () => {
    // As the server writes a book added as "Careful" with Ollama as the default engine, the
    // app's pipeline defaults and the e-reader pass on.
    const added = config({
      ...quality,
      engine: { ...quality.engine, id: 'ollama', model: 'gemma4:e4b', concurrency: 2 },
      output: { ...quality.output, format: 'epub', ereader: { ...quality.output.ereader, enabled: true } },
    })
    api({
      [`GET ${BASE}/pipeline`]: added,
      'GET /api/settings': settingsOut({ default_engine: 'ollama', default_model: 'gemma4:e4b', pipeline_defaults: { engine: { concurrency: 2 } } }),
    })
    const { sheet, user } = await openSheet()
    await waitFor(() => expect(within(sheet).getByRole('combobox', { name: 'Preset' })).toHaveTextContent('Careful'))
    expect(within(sheet).getByText(/These settings match the “Careful” preset\./)).toBeInTheDocument()

    // Applying another preset keeps the engine and the model.
    await user.click(within(sheet).getByRole('combobox', { name: 'Preset' }))
    await user.click(await screen.findByRole('option', { name: 'Quick' }))
    fireEvent.click(within(sheet).getByRole('button', { name: 'Apply preset' }))
    expect(within(sheet).getByRole('switch', { name: 'Analyze the book first' })).not.toBeChecked()
    expect(within(sheet).getByText(/These settings match the “Quick” preset\./)).toBeInTheDocument()
    expect(within(sheet).getByText('2')).toBeInTheDocument() // parallel requests from the app's defaults
  })

  it('starts from the default preset for new books when the settings match none', async () => {
    api({ 'GET /api/settings': settingsOut({ default_preset: 'quality' }) })
    const { sheet } = await openSheet()
    expect(within(sheet).getByText(/Custom settings\./)).toBeInTheDocument()
    await waitFor(() => expect(within(sheet).getByRole('combobox', { name: 'Preset' })).toHaveTextContent('Careful'))
  })

  describe('engine of a stage', () => {
    const engineRoutes = {
      'GET /api/engines': ENGINES,
      'GET /api/engines/claude-subscription/models': models('claude-subscription'),
      'GET /api/engines/anthropic-api/models': models('anthropic-api'),
      [`PUT ${BASE}/pipeline`]: async (r: Request) => (await r.json()) as unknown,
    }
    const choice = (sheet: HTMLElement, name: string) => within(within(sheet).getByRole('radiogroup', { name }))

    it('saves another model for the review, starting from the book’s engine, and clears it again', async () => {
      const server = api({ ...engineRoutes, [`GET ${BASE}/pipeline`]: quality })
      const { sheet } = await openSheet()
      expect(choice(sheet, 'Review model').getByRole('radio', { name: 'Same as translation' })).toHaveAttribute('aria-checked', 'true')
      expect(choice(sheet, 'Analysis model').getByRole('radio', { name: 'Same as translation' })).toHaveAttribute('aria-checked', 'true')
      fireEvent.click(choice(sheet, 'Review model').getByRole('radio', { name: 'Another model' }))
      expect(await within(sheet).findByRole('combobox', { name: 'Review model' })).toHaveTextContent('Claude Opus 5.5')
      fireEvent.click(saveButton())
      await waitFor(() => expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(1))
      const saved = (await server.calls(`PUT ${BASE}/pipeline`)[0].json()) as PipelineConfig
      expect(saved.stages.review.engine).toEqual({ id: 'claude-subscription', model: 'claude-opus-5-5' })
      expect(saved.stages.analyze.engine ?? null).toBeNull()

      // Back to the translation engine.
      await screen.findByText('All changes saved')
      fireEvent.click(choice(sheet, 'Review model').getByRole('radio', { name: 'Same as translation' }))
      fireEvent.click(saveButton())
      await waitFor(() => expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(2))
      expect(((await server.calls(`PUT ${BASE}/pipeline`)[1].json()) as PipelineConfig).stages.review.engine).toBeNull()
    })

    it('shows a stage engine the book has, and disables the choice of a stage that is off', async () => {
      const own = config({
        stages: { ...config().stages, analyze: { ...config().stages.analyze, enabled: true, engine: { id: 'anthropic-api', model: 'claude-sonnet-5-5' } } },
      })
      api({ ...engineRoutes, [`GET ${BASE}/pipeline`]: own })
      const { sheet } = await openSheet()
      expect(await within(sheet).findByRole('combobox', { name: 'Analysis model' })).toHaveTextContent('Claude Sonnet 5.5')
      // The review is off in this book.
      for (const radio of choice(sheet, 'Review model').getAllByRole('radio')) expect(radio).toBeDisabled()
      expect(within(sheet).getByText('Turned off in Quality, below.')).toBeInTheDocument()
    })

    it('shows the server’s error under the stage', async () => {
      api({
        ...engineRoutes,
        [`GET ${BASE}/pipeline`]: quality,
        [`PUT ${BASE}/pipeline`]: () =>
          jsonResponse(422, {
            error: {
              code: 'validation_error',
              message: 'invalid pipeline',
              fields: [{ path: 'stages.review.engine.id', message: 'Unknown engine.', type: 'value_error' }],
            },
          }),
      })
      const { sheet } = await openSheet()
      fireEvent.click(choice(sheet, 'Review model').getByRole('radio', { name: 'Another model' }))
      fireEvent.click(saveButton())
      expect(await within(sheet).findByText('Unknown engine.')).toBeInTheDocument()
      expect(within(sheet).queryByRole('alert')).not.toBeInTheDocument()
    })
  })
})
