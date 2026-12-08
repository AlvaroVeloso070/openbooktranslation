import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { jsonResponse } from '@/lib/testing/fixtures'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { MockEventSource } from '@/lib/testing/mockEventSource'
import { credential, settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { useUi } from '@/stores/ui'
import type { SettingsOut } from './settingsApi'
import type { EmbeddingsStatus } from './useEmbeddings'

let state: { settings: SettingsOut }
let server: ReturnType<typeof mockApi>

const MB = 1024 * 1024

function status(overrides: Partial<EmbeddingsStatus> = {}): EmbeddingsStatus {
  return {
    extra_installed: true,
    models_dir: '/home/reader/.cache/openbooktranslation/models',
    onnx_models: [
      { name: 'paraphrase-multilingual-minilm-l12-v2', license: 'Apache-2.0', size: 127 * MB, downloaded: false, default: true },
      { name: 'multilingual-e5-small', license: 'MIT', size: 135 * MB, downloaded: true, default: false },
    ],
    ollama_default: 'bge-m3',
    ollama_suggested: ['bge-m3', 'qwen3-embedding:0.6b'],
    ollama_models: ['gemma4:e4b'],
    ...overrides,
  }
}

const addonsOut = (canInstall: boolean) => ({
  can_install: canInstall,
  can_restart: canInstall,
  addons: [
    { name: 'embed', installed: false, size: 155 * MB },
    { name: 'pdf', installed: false, size: 1024 * MB },
  ],
})

const downloadOut = (name: string) => ({ id: 'd1', name, status: 'running', message: null, started_at: '2026-12-08T10:00:00Z', finished_at: null })

function setup(pipelineDefaults: Record<string, unknown>, routes: Record<string, unknown> = {}) {
  state = { settings: settingsOut({ pipeline_defaults: pipelineDefaults }) }
  server = mockApi({
    'GET /api/projects': [],
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    'GET /api/engines/anthropic-api/credential': credential(),
    'GET /api/embeddings': status(),
    ...settingsRoutes(state),
    ...routes,
  })
}

async function openQuality() {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  act(() => useUi.getState().openSettings('quality'))
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  return { ...app, dialog }
}

const puts = () => Promise.all(server.calls('PUT /api/settings').map((r) => r.clone().json() as Promise<Record<string, unknown>>))
const emit = (type: string, data: Record<string, unknown>) => act(() => MockEventSource.last.emit(type, { type, ...data }))

beforeEach(() => {
  resetStores()
  MockEventSource.reset()
  vi.stubGlobal('EventSource', MockEventSource)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Meaning checks', () => {
  it('sends two similar passages by default, and saves a value still being typed when the window closes', async () => {
    setup({ embeddings: { provider: 'onnx', model: null } })
    const { dialog, user } = await openQuality()
    const similar = await within(dialog).findByLabelText('Similar passages per request')
    expect(similar).toHaveValue(2)

    await user.clear(similar)
    await user.type(similar, '4')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Settings' })).toBeNull())
    await waitFor(async () =>
      expect(await puts()).toEqual([
        { pipeline_defaults: { embeddings: { provider: 'onnx', model: null }, stages: { translate: { context: { similar_blocks: 4 } } } } },
      ]),
    )
  })

  it('is off by default, with its options disabled, and turns on into pipeline_defaults', async () => {
    setup({})
    const { dialog, user } = await openQuality()
    const provider = await within(dialog).findByRole('combobox', { name: 'Embeddings' })
    expect(provider).toHaveTextContent('Off')
    expect(within(dialog).getByLabelText('Similar passages per request')).toBeDisabled()
    expect(within(dialog).getByRole('switch', { name: /Read varied passages/ })).toBeDisabled()

    await user.click(provider)
    await user.click(await screen.findByRole('option', { name: 'In the app' }))
    await waitFor(async () => expect(await puts()).toEqual([{ pipeline_defaults: { embeddings: { provider: 'onnx', model: null } } }]))
  })

  it('downloads the in-app model with progress, then shows it ready', async () => {
    let downloaded = false
    setup(
      { embeddings: { provider: 'onnx', model: null } },
      {
        'GET /api/embeddings': () =>
          status({
            onnx_models: [{ name: 'paraphrase-multilingual-minilm-l12-v2', license: 'Apache-2.0', size: 127 * MB, downloaded, default: true }],
          }),
        'POST /api/embeddings/models/download': () => jsonResponse(202, downloadOut('paraphrase-multilingual-minilm-l12-v2')),
      },
    )
    const { dialog, user } = await openQuality()
    expect(await within(dialog).findByRole('combobox', { name: 'Model' })).toHaveTextContent('paraphrase-multilingual-minilm-l12-v2 (recommended)')
    expect(within(dialog).getByText('Not downloaded yet · 127.0 MB · Apache-2.0')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    expect(await server.calls('POST /api/embeddings/models/download')[0].json()).toEqual({ name: 'paraphrase-multilingual-minilm-l12-v2' })
    await waitFor(() => expect(MockEventSource.last.url).toBe('/api/embeddings/models/download/events'))
    emit('progress', { seq: 1, status: 'downloading', total: 100 * MB, completed: 25 * MB })
    expect(within(dialog).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '25')
    expect(within(dialog).getByText(/25\.0 MB \/ 100\.0 MB · 25%/)).toBeInTheDocument()

    downloaded = true
    emit('finished', { seq: 2, status: 'succeeded', message: 'Downloaded.' })
    expect(await within(dialog).findByText('Downloaded and ready · 127.0 MB · Apache-2.0')).toBeInTheDocument()
  })

  it('installs the add-on in one click when ONNX Runtime is missing, and never shows a command', async () => {
    setup(
      { embeddings: { provider: 'onnx', model: 'multilingual-e5-small' } },
      {
        'GET /api/embeddings': status({ extra_installed: false }),
        'GET /api/system/addons': addonsOut(true),
        'POST /api/system/addons/embed/install': () => jsonResponse(202, { status: 'restarting' }),
      },
    )
    const { dialog, user } = await openQuality()
    expect(await within(dialog).findByText('Running a model inside the app needs the embed add-on.')).toBeInTheDocument()
    expect(await within(dialog).findByText('About 155.0 MB. The app closes, installs it and opens again.')).toBeInTheDocument()
    expect(within(dialog).getByText('Downloaded and ready · 135.0 MB · MIT')).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent(/uv tool|pip install|openbooktranslation\[/)

    await user.click(within(dialog).getByRole('button', { name: 'Install add-on' }))
    expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(1)
    expect(await screen.findByRole('heading', { name: 'Installing the embed add-on…' })).toBeInTheDocument()
    expect(screen.getByText(/opens again in a new tab when it is done/)).toBeInTheDocument()
    expect(useUi.getState().stopped).toEqual({ reason: 'addon', addon: 'embed' })
  })

  it('stays put when the server refuses the install', async () => {
    setup(
      { embeddings: { provider: 'onnx', model: null } },
      {
        'GET /api/embeddings': status({ extra_installed: false }),
        'GET /api/system/addons': addonsOut(true),
        'POST /api/system/addons/embed/install': () => jsonResponse(409, { error: { code: 'busy', message: 'a download or an install is running' } }),
      },
    )
    const { dialog, user } = await openQuality()
    await user.click(await within(dialog).findByRole('button', { name: 'Install add-on' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(useUi.getState().stopped).toBeNull()
    expect(within(dialog).getByRole('button', { name: 'Install add-on' })).toBeEnabled()
  })

  it('says in words, without a command, when this copy of the app cannot add the add-on', async () => {
    setup(
      { embeddings: { provider: 'onnx', model: null } },
      { 'GET /api/embeddings': status({ extra_installed: false }), 'GET /api/system/addons': addonsOut(false) },
    )
    const { dialog } = await openQuality()
    expect(await within(dialog).findByText(/was not installed with the installer, so it cannot add the add-on by itself/)).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: 'Install add-on' })).toBeNull()
    expect(dialog).not.toHaveTextContent(/uv tool|pip install|openbooktranslation\[/)
  })

  it('cannot install the add-on while the model downloads', async () => {
    setup(
      { embeddings: { provider: 'onnx', model: null } },
      {
        'GET /api/embeddings': status({ extra_installed: false }),
        'GET /api/system/addons': addonsOut(true),
        'POST /api/embeddings/models/download': () => jsonResponse(202, downloadOut('paraphrase-multilingual-minilm-l12-v2')),
      },
    )
    const { dialog, user } = await openQuality()
    await user.click(await within(dialog).findByRole('button', { name: 'Download' }))
    await waitFor(() => expect(MockEventSource.last.url).toBe('/api/embeddings/models/download/events'))
    expect(await within(dialog).findByRole('button', { name: 'Install add-on' })).toBeDisabled()
    expect(within(dialog).getByText(/Wait for the download or install to finish first/)).toBeInTheDocument()
  })

  it('offers to download an Ollama model through Ollama, and knows when Ollama is off', async () => {
    setup({ embeddings: { provider: 'ollama', model: null } }, { 'POST /api/engines/ollama/models/pull': () => jsonResponse(202, downloadOut('bge-m3')) })
    const { dialog, user } = await openQuality()
    expect(await within(dialog).findByRole('combobox', { name: 'Model' })).toHaveTextContent('bge-m3 (recommended)')
    expect(within(dialog).getByText('Not in Ollama yet.')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    expect(await server.calls('POST /api/engines/ollama/models/pull')[0].json()).toEqual({ name: 'bge-m3' })
    await waitFor(() => expect(MockEventSource.last.url).toBe('/api/engines/ollama/models/pull/events'))
    emit('finished', { seq: 1, status: 'failed', message: 'file does not exist' })
    expect(await within(dialog).findByText('file does not exist')).toBeInTheDocument()
  })

  it('says when Ollama does not answer, and saves the other uses', async () => {
    setup({ embeddings: { provider: 'ollama', model: 'bge-m3' } }, { 'GET /api/embeddings': status({ ollama_models: null }) })
    const { dialog, user } = await openQuality()
    expect(await within(dialog).findByText(/Ollama is not running/)).toBeInTheDocument()

    await user.click(within(dialog).getByRole('switch', { name: /Read varied passages/ }))
    await waitFor(async () =>
      expect(await puts()).toEqual([
        { pipeline_defaults: { embeddings: { provider: 'ollama', model: 'bge-m3' }, stages: { analyze: { sampling: 'diverse' } } } },
      ]),
    )
    const similar = within(dialog).getByLabelText('Similar passages per request')
    await user.clear(similar)
    await user.type(similar, '3{Enter}')
    await waitFor(async () => expect((await puts())[1]).toMatchObject({ pipeline_defaults: { stages: { translate: { context: { similar_blocks: 3 } } } } }))
  })
})
