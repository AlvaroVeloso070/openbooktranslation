import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { project } from '@/lib/testing/fixtures'
import { MockXhr } from '@/lib/testing/mockXhr'
import { ApiError } from './client'
import { importBook } from './upload'

const file = () => new File(['PK...'], 'Three Fables.epub', { type: 'application/epub+zip' })

describe('importBook', () => {
  let toastError: ReturnType<typeof vi.spyOn>
  beforeEach(() => {
    MockXhr.reset()
    vi.stubGlobal('XMLHttpRequest', MockXhr)
    toastError = vi.spyOn(toast, 'error').mockImplementation(() => 1)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('posts the file and the fields as multipart, reports progress and resolves with the project', async () => {
    const onProgress = vi.fn()
    const done = importBook(file(), { target_language: 'pt-BR', preset: 'fast', source_language: 'en', title: null }, { onProgress })
    const xhr = MockXhr.last
    expect(xhr.method).toBe('POST')
    expect(xhr.url).toBe('/api/projects')
    const form = xhr.body as FormData
    expect((form.get('file') as File).name).toBe('Three Fables.epub')
    expect(form.get('target_language')).toBe('pt-BR')
    expect(form.get('preset')).toBe('fast')
    expect(form.get('source_language')).toBe('en')
    expect(form.has('title')).toBe(false)

    xhr.progress(50, 200)
    expect(onProgress).toHaveBeenLastCalledWith(0.25)
    xhr.respond(201, project())
    await expect(done).resolves.toMatchObject({ slug: 'three-fables' })
    expect(onProgress).toHaveBeenLastCalledWith(1)
  })

  it('rejects with the server error (e.g. the PDF extra is missing) and toasts it', async () => {
    const done = importBook(file(), { target_language: 'de' })
    MockXhr.last.respond(415, { error: { code: 'missing_extra', message: 'PDF import needs the pdf extra', hint: 'uv sync --extra pdf' } })
    const error = await done.catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 415, code: 'missing_extra', hint: 'uv sync --extra pdf' })
    expect(toastError).toHaveBeenCalledWith('PDF import needs the pdf extra', { description: 'uv sync --extra pdf' })
  })

  it('does not toast when asked not to, and copes with a body that is not JSON', async () => {
    const done = importBook(file(), { target_language: 'de' }, { toast: false })
    MockXhr.last.respond(502, 'Bad gateway')
    await expect(done).rejects.toMatchObject({ code: 'http_502' })
    expect(toastError).not.toHaveBeenCalled()
  })

  it('maps a network failure to a network error', async () => {
    const done = importBook(file(), { target_language: 'de' })
    MockXhr.last.fail()
    await expect(done).rejects.toMatchObject({ code: 'network_error' })
    expect(toastError).toHaveBeenCalled()
  })

  it('aborts with the signal, without a toast', async () => {
    const controller = new AbortController()
    const done = importBook(file(), { target_language: 'de' }, { signal: controller.signal })
    controller.abort()
    await expect(done).rejects.toMatchObject({ code: 'network_error' })
    expect(MockXhr.last.aborted).toBe(true)
    expect(toastError).not.toHaveBeenCalled()
  })
})
