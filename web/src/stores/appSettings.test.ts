import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { jsonResponse } from '@/lib/testing/fixtures'
import { settingsOut } from '@/lib/testing/settings'
import { useAppSettings } from './appSettings'

/** A response the test releases when it wants (to order a load and a save). */
function deferred() {
  let release: (response: Response) => void = () => {}
  const promise = new Promise<Response>((resolve) => (release = resolve))
  return { promise, release }
}

beforeEach(() => useAppSettings.getState().reset())
afterEach(() => vi.unstubAllGlobals())

describe('app settings store', () => {
  it('keeps a save when a load that started before it answers after it', async () => {
    const slowGet = deferred()
    const saved = settingsOut({ pipeline_defaults: { stages: { translate: { context: { similar_blocks: 4 } } } } })
    vi.stubGlobal(
      'fetch',
      vi.fn(async (request: Request) => {
        const path = new URL(request.url).pathname
        if (request.method === 'GET' && path === '/api/settings') return slowGet.promise
        if (request.method === 'PUT' && path === '/api/settings') return jsonResponse(200, saved)
        if (path === '/api/presets') return jsonResponse(200, [])
        return jsonResponse(200, {})
      }),
    )

    const loading = useAppSettings.getState().load()
    await useAppSettings.getState().save({ pipeline_defaults: saved.pipeline_defaults })
    slowGet.release(jsonResponse(200, settingsOut()))
    await loading

    expect(useAppSettings.getState().settings?.pipeline_defaults).toEqual(saved.pipeline_defaults)
    expect(useAppSettings.getState().status).toBe('ready')
  })
})
