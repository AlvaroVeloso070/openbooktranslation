/**
 * Book import (`POST /api/projects`, multipart). Uses XMLHttpRequest because `fetch` cannot
 * report upload progress. Like {@link call}, failures reject with an {@link ApiError} and show a
 * toast unless `toast: false` is passed.
 */
import { networkError, reportError, toApiError, type CallOptions } from './client'
import type { ProjectOut } from './types'

export interface ImportFields {
  target_language: string
  preset?: string | null
  source_language?: string | null
  title?: string | null
}

export interface UploadOptions extends CallOptions {
  /** Upload progress, 0–1 (1 once the server has answered). */
  onProgress?: (fraction: number) => void
  /** Aborts the upload (the promise rejects with a network error). */
  signal?: AbortSignal
}

export function importBook(file: File, fields: ImportFields, options: UploadOptions = {}): Promise<ProjectOut> {
  const { onProgress, signal } = options
  const form = new FormData()
  form.append('file', file, file.name)
  form.append('target_language', fields.target_language)
  if (fields.preset) form.append('preset', fields.preset)
  if (fields.source_language) form.append('source_language', fields.source_language)
  if (fields.title) form.append('title', fields.title)

  const fail = (error: ReturnType<typeof networkError>) => {
    if (options.toast !== false) reportError(error)
    return error
  }

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/projects')
    xhr.responseType = 'text'
    xhr.upload.addEventListener('progress', (event) => {
      if (event.lengthComputable && event.total > 0) onProgress?.(event.loaded / event.total)
    })
    xhr.addEventListener('load', () => {
      let body: unknown
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        body = null
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(1)
        resolve(body as ProjectOut)
      } else reject(fail(toApiError(xhr.status, body)))
    })
    xhr.addEventListener('error', () => reject(fail(networkError())))
    xhr.addEventListener('abort', () => reject(networkError()))
    signal?.addEventListener('abort', () => xhr.abort(), { once: true })
    xhr.send(form)
  })
}
