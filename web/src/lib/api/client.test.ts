import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import { jsonResponse } from '@/lib/testing/fixtures'
import { ApiError, api, eventsUrl, NETWORK_ERROR_MESSAGE, networkError, sourceUrl, toApiError } from './client'

describe('toApiError', () => {
  it('keeps the server error details', () => {
    const error = toApiError(422, {
      error: {
        code: 'validation_error',
        message: 'stages.translate.chunk_tokens: too small',
        fields: [{ path: 'stages.translate.chunk_tokens', message: 'too small', type: 'greater_than_equal' }],
      },
    })
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(422)
    expect(error.code).toBe('validation_error')
    expect(error.message).toBe('stages.translate.chunk_tokens: too small')
    expect(error.fields[0].path).toBe('stages.translate.chunk_tokens')
    expect(error.problems).toEqual([])
    expect(error.hint).toBeNull()
    expect(error.resumeAfter).toBeNull()
  })

  it('carries placeholder problems, hints and resume times', () => {
    const problems = toApiError(422, {
      error: {
        code: 'invalid_placeholders',
        message: 'missing placeholder ⟦1⟧',
        problems: [{ kind: 'missing', n: 1, message: 'missing placeholder ⟦1⟧' }],
      },
    })
    expect(problems.problems).toHaveLength(1)
    const auth = toApiError(503, { error: { code: 'auth_required', message: 'signed out', hint: 'run claude' } })
    expect(auth.hint).toBe('run claude')
    const limit = toApiError(429, { error: { code: 'rate_limited', message: 'limit', resume_after: '2026-12-04T12:00:00Z' } })
    expect(limit.resumeAfter).toBe('2026-12-04T12:00:00Z')
  })

  it('falls back to a generic error for bodies that are not API errors', () => {
    for (const body of [null, 'oops', { detail: 'x' }, { error: { code: 1 } }]) {
      const error = toApiError(500, body)
      expect(error.code).toBe('http_500')
      expect(error.message).toMatch(/HTTP 500/)
    }
  })
})

describe('api calls', () => {
  let toastError: ReturnType<typeof vi.spyOn>
  beforeEach(() => {
    toastError = vi.spyOn(toast, 'error').mockImplementation(() => 1)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('resolves with the body', async () => {
    const fetch = vi.fn(async (_request: Request) => jsonResponse(200, { status: 'ok', version: '1.0', engine_override: null }))
    vi.stubGlobal('fetch', fetch)
    await expect(api.health()).resolves.toMatchObject({ version: '1.0' })
    const request = fetch.mock.calls[0][0]
    expect(new URL(request.url).pathname).toBe('/api/health')
  })

  it('sends path parameters and bodies', async () => {
    const fetch = vi.fn(async (_request: Request) => jsonResponse(200, { id: 'x' }))
    vi.stubGlobal('fetch', fetch)
    await api.editBlock('my book', '0001-00002', '⟦1⟧a⟦/1⟧')
    const request = fetch.mock.calls[0][0]
    expect(request.method).toBe('PATCH')
    expect(new URL(request.url).pathname).toBe('/api/projects/my%20book/blocks/0001-00002')
    expect(await request.json()).toEqual({ text: '⟦1⟧a⟦/1⟧' })
  })

  it('deletes a project', async () => {
    const fetch = vi.fn(async (_request: Request) => new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', fetch)
    await api.deleteProject('three-fables')
    const request = fetch.mock.calls[0][0]
    expect(request.method).toBe('DELETE')
    expect(new URL(request.url).pathname).toBe('/api/projects/three-fables')
  })

  it('reads, saves, suggests and resets the title and authors', async () => {
    const fetch = vi.fn(async (request: Request) =>
      request.method === 'DELETE' ? new Response(null, { status: 204 }) : jsonResponse(200, { title: 'Fábulas', authors: ['Esopo'] }),
    )
    vi.stubGlobal('fetch', fetch)
    await api.metadata('three-fables')
    await api.saveMetadata('three-fables', { title: 'Fábulas', authors: ['Esopo'] })
    await api.suggestMetadata('three-fables')
    await api.suggestMetadata('three-fables', true)
    await api.resetMetadata('three-fables')
    const requests = fetch.mock.calls.map(([r]) => r)
    expect(requests.map((r) => `${r.method} ${new URL(r.url).pathname}`)).toEqual([
      'GET /api/projects/three-fables/metadata',
      'PUT /api/projects/three-fables/metadata',
      'POST /api/projects/three-fables/metadata/suggest',
      'POST /api/projects/three-fables/metadata/suggest',
      'DELETE /api/projects/three-fables/metadata',
    ])
    expect(await requests[1].json()).toEqual({ title: 'Fábulas', authors: ['Esopo'] })
    expect(await requests[2].json()).toEqual({ replace_edit: false })
    expect(await requests[3].json()).toEqual({ replace_edit: true })
  })

  it('rejects with an ApiError and shows the server message as a toast', async () => {
    vi.stubGlobal('fetch', async () => jsonResponse(409, { error: { code: 'job_running', message: 'a job is already running' } }))
    const error = await api.startJob('book').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('job_running')
    expect(toastError).toHaveBeenCalledWith('a job is already running', undefined)
  })

  it('shows the hint as the toast description', async () => {
    vi.stubGlobal('fetch', async () => jsonResponse(503, { error: { code: 'auth_required', message: 'Signed out', hint: 'Run `claude`' } }))
    await api.retranslate('book', 'b').catch(() => undefined)
    expect(toastError).toHaveBeenCalledWith('Signed out', { description: 'Run `claude`' })
  })

  it('does not toast when asked not to', async () => {
    vi.stubGlobal('fetch', async () => jsonResponse(404, { error: { code: 'project_not_found', message: 'no project' } }))
    await expect(api.project('x', { toast: false })).rejects.toMatchObject({ status: 404 })
    expect(toastError).not.toHaveBeenCalled()
  })

  it('maps network failures to a network error', async () => {
    vi.stubGlobal('fetch', async () => {
      throw new TypeError('Failed to fetch')
    })
    await expect(api.projects()).rejects.toMatchObject({ code: 'network_error', status: 0 })
    expect(toastError).toHaveBeenCalledWith(NETWORK_ERROR_MESSAGE, undefined)
  })
})

describe('URLs', () => {
  it('encode the slug', () => {
    expect(sourceUrl('a b')).toBe('/api/projects/a%20b/source')
    expect(eventsUrl('a/b', 3)).toBe('/api/projects/a%2Fb/jobs/3/events')
  })
})

describe('frontend error messages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('are written in the interface language when the error happens', () => {
    expect(networkError().message).toBe(NETWORK_ERROR_MESSAGE)
    expect(toApiError(502, null).message).toBe('The server answered with an unexpected error (HTTP 502).')
    useLocale.setState({ locale: 'pt' })
    expect(networkError().message).toBe('Não foi possível acessar o servidor local. Verifique se `obt serve` ainda está em execução.')
    useLocale.setState({ locale: 'es' })
    expect(toApiError(502, null).message).toBe('El servidor respondió con un error inesperado (HTTP 502).')
    // The server's own message is never translated.
    expect(toApiError(409, { error: { code: 'job_running', message: 'a job is already running' } }).message).toBe('a job is already running')
  })
})
